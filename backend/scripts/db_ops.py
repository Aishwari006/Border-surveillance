"""Safe PostgreSQL operations for the Border Surveillance project.

Run this script from the repository root on the Docker host (Windows PowerShell
or a shell with the Docker Compose CLI). It performs database operations through
the existing PostgreSQL Compose service; it does not connect to PostgreSQL from
this Python process.

Commands:
    python backend/scripts/db_ops.py health
    python backend/scripts/db_ops.py backup
    python backend/scripts/db_ops.py restore-test --backup-file backups/postgres/<file>.dump

The restore-test command restores into a uniquely named temporary database and
never overwrites the live border_surveillance database.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_TABLES = (
    "cameras",
    "camera_calibration_assets",
    "zone_config_versions",
    "zones",
    "model_versions",
    "analysis_runs",
    "analysis_run_steps",
    "worker_nodes",
    "analysis_run_models",
    "media_assets",
    "tracks",
    "detections",
    "track_observations",
    "zone_occupancy_snapshots",
    "events",
    "anomaly_assessments",
    "alerts",
    "alert_events",
    "alert_status_history",
    "event_evidence",
    "alert_evidence",
)


class DatabaseOperationError(RuntimeError):
    """Raised when a database operation cannot be completed safely."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_pipe_rows(output: str) -> dict[str, int]:
    """Parse psql output formatted as table_name|count."""
    parsed: dict[str, int] = {}
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split("|", 1)
        if len(parts) != 2:
            continue
        name, value = parts
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
            continue
        try:
            parsed[name] = int(value)
        except ValueError:
            continue
    return parsed


