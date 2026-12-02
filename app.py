"""Small standard-library server and data layer for the usage dashboard."""

from __future__ import annotations

import json
import math
import re
from datetime import date, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parent
DATA_FILE = ROOT / "service-usage.json"
STATIC_FILE = ROOT / "index.html"
_CACHE: dict[tuple[Path, int], tuple[list[dict], dict]] = {}


def load_usage(path: Path = DATA_FILE) -> tuple[list[dict], dict]:
    """Load records, remove exact repeats, normalize service casing, and count issues."""
    resolved = Path(path)
    mtime_ns = resolved.stat().st_mtime_ns
    cached = _CACHE.get((resolved, mtime_ns))
    if cached is not None:
        rows, cached_issues = cached
        return [dict(r) for r in rows], dict(cached_issues)

    raw = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("Usage data must be a JSON array")

    result: list[dict] = []
    seen: set[str] = set()
    canonical_names: dict[str, str] = {}
    issues = {"duplicates_removed": 0, "service_names_normalized": 0,
              "missing_latency": 0, "invalid_cost": 0}

    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            signature = json.dumps(item, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError):
            signature = repr(item)
        if signature in seen:
            issues["duplicates_removed"] += 1
            continue
        seen.add(signature)

        row = dict(item)
        original_name = str(row.get("service", "Unknown")).strip()
        key = original_name.casefold()
        row["service"] = canonical_names.setdefault(key, original_name)
        if row["service"] != original_name:
            issues["service_names_normalized"] += 1

        for field in ("requests", "errors"):
            try:
                value = float(row[field])
                if not math.isfinite(value) or value < 0:
                    raise ValueError
                row[field] = int(value)
            except (KeyError, TypeError, ValueError, OverflowError):
                row[field] = 0

        try:
            latency = float(row.get("p95_ms"))
            row["p95_ms"] = latency if math.isfinite(latency) and latency >= 0 else None
        except (TypeError, ValueError, OverflowError):
            row["p95_ms"] = None
        if row["p95_ms"] is None:
            issues["missing_latency"] += 1

        try:
            cost = float(row.get("cost_usd"))
            if not math.isfinite(cost) or cost < 0:
                raise ValueError
            row["cost_usd"] = round(cost, 2)
        except (TypeError, ValueError, OverflowError):
            row["cost_usd"] = None
            issues["invalid_cost"] += 1

        result.append(row)

    result.sort(key=lambda row: (row.get("date", ""), row["service"]))
    _CACHE.clear()
    _CACHE[(resolved, mtime_ns)] = ([dict(r) for r in result], dict(issues))
    return result, issues


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _summary(records: list[dict]) -> dict:
    requests = sum(row["requests"] for row in records)
    errors = sum(row["errors"] for row in records)
    latencies = sorted(row["p95_ms"] for row in records if row["p95_ms"] is not None)
    middle = len(latencies) // 2
    median_latency = (latencies[middle] if len(latencies) % 2 else
                      (latencies[middle - 1] + latencies[middle]) / 2) if latencies else None
    valid_costs = [row["cost_usd"] for row in records if row["cost_usd"] is not None]
    return {
        "requests": requests,
        "errors": errors,
        "error_rate": errors / requests if requests else 0,
        "cost_usd": round(sum(valid_costs), 2),
        "latency_median_ms": round(median_latency, 1) if median_latency is not None else None,
        "latency_samples": len(latencies),
    }


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _service_trend(rows: list[dict], latest: date | None) -> dict | None:
    """Compare latest 7 days against preceding 7 days for one service."""
    if latest is None:
        return None
    recent_start = latest - timedelta(days=6)
    previous_start = recent_start - timedelta(days=7)
    previous_end = recent_start - timedelta(days=1)

    recent: list[dict] = []
    previous: list[dict] = []
    for row in rows:
        row_date = _parse_date(row.get("date"))
        if row_date is None:
            continue
        if recent_start <= row_date <= latest:
            recent.append(row)
        elif previous_start <= row_date <= previous_end:
            previous.append(row)

    if len(recent) < 4 or len(previous) < 4:
        return None

    recent_summary = _summary(recent)
    previous_summary = _summary(previous)
    error_change = recent_summary["error_rate"] - previous_summary["error_rate"]
    recent_latency = [r["p95_ms"] for r in recent if r["p95_ms"] is not None]
    previous_latency = [r["p95_ms"] for r in previous if r["p95_ms"] is not None]
    rlat, plat = _mean(recent_latency), _mean(previous_latency)
    latency_change = (rlat / plat - 1) if rlat is not None and plat else 0.0
    return {
        "recent_error_rate": recent_summary["error_rate"],
        "previous_error_rate": previous_summary["error_rate"],
        "recent_latency_ms": round(rlat, 1) if rlat is not None else None,
        "previous_latency_ms": round(plat, 1) if plat is not None else None,
        "error_change": error_change,
        "latency_change": latency_change,
        "recent_days": len(recent),
        "previous_days": len(previous),
    }


