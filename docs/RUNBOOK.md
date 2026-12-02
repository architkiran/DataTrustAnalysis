# Runbook: going live

Everything below is configuration only. No code changes are needed.

## 1. Hosted Postgres
Create a free Neon (or Supabase) project and copy the connection string, for example
`postgresql://user:pass@host/db?sslmode=require`.

## 2. Unattended collection (GitHub Actions)
In the repository settings add these secrets:

| Secret | Value |
|---|---|
| `DATABASE_URL` | the connection string above |
| `SEC_USER_AGENT` | `DataTrustLayer your.name your@email.com` (a real contact is required by the SEC) |
| `SLACK_WEBHOOK_URL` | optional |

Then run the `collect` workflow once with "Run workflow". After that it runs hourly: it pulls only the sources that are due, refreshes the dbt lineage (full `dbt build` every 6 hours), runs all checks, opens incidents and alerts. GitHub disables scheduled workflows after 60 days without repository activity, so push a commit now and then.

## 3. API and demo
Deploy the API anywhere that runs a container (Render, Fly.io, Railway) with `DATABASE_URL` set and start command
`uvicorn api.main:app --host 0.0.0.0 --port 8000`. Deploy `web/` to Vercel with `NEXT_PUBLIC_API_URL` pointing at the API.

## 4. Review incidents (needed for the false-alarm rate)
```bash
python -m datatrust.review list
python -m datatrust.review mark 12 real     # or: false
```

## 5. After 4 to 6 weeks of data
```bash
python -m datatrust.stats        # real-world observation numbers
python -m datatrust.benchmark 5  # controlled fault test, writes results/controlled_test.{json,md}
```
Copy those numbers, and only those, into the README results table and the resume bullets.

## Local run
```bash
cp .env.example .env    # set SEC_USER_AGENT
docker compose up --build
```
