import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

from copilot import providers
from copilot.research import backtest, evaluate, evidence, validate_selections
from copilot.service import collect, live_price_window, run_research
from copilot.store import Store


def spec(offline=True):
    return dict(ticker="DEMO", demo=offline, thesis="Research question", horizon="Months",
                params=dict(fast=2, slow=3, cost_bps=100),
                checks=[dict(id="assets", metric="assets", operator=">=", threshold=100)],
                model=dict(model="demo", input_price=1, output_price=2))


def assets(row_id, value, period="2025-03-31"):
    return {**evidence("assets", value, period, "https://www.sec.gov/"), "id": row_id}


class ResearchTests(unittest.TestCase):
    def test_backtest_uses_next_open_and_costs(self):
        prices = [dict(open=opening, close=closing) for opening, closing in
                  [(8, 8), (9, 9), (12, 12), (10, 6), (8, 7)]]
        results = backtest(prices, 2, 3, 100)
        self.assertAlmostEqual(results["strategy_return"], (8 * .99 / (10 * 1.01) - 1) * 100)
        self.assertAlmostEqual(results["benchmark_return"], (7 / (10 * 1.01) - 1) * 100)
        self.assertAlmostEqual(results["drawdown"], (1 - 6 / (10 * 1.01)) * 100)
        self.assertEqual(results["trades"], 1)
        self.assertEqual(backtest(prices[:3], 2, 3, 100), {})

    def test_checks_preserve_unknowns_and_conflicts(self):
        checks = spec()["checks"]
        self.assertEqual(evaluate(checks, [])[0]["status"], "Insufficient evidence")
        self.assertEqual(evaluate(checks, [assets("E1", 99)])[0]["status"], "Unmet")
        self.assertEqual(evaluate(checks, [assets("E1", 100)])[0]["status"], "Met")
        result = evaluate(checks, [assets("E1", 80), assets("E2", 150)])[0]
        self.assertEqual(result["status"], "Conflicting evidence")
        self.assertEqual(result["evidence_ids"], ["E1", "E2"])

    def test_model_cannot_publish_unverified_claims(self):
        records = [assets("E1", 120), assets("E2", 99, "2024-12-31")]
        check = evaluate(spec()["checks"], records)
        valid = dict(check_id="assets", evidence_id="E1")
        proposal = dict(selections=[
            valid,
            {**valid, "value": 999},
            {**valid, "quote": "Invented quote"},
            {**valid, "conclusion": "Buy"},
            {**valid, "period": "2028-03-31"},
            {**valid, "evidence_id": "E2"},
            {**valid, "evidence_id": "fabricated"},
        ])
        self.assertEqual(validate_selections("fundamental", proposal, records, check), ([valid], 6))
        self.assertEqual(validate_selections("technical", {"selections": [valid]}, records, check), ([], 1))

    def test_demo_persists_original_decision_and_followup(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "research.db"
            store = Store(path)
            run_id = store.create(spec())
            run = run_research(store, run_id)
            self.assertEqual(len(run["stages"]), 4)
            self.assertTrue(all(stage["status"] == "complete" for stage in run["stages"].values()))
            self.assertEqual(run["snapshot"]["checks"][0]["status"], "Met")
            decision = store.add_entry(run_id, {"decision": "Watch"})
            store.add_entry(run_id, {"note": "Reviewed", "outcome": "Still watching"}, decision)
            reopened = Store(path)
            self.assertEqual(run_research(reopened, run_id), run)
            self.assertEqual(reopened.entries("DEMO")[0]["entry"], {"decision": "Watch"})
            self.assertEqual(reopened.entries("DEMO")[1]["parent_id"], decision)

    def test_failed_stage_reuses_snapshot_and_delays_red_team(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "test.db")
            run_id = store.create(spec(False))
            snapshot = collect(spec())
            roles = []

            def respond(role, payload, config):
                roles.append(role)
                if role == "fundamental" and roles.count(role) == 1:
                    return {"selections": [{"check_id": "assets", "evidence_id": "invented"}]}, 5, 3
                if role == "red_team":
                    self.assertIn("fundamental", payload["specialist_selections"])
                return {"selections": []}, 5, 3

            with patch("copilot.service.collect", return_value=snapshot) as collect_mock, patch.object(
                providers, "select_evidence", side_effect=respond
            ):
                first = run_research(store, run_id)
                last = run_research(store, run_id)
            self.assertEqual(first["stages"]["red_team"]["status"], "pending")
            self.assertEqual(first["stages"]["fundamental"]["selections"], [])
            self.assertEqual(last["stages"]["fundamental"]["tokens_in"], 10)
            self.assertEqual(roles, ["technical", "fundamental", "strategy", "fundamental", "red_team"])
            self.assertEqual(last["snapshot"], first["snapshot"])
            collect_mock.assert_called_once()

    def test_source_errors_remain_gaps(self):
        with patch.object(providers, "market_prices", side_effect=providers.ProviderError("Rate limited.")), patch.object(
            providers, "sec_evidence", return_value=([assets("stale", 500, "2000-01-01")], [])
        ):
            snapshot = collect(spec(False))
        self.assertEqual(snapshot["checks"][0]["status"], "Insufficient evidence")
        self.assertEqual(len(snapshot["excluded"]), 1)
        self.assertTrue(any("Rate limited" in issue for issue in snapshot["issues"]))

    def test_session_validation_rejects_stale_and_gapped_prices(self):
        clock = datetime(2025, 6, 30, 19, tzinfo=ZoneInfo("America/New_York"))
        valid = [{"date": day} for day in ("2025-06-26", "2025-06-27", "2025-06-30")]
        self.assertEqual(live_price_window(valid, clock), (valid, None))
        self.assertIn("stale", live_price_window(valid[:-1], clock)[1])
        self.assertIn("missing", live_price_window(valid[::2], clock)[1])
