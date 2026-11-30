import unittest
from unittest.mock import patch

from copilot import providers


class ProviderTests(unittest.TestCase):
    @patch.dict("os.environ", {"ALPHA_VANTAGE_API_KEY": "test-key"})
    def test_prices_require_adjusted_close(self):
        series = {"Time Series (Daily)": {"2025-03-31": {"1. open": "8", "4. close": "10"}}}
        with patch.object(providers, "request", return_value=series):
            with self.assertRaisesRegex(providers.ProviderError, "missing adjusted bar"):
                providers.market_prices("TEST")
            series["Time Series (Daily)"]["2025-03-31"]["5. adjusted close"] = "5"
            self.assertEqual(providers.market_prices("TEST"), [
                {"date": "2025-03-31", "open": 4.0, "close": 5.0}
            ])

    @patch.dict("os.environ", {"SEC_USER_AGENT": "Copilot test@example.com"})
    def test_sec_keeps_conflicts_and_verbatim_excerpts(self):
        fact = dict(form="10-Q", end="2025-03-31", filed="2025-04-19", val=21, accn="123-45")
        excerpt = "Risk factors include supplier concentration. " * 5
        responses = [
            {"0": {"ticker": "TEST", "cik_str": 100}},
            {"facts": {"us-gaap": {"Assets": {"units": {"USD": [
                fact, {**fact, "val": 25, "form": "10-Q/A", "filed": "2025-04-20"},
                {**fact, "val": 31, "filed": "2025-07-01"},
            ]}}}}},
            {"filings": {"recent": dict(form=["10-K"], accessionNumber=["100-20"],
                                        primaryDocument=["report.htm"], filingDate=["2025-03-01"],
                                        reportDate=["2024-12-31"])}},
            f"<style>Hidden</style><p>{excerpt}</p>",
        ]
        with patch.object(providers, "request", side_effect=responses):
            rows, issues = providers.sec_evidence("TEST", "2025-06-30")
        self.assertEqual(issues, [])
        self.assertEqual([row["value"] for row in rows], [21, 25, excerpt.strip()])
        self.assertEqual(rows[-1]["period"], "2024-12-31")

    @patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"})
    def test_openai_requests_only_structured_ids(self):
        response = dict(choices=[dict(finish_reason="stop", message={"content": '{"selections":[]}'})],
                        usage=dict(prompt_tokens=12, completion_tokens=3))
        with patch.object(providers, "request", return_value=response) as request:
            result = providers.select_evidence("technical", {}, providers.model_config())
        self.assertEqual(result, ({"selections": []}, 12, 3))
        body = request.call_args.kwargs["body"]
        self.assertTrue(body["response_format"]["json_schema"]["strict"])
        self.assertEqual(body["max_completion_tokens"], 600)
