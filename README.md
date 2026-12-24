# Personal Finance Tracker

Self-hosted household finance tracker for a Raspberry Pi 5, deployed with
Docker Compose and exposed only through an existing Cloudflare Tunnel. No
ports are forwarded on the router; nothing is reachable on the LAN except
through `cloudflared`.

## Stack

| Layer     | Choice                                                        |
|-----------|-----------------------------------------------------------------|
| Backend   | FastAPI (Python 3.12), SQLAlchemy, JWT auth (access + refresh) |
| Frontend  | React + Vite + Tailwind + Recharts, built to static files and served **by the same FastAPI process** (no separate web server) |
| Database  | Postgres 16 (`postgres:16-alpine`), ARM64-native                |
| Backups   | Alpine + cron sidecar, nightly `pg_dump` → gzip → local disk, optional `rclone` offsite mirror |
| Ingress   | Your existing host-level `cloudflared` — no container, no port-forwarding |

Full diagram: [`docs/architecture.md`](docs/architecture.md).

Everything binds to `127.0.0.1` only — three containers (`db`, `app`,
`backup`), no nginx, no extra frontend runtime. Soft memory limits total
~1GB, under your 1.5GB target with headroom.  (*Applicable for standalone deployment*)

## 1. Get the code onto the Pi

```bash
# On your dev machine: push this folder to a new GitHub repo, then...
git clone https://github.com/TinyServerlab/finance-tracker.git
cd finance-tracker
```

