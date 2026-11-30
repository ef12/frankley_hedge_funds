"""Local dashboard for evidence-based investment research."""
import os
import re
from datetime import date

import streamlit as st
from dotenv import load_dotenv

from copilot import demo, providers
from copilot.research import METRICS, ROLES
from copilot.service import run_research
from copilot.store import Store

load_dotenv()
st.set_page_config(page_title="Investment Research Copilot", layout="wide")
store = Store(os.getenv("COPILOT_DB", ".local/research.sqlite3"))


def research():
    offline = st.toggle("Use offline demo", value=True)
    if offline:
        st.info("Demo mode uses fictional prices, filings, and specialist selections.")
    ticker = st.text_input("Ticker", value=demo.TICKER if offline else "",
                           key=f"ticker-{offline}", disabled=offline).strip().upper()
    thesis = st.text_area("Investment thesis", max_chars=1200,
                          value="Check the balance sheet and historical strategy results." if offline else "",
                          key=f"thesis-{offline}")
    horizon = st.selectbox("Investment horizon", ("Weeks", "Months", "Years"), index=1)
    if ticker:
        previous = [row for row in store.entries(ticker) if row["parent_id"] is None]
        if previous:
            with st.expander("Previous decisions for this ticker"):
                for row in previous[-5:]:
                    show_entry(row)
    st.subheader("Evidence checks")
    metrics = st.multiselect("Metrics to check", METRICS, default=["assets", "strategy_return"],
                             max_selections=6, format_func=lambda item: METRICS[item][0])
    st.caption("Each check uses the latest eligible reporting period in the snapshot.")
    with st.form("research"):
        checks = []
        for metric in metrics:
            title, unit, _ = METRICS[metric]
            left, right = st.columns(2)
            operator = left.selectbox(f"{title} comparison", (">=", "<="), key=f"op-{metric}")
            threshold = right.number_input(f"{title} threshold ({unit})",
                                           value=100_000_000.0 if metric == "assets" else 0.0,
                                           key=f"threshold-{metric}")
            checks.append(dict(id=metric, metric=metric, operator=operator, threshold=threshold))
        st.subheader("Backtest inputs")
        fast, slow, cost = st.columns(3)
        params = dict(fast=fast.number_input("Fast lookback (sessions)", 1, 250, 10),
                      slow=slow.number_input("Slow lookback (sessions)", 2, 500, 30),
                      cost_bps=cost.number_input("Cost (basis points per side)", 0.0, 9999.0, 10.0))
        submitted = st.form_submit_button("Run research", type="primary")
    if submitted:
        if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,11}", ticker) or not thesis.strip():
            st.error("Enter a valid ticker and a thesis.")
        elif params["fast"] >= params["slow"]:
            st.error("The fast lookback must be shorter than the slow lookback.")
        else:
            run_id = store.create(dict(ticker=ticker, thesis=thesis.strip(), horizon=horizon,
                                       demo=offline, checks=checks, params=params,
                                       model=providers.model_config()))
            with st.spinner("Collecting and checking evidence…"):
                run_research(store, run_id)
            st.session_state.current_run = run_id
            st.success(f"Research run {run_id} saved. Open Report to review it.")


def show_evidence(row):
    metric = row["metric"]
    label = METRICS[metric][0] if metric in METRICS else "Filing excerpt"
    value = row["value"]
    if isinstance(value, (int, float)):
        value = f"{value:,} {row['unit']}"
    st.text(f"{row['id']} · {label} · {row['period']}\n{value}")
    if row.get("filed"):
        st.caption(f"Filed {row['filed']}")
    if row["url"]:
        st.link_button("Open source", row["url"])


