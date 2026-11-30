"""Deterministic research calculations and the publication boundary."""
from datetime import date
from math import isfinite
from statistics import fmean

ROLES = {
    "technical": ("price",),
    "fundamental": ("sec",),
    "strategy": ("backtest",),
    "red_team": ("price", "sec", "backtest"),
}
METRICS = {
    "close": ("Adjusted close", "USD", "price"),
    "sma_fast": ("Fast moving average", "USD", "price"),
    "sma_slow": ("Slow moving average", "USD", "price"),
    "assets": ("Total assets", "USD", "sec"),
    "liabilities": ("Total liabilities", "USD", "sec"),
    "strategy_return": ("Strategy return", "%", "backtest"),
    "benchmark_return": ("Buy-and-hold return", "%", "backtest"),
    "drawdown": ("Maximum drawdown", "%", "backtest"),
    "trades": ("Completed trades", "count", "backtest"),
}
OPERATORS = {
    ">=": lambda left, right: left >= right,
    "<=": lambda left, right: left <= right,
}


def number(value):
    return type(value) in (float, int) and isfinite(value)


def evidence(metric, value, period, url, *, kind=None, unit=None):
    _, default_unit, default_kind = METRICS.get(metric, ("", None, "sec"))
    return dict(metric=metric, value=value, period=period, url=url,
                kind=kind or default_kind, unit=unit or default_unit)


def backtest(prices, fast, slow, cost_bps):
    """Use adjusted closes for signals and adjusted opens for next-session fills."""
    if not 1 <= fast < slow or not 0 <= cost_bps < 10000:
        raise ValueError("Use 1 <= fast < slow and costs below 10,000 bps.")
    if len(prices) <= slow:
        return {}
    closes = [row["close"] for row in prices]
    capital, shares, peak, drawdown, trades = 1.0, 0.0, 1.0, 0.0, 0
    fee = cost_bps / 10000
    first_open = prices[slow]["open"]
    benchmark_shares = 1 / (first_open * (1 + fee))
    for index in range(slow, len(prices)):
        target = fmean(closes[index-fast:index]) > fmean(closes[index-slow:index])
        opening = prices[index]["open"]
        if target and not shares:
            shares, capital = capital / (opening * (1 + fee)), 0.0
        elif shares and not target:
            capital, shares = shares * opening * (1 - fee), 0.0
            trades += 1
        equity = capital + shares * closes[index]
        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
    return dict(strategy_return=(equity - 1) * 100,
                benchmark_return=(benchmark_shares * closes[-1] - 1) * 100,
                drawdown=drawdown * 100, trades=trades)


def price_evidence(prices, params, url):
    if not prices:
        return []
    period = prices[-1]["date"]
    closes = [row["close"] for row in prices]
    rows = [evidence("close", closes[-1], period, url)]
    for key, size in (("sma_fast", params["fast"]), ("sma_slow", params["slow"])):
        if len(closes) >= size:
            rows.append(evidence(key, fmean(closes[-size:]), period, url))
    results = backtest(prices, params["fast"], params["slow"], params["cost_bps"])
    interval = f"{prices[params['slow']]['date']} to {period}" if results else period
    rows.extend(evidence(key, value, interval, url) for key, value in results.items())
    return rows


def evaluate(checks, records):
    results = []
    for check in checks:
        metric = check["metric"]
        _, unit, kind = METRICS[metric]
        candidates = [row for row in records if row["metric"] == metric and
                      row["unit"] == unit and row["kind"] == kind and number(row["value"])]
        latest = max((row["period"] for row in candidates), default=None)
        rows = [row for row in candidates if row["period"] == latest]
        if not rows:
            status = "Insufficient evidence"
        elif len({row["value"] for row in rows}) > 1:
            status = "Conflicting evidence"
        else:
            passed = OPERATORS[check["operator"]](rows[0]["value"], check["threshold"])
            status = "Met" if passed else "Unmet"
        results.append({**check, "status": status, "evidence_ids": [row["id"] for row in rows]})
    return results


def validate_selections(role, proposal, records, checks):
    """The model can select IDs only. All published values and statuses come from Python."""
    by_id = {row["id"]: row for row in records if row["kind"] in ROLES[role]}
    by_check = {check["id"]: check for check in checks}
    if not isinstance(proposal, dict) or set(proposal) != {"selections"}:
        return [], 1
    selections = proposal["selections"]
    if not isinstance(selections, list):
        return [], 1
    accepted = []
    rejected = 0
    for entry in selections:
        if (not isinstance(entry, dict) or set(entry) != {"check_id", "evidence_id"}
                or any(not isinstance(value, str) for value in entry.values())):
            rejected += 1
            continue
        row = by_id.get(entry["evidence_id"])
        check = by_check.get(entry["check_id"])
        if row is None or (entry["check_id"] and (
            check is None or row["id"] not in check["evidence_ids"]
        )):
            rejected += 1
        elif entry not in accepted:
            accepted.append(entry)
    return accepted, rejected


def stale(period, as_of, max_age_days):
    return (date.fromisoformat(as_of) - date.fromisoformat(period)).days > max_age_days