(Or `scp -r` the folder directly to the Pi if you'd rather skip git.)

## 2. Configure secrets

```bash
cp .env.example .env
nano .env
```

Fill in at minimum:
- `POSTGRES_PASSWORD` — any long random string
- `JWT_SECRET` — generate with `openssl rand -hex 32`
- `CORS_ORIGINS` — your public domain, e.g. `https://apps.tinyserverlab.in`
  (harmless in production since the frontend is served same-origin, but
  keep it correct for local dev against `npm run dev`)

## 3. Build and start

```bash
docker compose up -d --build
```

First boot creates the `finance` database and schema automatically via
`backend/scripts/init.sql` (Postgres only runs init scripts against an
empty data volume — re-running `up` later won't re-seed it).

Check everything is healthy:

```bash
docker compose ps
curl http://127.0.0.1:8090/api/health   # -> {"status":"ok"}
```

## 4. Create logins for the household

There's no self-registration by design — seed each person from the host:

```bash
docker compose exec app python scripts/seed_admin.py \
  --email you@example.com --name "Adam" --password 'choose-a-strong-password'

docker compose exec app python scripts/seed_admin.py \
  --email spouse@example.com --name "Eva --password 'another-strong-password'
```

Re-running with the same email updates that person's name/password
instead of duplicating them.


### Serving under a path (shared Caddy)

To serve the app at a sub-path such as `https://apps.tinyserverlab.in/finance`,
set `BASE_PATH=/finance` (the default in `docker-compose.yml`) and forward
the prefix to the container **unchanged**: use `handle`, not `handle_path`:

```caddy
handle /finance* {
	request_body {
		max_size 25MB
	}
	reverse_proxy finance-app:8000
}
```

The same image also works at a site root: leave `BASE_PATH` empty. With a
prefix set, a request to `/` redirects to `/finance/`, so a direct tunnel to
the container keeps working.

## 6. Updating later

```bash
git pull
docker compose up -d --build
```

This is the one-command update path — Compose rebuilds only what
changed and restarts in place. The `db` volume (and your data) is
untouched by rebuilds.

### Schema changes for an existing database

`init.sql` only runs against an empty data volume, so a database created
before a schema change needs the matching file from
`backend/scripts/migrations/` applied once (each is safe to re-run):

```bash
docker exec -i shared-postgres psql -U finance_db_user -d finance_db \
  < backend/scripts/migrations/001_subscriptions_savings.sql
```

- `001_subscriptions_savings.sql` — Subscriptions page and Savings Plan:
  `subscriptions` and `spending_caps` tables, an `essential` flag on
  categories (Dining Out / Entertainment / Shopping start as
  discretionary), and a starter "Subscriptions" category.
- `002_receipts_inflation.sql` — receipt scanning and the Inflation page:
  `receipts`, `receipt_items`, `products` and `cpi_reference` tables.
- `003_goals.sql` — Goals page: `savings_goals` and `goal_entries` tables.

## Budget, goals and pots

- **Savings Plan** tracks a monthly cap on any expense category.
- **Subscriptions** also suits fixed and yearly bills (rent, EMI, premiums):
  "Mark paid" logs the expense and moves the due date on.
- **Goals** holds money set aside: a goal (emergency fund) or a pot that
  fills up for a yearly bill. Moving money in or out is a transfer, so it
  never counts as spending. When a pot's bill is paid, take the money out of
  the pot and log the payment once, on Subscriptions.
- **Investments** is where SIP, PPF and similar contributions go. Don't also
  enter them as expenses.
- **Load a whole budget** from JSON (copy `budget.example.json` to
  `budget.json`, which git ignores). Without `--apply` it only previews:

  ```bash
  docker compose exec -T app python scripts/import_budget.py \
    --email you@example.com --apply < budget.json
  ```

## Receipt scanning and inflation tracking

- **Scan receipt** (Transactions, Receipts and Inflation pages) takes a photo
  or PDF. It's read in the background (store, date, total and each line
  item), then you review everything before it's saved. Nothing is recorded
  until you do. If an expense with the same amount was already entered
  within a day, you can attach the receipt to it instead of adding a
  duplicate. Receipts still being read or waiting for review are listed on
  the Receipts page.
- **Choose the reader** with `OCR_ENGINE` in `.env` (default `auto`):

  | Engine | Setup | Privacy | Accuracy / speed |
  |---|---|---|---|
  | `claude` | `ANTHROPIC_API_KEY` | image sent to Anthropic | best; seconds |
  | `ollama` | the shared Ollama from `Pi5Lab/shared-infra` (see below), then `OLLAMA_URL=http://shared-ollama:11434` | stays on the Pi | good; a minute or more per receipt on a Pi 5, ~4 GB RAM while reading |
  | `tesseract` | nothing (built into the image) | stays on the Pi | store/date/total usually right, items rough; seconds |

  `auto` uses Claude if a key is set, else Ollama if `OLLAMA_URL` is set,
  else Tesseract. E-receipt PDFs are read from their text layer by the local
  engines, which is more reliable than OCR. Receipt files are stored in the
  `app_uploads` volume, which the nightly `pg_dump` does **not** include.
- **Shared Ollama.** Ollama isn't part of this repo; it runs as a shared
  service from `Pi5Lab/shared-infra`, like Postgres and Caddy. The app expects
  container `shared-ollama` on the external network `shared-ai`, and
  `docker-compose.yml` joins that network, so create it before starting the
  app (`docker network create shared-ai` if you don't run Ollama at all).
  One-time model download: `docker exec shared-ollama ollama pull qwen2.5vl:3b`.
- **Inflation** compares each item's price per kg / litre / piece over time
  (so smaller packs at the same price count as a rise), builds your own
  spend-weighted basket index, flags shrinkflation, and shows which store is
  cheapest for items bought in more than one place. Enter official CPI
  values by month to compare against it. The Savings Plan uses your rate (or
  CPI) to show next year's cost of today's spending.
- **Receipts** lists scanned bills by Indian financial year. Tag the ones
  that support a deduction (80C, 80D, 80G, HRA) and export them as CSV at
  filing time.

Tests for the price/index maths and the receipt text parser: `cd backend && python -m pytest tests`
(needs `pytest`).

## Backups

- Nightly, automatic, no setup required: the `backup` container dumps
  Postgres to `./backups/finance_<timestamp>.sql.gz` on the Pi's local
  disk every night at 02:30 and prunes anything older than
  `BACKUP_RETENTION_DAYS` (default 14).
- Restore a dump:
  ```bash
  gunzip -c backups/finance_20260917_023000.sql.gz | \
    docker compose exec -T db psql -U finance_app -d finance
  ```
- Optional offsite copy: set `RCLONE_REMOTE` in `.env` to a remote you've
  configured (`docker compose exec backup rclone config`, one-time), and
  every nightly run also mirrors to it.
- Run a backup on demand: `docker compose exec backup /app/backup.sh`

## Local development (optional)

You don't need this on the Pi — it's only for iterating on the frontend
with hot reload against a local backend:

```bash
docker compose up -d db          # just the database
cd backend && pip install -r requirements.txt
DATABASE_URL=postgresql+psycopg://finance_app:<pw>@localhost:5434/finance \
  JWT_SECRET=dev-secret uvicorn app.main:app --reload
# in another terminal
cd frontend && npm install && npm run dev   # http://localhost:5173, proxies /api to :8000
```

## Repo layout

```
finance-tracker/
├── docker-compose.yml
├── .env.example
├── backend/            # FastAPI app (also serves the built frontend)
│   ├── Dockerfile      # multi-stage: builds frontend, then Python image
│   ├── app/
│   └── scripts/        # init.sql, seed_admin.py
├── frontend/           # React + Vite + Tailwind SPA
├── backup/             # cron + pg_dump sidecar
├── cloudflare/          # ingress config snippet
└── docs/architecture.md
```

## How-to Live demo
Refer https://youtu.be/pdU-Lj9ABnA
