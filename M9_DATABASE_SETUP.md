# Border Surveillance — M9.1 and M9.2 database setup

This guide establishes PostgreSQL 18 and the first relational schema while leaving the existing AI pipeline unchanged.

## Why two database accounts?

- `border_admin`: owns and migrates the schema. Use only for Alembic migrations and controlled administration.
- `border_app`: restricted runtime account for future FastAPI reads/writes. It is not a superuser and cannot create/alter/drop tables.

The PostgreSQL service is bound to host loopback (`127.0.0.1`) and also joins the named Docker network `border-surveillance-db-net`. This lets a local Windows tool connect through `localhost:5432` while a container attached to the same network connects to `db:5432`. If port 5432 is already occupied on Windows, change the host mapping to `127.0.0.1:5433:5432` and change only the host connection URLs to port 5433.

## Windows PowerShell setup

Run from the repository root:

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Generate two passwords. Put the first into `POSTGRES_ADMIN_PASSWORD` and the second into `POSTGRES_APP_PASSWORD`. Replace the corresponding password placeholders in all four database URLs. Keep passwords URL-safe; the command above generates URL-safe values.

Start and inspect the database:

```powershell
docker compose -f docker-compose.db.yml config
docker compose -f docker-compose.db.yml up -d
docker compose -f docker-compose.db.yml ps
docker compose -f docker-compose.db.yml logs db
```

Validate both roles:

```powershell
docker compose -f docker-compose.db.yml exec db psql -U border_admin -d border_surveillance -c "SELECT current_database(), current_user, version();"
docker compose -f docker-compose.db.yml exec db psql -U border_app -d border_surveillance -c "SELECT current_database(), current_user;"
```

## Connect your existing Docker engine container

Attach it to the shared network (only once):

```powershell
docker network connect border-surveillance-db-net border-surveillance-dev
```

Inside the container, use `DB_TARGET=docker`; the Python settings and Alembic configuration then select `DATABASE_URL_DOCKER` and `DATABASE_MIGRATION_URL_DOCKER` from the root `.env`.

```bash
cd /workspace/backend
python -m pip install -r requirements.txt
export DB_TARGET=docker
PYTHONPATH=. python -m unittest discover -s tests -v
alembic -c alembic.ini upgrade head
python scripts/check_db.py
python scripts/inspect_schema.py
```

For host-side Python, set `DB_TARGET=host` and run those commands from the `backend` directory.

## Schema contents

| Table | Purpose |
|---|---|
| `cameras` | Persistent camera registry; stream credentials are represented only by a secret-manager reference. |
| `zones` | Current restricted/monitored/permitted polygons and selected classes. |
| `zone_config_versions` | Immutable JSON snapshots of each camera's zone configuration version. |
| `model_versions` | Model identity, framework, task, checkpoint hash, class catalog and inference configuration. No model weight files are stored in PostgreSQL. |
| `analysis_runs` | One row for each processing execution, including source video metadata, status, configuration and summary. |
| `analysis_run_models` | Which model versions and settings were used by each run. |
| `media_assets` | References and metadata for source/annotated videos, frame images, JSONL/CSV exports and anomaly reports. Actual media bytes live in file/object storage. |
| `tracks` | Run-scoped identities for ByteTrack tracks. Tracker IDs are not treated as globally unique. |
| `detections` | Per-frame observations from COCO, plate and face models, including confidence, boxes and OCR association. |
| `track_observations` | Per-frame trajectory and temporal features for stable tracks. |
| `zone_occupancy_snapshots` | Per-zone person/vehicle counts, vehicle metadata, track IDs and density/occupancy metrics. |
| `events` | Immutable source events from intrusion, loitering, crowd and future event producers. Original event JSON is retained. |
| `anomaly_assessments` | Binary classifier scores and VideoMAE category/probabilities for a video analysis run. |
| `alerts` | Explainable operator-facing alerts, priority, cause, lifecycle, deduplication key and occurrence count. |
| `alert_events` | Many-to-many relationship between a consolidated alert and its underlying events. |
| `alert_status_history` | Audit trail of acknowledgement, investigation, resolution and dismissal changes. |
| `event_evidence` / `alert_evidence` | References to snapshots, clips or other stored evidence. |

## Time and frame conventions

- `frame_index` is zero-based, matching the current `video_pipeline.py`.
- `frame_number` is a one-based display number when needed by the UI.
- `video_timestamp_ms` is elapsed time from the beginning of the source video.
- `occurred_at_utc` / `capture_started_at_utc` remain nullable unless the camera/source metadata provides a trustworthy absolute time.
- `created_at` records when the database row was written; it is not a substitute for source capture time.

## High-volume data strategy

The schema keeps structured detection and track observations in relational tables, but large MP4/JPEG/JSONL payloads are stored outside PostgreSQL. `media_assets` records storage provider, key/URI, checksum, file size and metadata. This works with local storage now and object storage (for example S3-compatible or Azure Blob) later.

The initial schema includes indexes for common camera/run/frame/time queries. Detection and track-observation tables are not partitioned yet. We should choose partition size and retention policy after measuring ingest rates and deployment volumes; premature partitioning would complicate the initial local setup.

## Initial migration management

The first migration is explicit and static. Future schema edits should be made in ORM models and captured in a **new** Alembic revision:

```bash
alembic revision --autogenerate -m "describe schema change"
alembic upgrade head
```

Review generated migrations before applying them. Never edit an already-applied migration to change production schema history.

## Database role initialization caveat

PostgreSQL init scripts run only against a new/empty data directory. If the `border-surveillance-postgres-data` volume already exists from an earlier attempt, the `border_app` role initialization script is skipped. In that case, create the app role explicitly as an administrator:

```sql
CREATE ROLE border_app LOGIN PASSWORD 'YOUR_APP_PASSWORD';
GRANT CONNECT ON DATABASE border_surveillance TO border_app;
GRANT USAGE ON SCHEMA public TO border_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO border_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO border_app;
ALTER DEFAULT PRIVILEGES FOR ROLE border_admin IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO border_app;
ALTER DEFAULT PRIVILEGES FOR ROLE border_admin IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO border_app;
```

Do not delete the database volume to rerun initialization if it contains any data.
