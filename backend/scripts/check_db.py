from __future__ import annotations

from sqlalchemy import text

from app.db.session import engine


with engine.connect() as connection:
    result = connection.execute(
        text("SELECT current_database(), current_user, version(), now() AT TIME ZONE 'UTC'")
    ).one()
    print("Database connection: OK")
    print("Database:", result[0])
    print("Connected as:", result[1])
    print("PostgreSQL:", result[2].splitlines()[0])
    print("Database server time (UTC):", result[3])
