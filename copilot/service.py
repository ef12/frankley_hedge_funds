"""Orchestrate one research run without allowing model prose into reports."""
import json
from datetime import datetime
from threading import Lock
from zoneinfo import ZoneInfo

import exchange_calendars

from . import demo, providers
from .research import ROLES, evaluate, price_evidence, stale, validate_selections
from .store import now

RUN_LOCK = Lock()


def live_price_window(prices, clock):
    """Verify the provider supplied a continuous XNYS daily-series window."""
    calendar = exchange_calendars.get_calendar("XNYS")
    # Exclude the in-progress session and allow time for final daily bars to publish.
    day = clock.date().isoformat()
    eligible = [row for row in prices if row["date"] < day or clock.hour >= 18]
    if not eligible:
        return [], "No completed daily price bars."
    if stale(eligible[-1]["date"], day, 7):
        return [], f"Price history is stale. Last completed bar {eligible[-1]['date']}."
    if eligible[0]["date"] < calendar.first_session.date().isoformat():
        return [], "Price history extends beyond the supported trading calendar."
    expected = calendar.sessions_in_range(eligible[0]["date"], day)
    sessions = [session.date().isoformat() for session in expected
                if session.date().isoformat() < day or clock.hour >= 18]
    dates = [row["date"] for row in eligible]
    if not sessions or dates[-1] != sessions[-1]:
        return [], f"Price history is stale. Last completed bar {dates[-1]}."
    if dates != sessions:
        return [], "Price history contains missing or unexpected sessions."
    return eligible, None


def collect(spec):
    offline = spec["demo"]
    clock = datetime.now(ZoneInfo("America/New_York"))
    as_of = demo.AS_OF if offline else clock.date().isoformat()
    issues = []
    if offline:
        prices, records = demo.prices(), demo.filings()
    else:
        try:
            prices = providers.market_prices(spec["ticker"])
        except providers.ProviderError as error:
            prices = []
            issues.append(f"Prices — {error}")
        try:
            records, sec_issues = providers.sec_evidence(spec["ticker"], as_of)
            issues.extend(sec_issues)
        except providers.ProviderError as error:
            records = []
            issues.append(f"SEC — {error}")

    usable = []
    excluded = []
    for row in records:
        if stale(row["period"], as_of, 180 if row["metric"] != "filing_excerpt" else 550):
            excluded.append(row)
        else:
            usable.append(row)
    if excluded:
        issues.append("Older SEC evidence is retained under excluded evidence.")
    eligible_prices = prices
    if prices and not offline:
        eligible_prices, issue = live_price_window(prices, clock)
        if issue:
            issues.append(issue)
    if eligible_prices:
        usable.extend(price_evidence(eligible_prices, spec["params"],
                                     None if offline else "https://www.alphavantage.co/documentation/#dailyadj"))
        if len(eligible_prices) <= spec["params"]["slow"]:
            issues.append("Price history is too short for the specified backtest.")
    for index, row in enumerate(usable + excluded, 1):
        row["id"] = f"E{index}"
    return dict(as_of=as_of, retrieved_at=now(), prices=prices, records=usable, excluded=excluded,
                issues=issues, checks=evaluate(spec["checks"], usable))


def run_research(store, run_id):
    # A single local dashboard process can serve several browser sessions.
    with RUN_LOCK:
        return _run_research(store, run_id)


def _run_research(store, run_id):
    run = store.get(run_id)
    spec = run["request"]
    if run["snapshot"] is None:
        store.save_snapshot(run_id, collect(spec))
        run = store.get(run_id)
    snapshot = run["snapshot"]
    for role, kinds in ROLES.items():
        previous = run["stages"].get(role, {})
        if previous.get("status") in {"complete", "no_evidence"}:
            continue
        records = [row for row in snapshot["records"] if row["kind"] in kinds]
        checks = snapshot["checks"]
        if role == "red_team" and any(stage["status"] == "failed"
                                      for stage in run["stages"].values()):
            result = dict(status="pending", selections=[],
                          issue="Waiting for the specialist stages to finish.")
        elif not records:
            result = {"status": "no_evidence", "selections": []}
        else:
            prior = {name: stage.get("selections", []) for name, stage in run["stages"].items()
                     if name != "red_team" and stage["status"] == "complete"}
            result = review(role, spec, records, checks, prior if role == "red_team" else {},
                            snapshot["issues"])
        for key in ("tokens_in", "tokens_out", "cost"):
            if key in previous:
                current = result.get(key, 0)
                result[key] = previous[key] + current if None not in (previous[key], current) else None
        store.save_stage(run_id, role, result)
        run["stages"][role] = result
    return store.get(run_id)


def review(role, spec, records, checks, prior, issues):
    if spec["demo"]:
        selected = [{"check_id": check["id"], "evidence_id": record["id"]}
                    for check in checks for record in records if record["id"] in check["evidence_ids"]]
        selected.extend({"check_id": "", "evidence_id": row["id"]}
                        for row in records if row["metric"] == "filing_excerpt")
        proposal, tokens_in, tokens_out = {"selections": selected}, 0, 0
    else:
        config = spec["model"]
        # Send recent numeric facts and all check citations before older context.
        cited = {item for check in checks for item in check["evidence_ids"]}
        relevant = sorted(records, key=lambda row: (row["id"] in cited, row["period"]), reverse=True)
        sent = relevant[:18]
        payload = dict(thesis=spec["thesis"], horizon=spec["horizon"], checks=checks,
                       evidence=sent, specialist_selections=prior, source_gaps=issues)
        while sent and len(json.dumps(payload).encode()) > 16_000:
            sent.pop()
        try:
            proposal, tokens_in, tokens_out = providers.select_evidence(role, payload, config)
        except providers.ProviderError as error:
            return dict(status="failed", issue=str(error), selections=[])
        records = sent
    accepted, rejected = validate_selections(role, proposal, records, checks)
    pricing = spec["model"]
    rates = pricing["input_price"], pricing["output_price"]
    cost = (tokens_in * rates[0] + tokens_out * rates[1]) / 1_000_000 if None not in rates else None
    return dict(status="failed" if rejected else "complete", selections=accepted,
                rejected=rejected, tokens_in=tokens_in, tokens_out=tokens_out, cost=cost,
                issue="Unsupported selections were suppressed." if rejected else "")
