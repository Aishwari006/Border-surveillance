# M9.1 + M9.2 — PostgreSQL database foundation

This package adds the first relational database foundation to the existing Border Surveillance repository. It does **not** modify `border-ai-engine/` or change the current video pipeline.

## What's included

- PostgreSQL 18 Docker Compose service with a persistent named volume.
- A restricted `border_app` runtime role and a separate `border_admin` migration role.
- SQLAlchemy 2.x models for cameras, zones/config versions, model versions, analysis runs, media assets, detections, tracks, track observations, zone occupancy snapshots, events, anomaly assessments, alerts, alert history and evidence links.
- An explicit Alembic initial migration (`0001_initial_schema`). The migration is static and does not import live ORM metadata.
- Database connection and schema inspection scripts.
- Schema-only unit tests that do not require a running PostgreSQL server.

## 1. Put the files in the repository

Extract the additive package into the repository root. Preserve your existing `border-ai-engine/`, `models/`, `test_videos/`, `runs/` and `camera_configs/` folders. This package does not contain replacement AI-engine files.

The files are expected to look like:

```text
border-surveillance/
├── border-ai-engine/
├── backend/
├── docker-compose.db.yml
├── .env.example
└── M9_DATABASE_SETUP.md
```

## 2. Create the root `.env`

From PowerShell at the repository root:

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Generate two separate passwords and update `.env`:

- `POSTGRES_ADMIN_PASSWORD`
- `POSTGRES_APP_PASSWORD`

Use the same respective password values in the host and Docker database URLs. `token_urlsafe(32)` creates URL-safe characters, so the password can be used directly in these connection URLs.

Do not commit `.env` to Git. Commit `.env.example` only.

## 3. Start PostgreSQL

```powershell
docker compose -f docker-compose.db.yml config
docker compose -f docker-compose.db.yml up -d
docker compose -f docker-compose.db.yml ps
```

The database is published only on `127.0.0.1:5432` for host access. The named Docker network is `border-surveillance-db-net`; the persistent volume is `border-surveillance-postgres-data`. If port 5432 is already in use, change the host side to `127.0.0.1:5433:5432` and update the host URLs to port 5433; the Docker-network URLs remain on port 5432.

Verify the admin and runtime roles:

```powershell
docker compose -f docker-compose.db.yml exec db psql -U border_admin -d border_surveillance -c "SELECT current_database(), current_user, version();"
docker compose -f docker-compose.db.yml exec db psql -U border_app -d border_surveillance -c "SELECT current_database(), current_user;"
```

The `border_app` user is deliberately not a PostgreSQL superuser and is not granted schema-creation privileges. Use `border_admin` for migrations and `border_app` for future API runtime queries.

> The init script runs only when the named database volume is first initialized. If you already created this volume before adding the app-role init script, the script will not run again automatically. Create the role manually using the SQL instructions in `M9_DATABASE_SETUP.md`; do not delete the volume just to rerun initialization.

## 4. Connect the existing Docker development container

If the AI engine is running in your existing `border-surveillance-dev` container, attach it to the database network once from PowerShell:

```powershell
docker network connect border-surveillance-db-net border-surveillance-dev
```

If Docker reports that the container is already connected, no action is needed. Inside that container, `db` resolves to the PostgreSQL service name.

## 5. Install backend database dependencies

Inside your development container:

```bash
cd /workspace/backend
python -m pip install -r requirements.txt
```

Run the schema tests (they do not need PostgreSQL):

```bash
PYTHONPATH=. python -m unittest discover -s tests -v
```

## 6. Apply the initial database schema

Inside the development container:

```bash
export DB_TARGET=docker
cd /workspace/backend
alembic -c alembic.ini upgrade head
python scripts/check_db.py
python scripts/inspect_schema.py
```

If running Python directly on Windows instead, leave `DB_TARGET=host` in `.env`, install `backend/requirements.txt` in that Python environment, and run the same Alembic commands from `backend/`.

## 7. Useful database commands

```powershell
# Status and logs
docker compose -f docker-compose.db.yml ps
docker compose -f docker-compose.db.yml logs -f db

# Open psql as administrator
docker compose -f docker-compose.db.yml exec db psql -U border_admin -d border_surveillance

# Stop PostgreSQL without deleting its data
docker compose -f docker-compose.db.yml down

# Start it again later
docker compose -f docker-compose.db.yml up -d
```

Do **not** use `docker compose down -v` unless you intentionally want to delete the database volume and all stored records.

## Scope boundary

M9.1 and M9.2 only set up PostgreSQL and the initial schema. This phase does not yet write AI-engine data into PostgreSQL and does not expose API endpoints. Those are M9.3/M9.4. The current JSON/JSONL/CSV exports remain unchanged until the ingestion integration is implemented and validated.


## Operator authentication

The dashboard now uses a two-account username/password login. See `AUTHENTICATION_SETUP.md` and `.env.auth.example` for setup. Merge those variables into the repository-root `.env` and configure the same values as private environment variables on the backend deployment. Keep the existing `API_INTERNAL_KEY`: the AI worker continues to use it, while browser operators authenticate with an HTTP-only signed session cookie. Deploy the updated frontend and backend together, preserving same-origin `/api` proxying.