def verify_manifest(backup_path: Path, manifest_path: Path | None = None) -> dict[str, Any]:
    """Verify the backup exists and its bytes match the adjacent JSON manifest."""
    backup_path = backup_path.resolve()
    manifest_path = manifest_path or Path(str(backup_path) + ".manifest.json")
    if not backup_path.is_file():
        raise DatabaseOperationError(f"Backup file does not exist: {backup_path}")
    if backup_path.stat().st_size == 0:
        raise DatabaseOperationError("Backup file is empty.")
    if not manifest_path.is_file():
        raise DatabaseOperationError(f"Backup manifest is missing: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatabaseOperationError(f"Could not read backup manifest: {exc}") from exc
    actual_hash = sha256_file(backup_path)
    expected_hash = str(manifest.get("sha256", ""))
    if not expected_hash or actual_hash.lower() != expected_hash.lower():
        raise DatabaseOperationError(
            "Backup SHA-256 verification failed. Do not restore this file."
        )
    expected_size = manifest.get("size_bytes")
    if expected_size is not None and int(expected_size) != backup_path.stat().st_size:
        raise DatabaseOperationError("Backup file size does not match its manifest.")
    return manifest


class ComposeDatabase:
    def __init__(
        self,
        compose_file: Path,
        service: str = "db",
        database: str = "border_surveillance",
        admin_user: str = "border_admin",
    ) -> None:
        self.compose_file = compose_file.resolve()
        self.service = service
        self.database = database
        self.admin_user = admin_user
        if not self.compose_file.is_file():
            raise DatabaseOperationError(
                f"Docker Compose file not found: {self.compose_file}. "
                "Run the command from the repository root or pass --compose-file."
            )
        self.prefix = ["docker", "compose", "-f", str(self.compose_file)]

    def run(self, args: Sequence[str], *, capture: bool = True) -> subprocess.CompletedProcess[str]:
        command = self.prefix + list(args)
        result = subprocess.run(
            command,
            cwd=str(PROJECT_ROOT),
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=capture,
            check=False,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            raise DatabaseOperationError(
                f"Docker Compose command failed (exit {result.returncode}): "
                f"{' '.join(command)}\n{detail}"
            )
        return result

    def exec(self, *args: str) -> str:
        result = self.run(["exec", "-T", self.service, *args])
        return (result.stdout or "").strip()

    def psql(self, query: str, database: str | None = None) -> str:
        return self.exec(
            "psql", "-X", "-A", "-t", "-F", "|", "-v", "ON_ERROR_STOP=1",
            "-U", self.admin_user, "-d", database or self.database, "-c", query,
        )

    def table_counts(self, database: str | None = None) -> dict[str, int]:
        clauses = [f"SELECT '{table}', COUNT(*) FROM public.{table}" for table in EXPECTED_TABLES]
        output = self.psql(" UNION ALL ".join(clauses) + " ORDER BY 1", database)
        parsed = parse_pipe_rows(output)
        missing = sorted(set(EXPECTED_TABLES) - set(parsed))
        if missing:
            raise DatabaseOperationError(
                "The database is missing expected tables or count output: " + ", ".join(missing)
            )
        return parsed

    def schema_revisions(self, database: str | None = None) -> list[str]:
        output = self.psql(
            "SELECT version_num FROM public.alembic_version ORDER BY version_num",
            database,
        )
        return [line.strip() for line in output.splitlines() if line.strip()]

    def server_version(self) -> str:
        return self.psql("SHOW server_version")

    def database_size(self, database: str | None = None) -> str:
        return self.psql(
            "SELECT pg_size_pretty(pg_database_size(current_database()))",
            database,
        )


def make_database(args: argparse.Namespace) -> ComposeDatabase:
    compose_file = Path(args.compose_file) if args.compose_file else PROJECT_ROOT / "docker-compose.db.yml"
    return ComposeDatabase(
        compose_file=compose_file,
        service=args.service,
        database=args.database,
        admin_user=args.admin_user,
    )


def command_health(args: argparse.Namespace) -> int:
    db = make_database(args)
    print("PostgreSQL server:", db.server_version())
    print("Database:", db.database)
    print("Database size:", db.database_size())
    print("Alembic revision(s):", ", ".join(db.schema_revisions()) or "none")
    counts = db.table_counts()
    print("Application tables:", len(counts))
    for table, count in sorted(counts.items()):
        print(f"  {table}: {count}")
    unvalidated_fks = int(db.psql(
        "SELECT COUNT(*) FROM pg_constraint WHERE contype = 'f' AND NOT convalidated"
    ) or "0")
    print("Unvalidated foreign-key constraints:", unvalidated_fks)
    if unvalidated_fks:
        raise DatabaseOperationError("Database contains unvalidated foreign-key constraints.")
    print("Database operational check: PASS")
    return 0


def command_backup(args: argparse.Namespace) -> int:
    db = make_database(args)
    backup_dir = Path(args.backup_dir)
    if not backup_dir.is_absolute():
        backup_dir = (PROJECT_ROOT / backup_dir).resolve()
    backup_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    filename = f"border_surveillance_{stamp}.dump"
    remote_path = f"/tmp/{filename}"
    destination = backup_dir / filename
    manifest_path = Path(str(destination) + ".manifest.json")

    print("Creating PostgreSQL custom-format backup...")
    try:
        db.exec(
            "pg_dump", "--format=custom", "--compress=6", "--no-owner", "--no-acl",
            "--username", db.admin_user, "--dbname", db.database, "--file", remote_path,
        )
        # Check that pg_restore can read the archive before copying it out.
        archive_listing = db.exec("pg_restore", "--list", remote_path)
        if not archive_listing.strip():
            raise DatabaseOperationError("pg_restore returned an empty archive listing.")
        db.run(["cp", f"{db.service}:{remote_path}", str(destination)])
    finally:
        try:
            db.exec("rm", "-f", remote_path)
        except Exception:
            pass

    if not destination.is_file() or destination.stat().st_size == 0:
        raise DatabaseOperationError("Backup copy was not created or is empty.")

    manifest = {
        "backup_format": "postgresql_custom",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "database": db.database,
        "postgres_server_version": db.server_version(),
        "alembic_revisions": db.schema_revisions(),
        "file_name": destination.name,
        "size_bytes": destination.stat().st_size,
        "sha256": sha256_file(destination),
        "archive_listing_verified": True,
        "notes": "Database dump only. Media files referenced by media_assets require a separate file/object-storage backup.",
    }
    temporary_manifest = Path(str(manifest_path) + ".tmp")
    temporary_manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    os.replace(temporary_manifest, manifest_path)

    # Re-read the manifest and verify bytes after it has been written.
    verify_manifest(destination, manifest_path)
    print("Backup created and SHA-256 verified:", destination)
    print("Manifest:", manifest_path)
    print("Size bytes:", manifest["size_bytes"])
    print("SHA-256:", manifest["sha256"])
    print("Backup verification: PASS")
    return 0


def command_restore_test(args: argparse.Namespace) -> int:
    db = make_database(args)
    backup_path = Path(args.backup_file)
    if not backup_path.is_absolute():
        backup_path = (PROJECT_ROOT / backup_path).resolve()
    manifest = verify_manifest(backup_path)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    temporary_database = f"border_restore_verify_{stamp}_{uuid.uuid4().hex[:6]}".lower()
    remote_path = f"/tmp/{backup_path.name}"
    created = False
    try:
        print("Copying backup into PostgreSQL container...")
        db.run(["cp", str(backup_path), f"{db.service}:{remote_path}"])
        db.exec("pg_restore", "--list", remote_path)

        print("Creating isolated restore-test database:", temporary_database)
        db.exec("createdb", "--username", db.admin_user, "--owner", db.admin_user, temporary_database)
        created = True

        print("Restoring backup into isolated database...")
        db.exec(
            "pg_restore", "--exit-on-error", "--no-owner", "--no-acl",
            "--username", db.admin_user, "--dbname", temporary_database, remote_path,
        )

        restored_counts = db.table_counts(temporary_database)
        restored_revisions = db.schema_revisions(temporary_database)
        expected_revisions = manifest.get("alembic_revisions", [])
        if expected_revisions and restored_revisions != expected_revisions:
            raise DatabaseOperationError(
                f"Restored Alembic revision(s) differ from the backup manifest: "
                f"expected {expected_revisions}, got {restored_revisions}."
            )
        unvalidated_fks = int(db.psql(
            "SELECT COUNT(*) FROM pg_constraint WHERE contype = 'f' AND NOT convalidated",
            temporary_database,
        ) or "0")
        if unvalidated_fks:
            raise DatabaseOperationError(
                f"Restore test found {unvalidated_fks} unvalidated foreign-key constraints."
            )

        result = {
            "status": "passed",
            "backup_file": str(backup_path),
            "temporary_database": temporary_database,
            "alembic_revisions": restored_revisions,
            "application_table_count": len(restored_counts),
            "restored_row_counts": restored_counts,
            "unvalidated_foreign_keys": unvalidated_fks,
            "live_database_modified": False,
        }
        print(json.dumps(result, indent=2))
        print("Restore verification: PASS")
        if args.keep_test_database:
            print("Temporary database retained for inspection:", temporary_database)
            created = False  # Prevent cleanup below; user explicitly requested retention.
        return 0
    finally:
        if created:
            try:
                db.exec("dropdb", "--if-exists", "--username", db.admin_user, temporary_database)
                print("Temporary restore-test database removed:", temporary_database)
            except Exception as cleanup_error:
                print(
                    "WARNING: could not remove temporary restore-test database "
                    f"{temporary_database}: {cleanup_error}",
                    file=sys.stderr,
                )
        try:
            db.exec("rm", "-f", remote_path)
        except Exception:
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PostgreSQL health, backup and restore verification.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_connection_options(subparser: argparse.ArgumentParser) -> None:
        subparser.add_argument(
            "--compose-file", default=str(PROJECT_ROOT / "docker-compose.db.yml"),
            help="Path to the existing PostgreSQL Docker Compose file.",
        )
        subparser.add_argument("--service", default="db", help="PostgreSQL Compose service name.")
        subparser.add_argument("--database", default="border_surveillance", help="Database name.")
        subparser.add_argument("--admin-user", default="border_admin", help="Migration/admin role.")

    health = subparsers.add_parser("health", help="Check schema, table counts and database health.")
    add_connection_options(health)
    health.set_defaults(func=command_health)

    backup = subparsers.add_parser("backup", help="Create a verified custom-format database backup.")
    add_connection_options(backup)
    backup.add_argument("--backup-dir", default="backups/postgres")
    backup.set_defaults(func=command_backup)

    restore = subparsers.add_parser("restore-test", help="Restore a backup into a temporary database and verify it.")
    add_connection_options(restore)
    restore.add_argument("--backup-file", required=True, help="Path to a .dump file with its .manifest.json.")
    restore.add_argument("--keep-test-database", action="store_true", help="Keep the temporary restored DB for manual inspection.")
    restore.set_defaults(func=command_restore_test)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except DatabaseOperationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Cancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
