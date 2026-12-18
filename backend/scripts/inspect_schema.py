from __future__ import annotations

from sqlalchemy import inspect

from app.db.session import engine

inspector = inspect(engine)
for table_name in sorted(inspector.get_table_names()):
    print(f"\n{table_name}")
    for column in inspector.get_columns(table_name):
        nullable = "NULL" if column["nullable"] else "NOT NULL"
        print(f"  - {column['name']}: {column['type']} {nullable}")