def _service_rollups(records: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    dates = [_parse_date(row.get("date")) for row in records]
    valid_dates = [d for d in dates if d is not None]
    latest = max(valid_dates) if valid_dates else None

    for row in records:
        groups.setdefault(row["service"], []).append(row)
    result = []
    for name, rows in groups.items():
        total_requests = sum(row["requests"] for row in rows)
        errors = sum(row["errors"] for row in rows)
        latency = [row["p95_ms"] for row in rows if row["p95_ms"] is not None]
        costs = [row["cost_usd"] for row in rows if row["cost_usd"] is not None]
        trend = _service_trend(rows, latest)
        degraded = bool(trend and (trend["error_change"] >= 0.005 or trend["latency_change"] >= 0.35))
        result.append({
            "service": name,
            "region": rows[-1].get("region", "—"),
            "days": len(rows),
            "requests": total_requests,
            "errors": errors,
            "error_rate": errors / total_requests if total_requests else 0,
            "avg_daily_p95_ms": round(_mean(latency), 1) if latency else None,
            "latency_samples": len(latency),
            "cost_usd": round(sum(costs), 2),
            "invalid_cost_days": sum(row["cost_usd"] is None for row in rows),
            "trend": {
                "status": "degraded" if degraded else ("stable" if trend else "insufficient_window"),
                "error_change": trend["error_change"] if trend else None,
                "latency_change": trend["latency_change"] if trend else None,
            },
        })
    return sorted(result, key=lambda item: item["error_rate"], reverse=True)


def _alert_with_status(records: list[dict]) -> tuple[dict | None, str]:
    """Compare the latest 7 days to the preceding 7 for each service and report status."""
    valid_dates = [_parse_date(row.get("date")) for row in records]
    clean_dates = [d for d in valid_dates if d is not None]
    if not clean_dates:
        return None, "insufficient_window"

    latest = max(clean_dates)
    per_service: dict[str, list[dict]] = {}
    for row in records:
        per_service.setdefault(row["service"], []).append(row)

    comparable = 0
    candidates = []
    for name, rows in per_service.items():
        trend = _service_trend(rows, latest)
        if trend is None:
            continue
        comparable += 1
        if trend["error_change"] >= 0.005 or trend["latency_change"] >= 0.35:
            candidates.append({"service": name, **trend})

    if comparable == 0:
        return None, "insufficient_window"
    if not candidates:
        return None, "healthy"
    worst = max(candidates, key=lambda item: max(item["error_change"] / 0.005,
                                                 item["latency_change"] / 0.35))
    return worst, "degraded"


def _alert(records: list[dict]) -> dict | None:
    """Compare the latest 7 days to the preceding 7 for each service."""
    worst, _ = _alert_with_status(records)
    return worst


def build_usage_payload(query: dict[str, list[str]], path: Path = DATA_FILE) -> dict:
    """Filter usage records by query params and compute dashboard aggregations."""
    records, issues = load_usage(path)
    services = sorted({row["service"] for row in records})
    filtered = records
    service = query.get("service", [""])[0]
    start = query.get("start", [""])[0]
    end = query.get("end", [""])[0]
    search = query.get("search", [""])[0].strip().casefold()
    if service and service != "all":
        filtered = [r for r in filtered if r["service"] == service]
    if start:
        filtered = [r for r in filtered if r["date"] >= start]
    if end:
        filtered = [r for r in filtered if r["date"] <= end]
    if search:
        filtered = [r for r in filtered if search in r["service"].casefold()
                    or search in str(r.get("region", "")).casefold()]
    dates = sorted({row["date"] for row in records})
    alert, alert_status = _alert_with_status(filtered)
    return {
        "records": filtered,
        "summary": _summary(filtered),
        "services": services,
        "service_rollups": _service_rollups(filtered),
        "alert": alert,
        "alert_status": alert_status,
        "issues": issues,
        "range": {"min": dates[0] if dates else None, "max": dates[-1] if dates else None},
        "returned": len(filtered),
    }


class DashboardHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/usage":
            self._serve_api(parse_qs(parsed.query))
        elif parsed.path == "/favicon.ico":
            # No external icon asset is required; browsers commonly request this path.
            self.send_response(204)
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
        elif parsed.path in ("/", "/index.html"):
            self.path = "/index.html"
            super().do_GET()
        else:
            self.send_error(404, "Not found")

    def _serve_api(self, query: dict[str, list[str]]):
        try:
            payload = build_usage_payload(query)
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            body = json.dumps({"error": str(exc)}).encode("utf-8")
            self.send_response(500)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def log_message(self, format, *args):
        print(f"[{self.log_date_time_string()}] {format % args}")


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 8000), DashboardHandler)
    print("Usage dashboard running at http://127.0.0.1:8000")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping dashboard")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
