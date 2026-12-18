from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env")


def get_database_url(purpose: str = "runtime") -> str:
    """Select host- or Docker-network connection URL from the root .env.

    Set DB_TARGET=host when running Python directly on Windows.
    Set DB_TARGET=docker inside a container attached to border-surveillance-db-net.
    """
    if purpose not in {"runtime", "migration"}:
        raise ValueError("purpose must be 'runtime' or 'migration'")

    base_name = "DATABASE_URL" if purpose == "runtime" else "DATABASE_MIGRATION_URL"
    target = os.getenv("DB_TARGET", "host").strip().lower()
    if target not in {"host", "docker"}:
        raise ValueError("DB_TARGET must be either 'host' or 'docker'")

    selected_name = base_name if target == "host" else f"{base_name}_DOCKER"
    url = os.getenv(selected_name)
    if not url:
        raise RuntimeError(
            f"{selected_name} is not configured in the project-root .env file."
        )
    return url
