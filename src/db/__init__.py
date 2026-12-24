"""Database package for DuckDB schema initialization and connections."""

from typing import Any

__all__ = [
    "PUBLIC_VIEW_NAMES",
    "TABLE_NAMES",
    "get_connection",
    "initialize_database",
    "sync_duckdb_to_postgres",
]


def __getattr__(name: str) -> Any:
    if name == "sync_duckdb_to_postgres":
        from src.db import sync_to_postgres

        return sync_to_postgres.sync_duckdb_to_postgres
    if name in __all__:
        from src.db import schema

        return getattr(schema, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
