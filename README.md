# Service pulse

An actionable morning-triage dashboard for the supplied 30-day usage dataset across eight services. Built with Python's standard library and vanilla HTML/CSS/JS so an engineer can run and inspect it with one command and zero dependency setup.

## Run

Requires Python 3.10 or newer. No third-party packages are needed.

```powershell
python app.py
```

Open <http://127.0.0.1:8000>. The JSON API is available at <http://127.0.0.1:8000/api/usage> and accepts optional `service`, `start`, `end`, and `search` query parameters (for example `/api/usage?service=search&start=2026-10-10&end=2026-10-30`).

## What it shows

- **Morning triage & degradation alert:** Compares the latest 7 days against the preceding 7 days per service, automatically surfacing `search` when error rate (+0.50 pp threshold) or average daily p95 latency (+35% threshold) degrades, with a one-click **Inspect** action. When fewer than 14 days are selected, it reports `insufficient_window` rather than falsely claiming services are healthy.
- **Decision KPIs:** Total requests with daily volume spark-bars, aggregate error rate (summed errors / summed requests), and tracked spend.
- **Interactive filters & URL sync:** `30d` / `14d` / `7d` presets, service selector, date range inputs, debounced service/region search, and click-to-isolate rows on the reliability watchlist and breakdown table — synced to URL query parameters.
- **Interactive daily trend chart:** Switch between **Traffic & Error Rate**, **Latency (avg daily p95)**, and **Daily Spend**, with pointer scrubbing and keyboard arrow-key inspection.

## Data handling

- **Exact duplicate removed:** Deduplicates identical records (`2026-10-12`, `payments-api`).
- **Service casing normalized:** Matches service names case-insensitively using the first spelling encountered (`Payments-API` -> `payments-api`).
- **Missing latency preserved:** Keeps `null` `p95_ms` entries unavailable (`2026-10-05` `media-resize`, `2026-10-15` `auth-api`) and excludes them from averages instead of coercing to `0`.
- **Invalid/negative cost excluded:** Flags negative `cost_usd` (`-130.28` on `2026-10-09` `search`), excludes it from spend totals, and marks affected rows in the breakdown table and data-hygiene note.
- **Honest aggregation:** Error rate is computed from summed errors divided by summed requests; latency rollups are explicitly labeled as averages of daily p95 readings rather than recomputed percentiles.

## Verify data handling

```powershell
python -m unittest -v
```

## What I'd change next

- **Separate ingestion validation for mislabeled rows:** On `2026-10-19`, the dataset has a row labeled `Payments-API` (`588,035` requests, `46 ms` p95) while `web-gateway` is missing on that date. Normalizing casing alone turns that into a second `payments-api` row (`31` rows vs `29` for `web-gateway`). With more time, I'd flag duplicate `(date, service)` keys and anomalous traffic-profile swaps in a dedicated data-quality report rather than only deduplicating exact matches.
- **Production storage & schema validation:** Back `/api/usage` with SQLite or DuckDB and explicit per-day rollup caching instead of in-memory JSON filtering, plus end-to-end browser tests for chart scrubbing and keyboard navigation.
