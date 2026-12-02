# Service pulse

A small operations dashboard for the supplied 30-day service usage data. It shows request volume, error rate, tracked spend, daily trends, service breakdowns, and a reliability alert when the latest seven days degrade against the preceding seven.

## Run

Requires Python 3.10 or newer. No third-party packages are needed.

```powershell
python app.py
```

Open <http://127.0.0.1:8000>. The JSON API is available at <http://127.0.0.1:8000/api/usage> and accepts optional `service`, `start`, `end`, and `search` query parameters. For example: `/api/usage?service=search&start=2026-10-10&end=2026-10-30`.

## Data handling

- Exact duplicate records are removed.
- Service names are matched case-insensitively and use the first spelling encountered.
- Missing latency remains unavailable and is excluded from latency summaries.
- Negative or invalid costs remain flagged and are excluded from spend totals.
- Error rate is computed from summed errors divided by summed requests. The dashboard labels latency summaries as an average of daily p95 readings, not a recomputed percentile.

The dashboard includes service, date-range, and text filters; trend charts; daily comparisons for the worsening-service alert; and a visible note describing data-quality corrections.

## Verify data handling

```powershell
python -m unittest -v
```

The workspace starts without Git metadata. Initialize a repository and publish it to a public Git host when you are ready; the included project files contain no credentials or external dependencies.