def report():
    runs = store.runs()
    if not runs:
        st.info("Run your first analysis from Research.")
        return
    labels = {row["id"]: f"{row['ticker']} · Run {row['id']} · {row['created']}" for row in runs}
    ids = list(labels)
    current = st.session_state.get("current_run", ids[0])
    run_id = st.selectbox("Research run", ids, index=ids.index(current), format_func=labels.get)
    run = store.get(run_id)
    spec, snapshot = run["request"], run["snapshot"]
    if not snapshot:
        st.warning("Evidence collection did not finish.")
        if st.button("Resume research"):
            run_research(store, run_id)
            st.rerun()
        return
    if spec["demo"]:
        st.info("Fictional demo data")
    st.text(spec["thesis"])
    st.caption(f"Horizon {spec['horizon']} · As of {snapshot['as_of']} · Retrieved {snapshot['retrieved_at']}")
    for issue in snapshot["issues"]:
        st.warning(issue)
    st.subheader("Evidence checks")
    records = {row["id"]: row for row in snapshot["records"]}
    for check in snapshot["checks"]:
        label, unit, _ = METRICS[check["metric"]]
        with st.expander(f"{label} {check['operator']} {check['threshold']:,} {unit} · {check['status']}"):
            for record_id in check["evidence_ids"]:
                show_evidence(records[record_id])
            if not check["evidence_ids"]:
                st.text("No eligible evidence for this check.")
    if not snapshot["checks"]:
        st.info("No numerical checks were specified. Review the evidence below.")
    st.subheader("Historical simulation")
    params = spec["params"]
    st.caption(f"{params['fast']}/{params['slow']} sessions · {params['cost_bps']:g} bps per side · "
               "Prior close signals, next session adjusted open fills, final positions marked at close. "
               "Drawdown uses daily closing equity. The benchmark starts at the first eligible open.")
    simulation = [row for row in records.values() if row["kind"] == "backtest"]
    for row in simulation:
        show_evidence(row)
    if not simulation:
        st.info("Insufficient evidence to compute the simulation.")
    st.subheader("Specialist review")
    role_names = dict(technical="Technical analysis", fundamental="Fundamental research",
                      strategy="Strategy review", red_team="Red team")
    for role, name in role_names.items():
        stage = run["stages"].get(role, {})
        with st.expander(name):
            if stage.get("issue"):
                st.warning(stage["issue"])
            if not stage.get("selections"):
                st.text("No verified records selected.")
            for selection in stage.get("selections", []):
                st.caption(f"Check {selection['check_id']}" if selection["check_id"] else "Review this evidence")
                show_evidence(records[selection["evidence_id"]])
    usage = [stage for stage in run["stages"].values() if "tokens_in" in stage]
    if usage:
        caption = f"Recorded token usage · {sum(s['tokens_in'] for s in usage):,} input / "
        caption += f"{sum(s['tokens_out'] for s in usage):,} output"
        if all(stage.get("cost") is not None for stage in usage):
            caption += f" · Estimated USD ${sum(s['cost'] for s in usage):.6f}"
        st.caption(caption)
    if any(run["stages"].get(role, {}).get("status") in (None, "failed", "pending") for role in ROLES):
        if st.button("Resume or retry specialist review"):
            with st.spinner("Checking saved evidence…"):
                run_research(store, run_id)
            st.rerun()
    with st.expander("Source snapshot"):
        for row in records.values():
            show_evidence(row)
    if snapshot["excluded"]:
        with st.expander("Excluded evidence"):
            for row in snapshot["excluded"]:
                show_evidence(row)

    st.subheader("Record your decision")
    with st.form(f"decision-{run_id}", clear_on_submit=True):
        decision = st.selectbox("Decision", ("Watch", "Pass", "Buy", "Hold", "Sell"))
        rationale = st.text_area("Rationale", max_chars=4000)
        invalidation = st.text_area("What would invalidate your thesis?", max_chars=4000)
        review_date = st.date_input("Review date", value=None, min_value=date.today())
        if st.form_submit_button("Save decision"):
            if not rationale.strip() or not invalidation.strip() or not review_date:
                st.error("Enter a rationale, invalidation conditions, and review date.")
            else:
                store.add_entry(run_id, dict(decision=decision, rationale=rationale.strip(),
                                             invalidation=invalidation.strip(), review=str(review_date)))
                st.success("Decision saved to Journal.")


def show_entry(row):
    entry = row["entry"]
    if row["parent_id"] is None:
        st.text(f"{row['ticker']} · {entry['decision']} · Run {row['run_id']}\n"
                f"{entry['rationale']}\nInvalidation · {entry['invalidation']}\n"
                f"Review date · {entry['review']}")
    else:
        st.text(f"{row['created']} · Follow-up\n{entry['note']}\nOutcome · {entry['outcome']}")


def journal():
    ticker = st.text_input("Filter by ticker", max_chars=12).strip().upper()
    records = store.entries(ticker)
    decisions = [record for record in records if record["parent_id"] is None]
    if not decisions:
        st.info("No recorded decisions match this filter.")
        return
    for row in reversed(decisions):
        with st.expander(f"{row['ticker']} · {row['entry']['decision']} · {row['created']}"):
            show_entry(row)
            for followup in records:
                if followup["parent_id"] == row["id"]:
                    show_entry(followup)
            with st.form(f"followup-{row['id']}", clear_on_submit=True):
                note = st.text_area("Follow-up note", max_chars=4000)
                outcome = st.text_input("Outcome", max_chars=1000)
                if st.form_submit_button("Append follow-up"):
                    if not note.strip() or not outcome.strip():
                        st.error("Enter a follow-up note and outcome.")
                    else:
                        store.add_entry(row["run_id"], dict(note=note.strip(), outcome=outcome.strip()),
                                        parent_id=row["id"])
                        st.rerun()


st.title("Investment Research Copilot")
page = st.sidebar.radio("Page", ("Research", "Report", "Journal"))
{"Research": research, "Report": report, "Journal": journal}[page]()
