import json
import tempfile
import unittest
from pathlib import Path

from app import _alert, _alert_with_status, _service_rollups, _summary, build_usage_payload, load_usage


class UsageDataTests(unittest.TestCase):
    def test_loader_cleans_known_data_edges(self):
        rows = [
            {"date": "2026-10-01", "service": "payments-api", "region": "ap-south-1", "requests": 100, "errors": 2, "p95_ms": None, "cost_usd": 10},
            {"date": "2026-10-01", "service": "payments-api", "region": "ap-south-1", "requests": 100, "errors": 2, "p95_ms": None, "cost_usd": 10},
            {"date": "2026-10-02", "service": "Payments-API", "region": "ap-south-1", "requests": 100, "errors": 5, "p95_ms": 200, "cost_usd": -4},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "usage.json"
            path.write_text(json.dumps(rows), encoding="utf-8")
            clean, issues = load_usage(path)

        self.assertEqual(len(clean), 2)
        self.assertEqual([row["service"] for row in clean], ["payments-api"] * 2)
        self.assertIsNone(clean[0]["p95_ms"])
        self.assertIsNone(clean[1]["cost_usd"])
        self.assertEqual(issues, {"duplicates_removed": 1, "service_names_normalized": 1,
                                  "missing_latency": 1, "invalid_cost": 1})

    def test_summary_excludes_invalid_cost_and_keeps_missing_latency_out(self):
        records = [
            {"service": "search", "requests": 100, "errors": 5, "p95_ms": None, "cost_usd": 12.5},
            {"service": "search", "requests": 100, "errors": 1, "p95_ms": 200, "cost_usd": None},
        ]
        summary = _summary(records)
        self.assertEqual(summary["requests"], 200)
        self.assertEqual(summary["error_rate"], .03)
        self.assertEqual(summary["cost_usd"], 12.5)
        self.assertEqual(summary["latency_median_ms"], 200)
        self.assertEqual(summary["latency_samples"], 1)

    def test_search_worsening_is_detected_across_comparison_windows(self):
        records = []
        for day in range(1, 15):
            records.append({"date": f"2026-10-{day:02d}", "service": "search", "requests": 1000,
                            "errors": 10 if day <= 7 else 70, "p95_ms": 200 if day <= 7 else 300,
                            "cost_usd": 1})
        alert = _alert(records)
        self.assertEqual(alert["service"], "search")
        self.assertGreater(alert["error_change"], 0)

    def test_rollups_do_not_count_invalid_cost(self):
        rows = [{"service": "reports", "region": "eu-west-1", "requests": 5, "errors": 1,
                 "p95_ms": 100, "cost_usd": None}]
        rollup = _service_rollups(rows)[0]
        self.assertEqual(rollup["cost_usd"], 0)
        self.assertEqual(rollup["invalid_cost_days"], 1)

    def test_alert_status_distinguishes_short_window_from_healthy(self):
        short = [{"date": f"2026-10-{day:02d}", "service": "auth-api", "requests": 1000,
                  "errors": 2, "p95_ms": 90, "cost_usd": 10} for day in range(1, 7)]
        alert, status = _alert_with_status(short)
        self.assertIsNone(alert)
        self.assertEqual(status, "insufficient_window")

        steady = [{"date": f"2026-10-{day:02d}", "service": "auth-api", "requests": 1000,
                   "errors": 2, "p95_ms": 90, "cost_usd": 10} for day in range(1, 15)]
        alert, status = _alert_with_status(steady)
        self.assertIsNone(alert)
        self.assertEqual(status, "healthy")

    def test_build_usage_payload_filters_by_service_date_and_search(self):
        rows = [
            {"date": "2026-10-01", "service": "search", "region": "ap-southeast-1", "requests": 200, "errors": 2, "p95_ms": 200, "cost_usd": 10},
            {"date": "2026-10-02", "service": "search", "region": "ap-southeast-1", "requests": 300, "errors": 6, "p95_ms": 240, "cost_usd": 12},
            {"date": "2026-10-02", "service": "reports", "region": "eu-west-1", "requests": 50, "errors": 1, "p95_ms": 900, "cost_usd": 8},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "usage.json"
            path.write_text(json.dumps(rows), encoding="utf-8")
            payload = build_usage_payload({"start": ["2026-10-02"], "end": ["2026-10-02"], "search": ["EU-WEST"]}, path=path)

        self.assertEqual(payload["returned"], 1)
        self.assertEqual(payload["service_rollups"][0]["service"], "reports")
        self.assertEqual(payload["alert_status"], "insufficient_window")
        self.assertEqual(payload["summary"]["requests"], 50)


if __name__ == "__main__":
    unittest.main()
