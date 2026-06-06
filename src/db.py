"""Generic CSV -> SQLite loader (domain-agnostic).

A domain declares its csv path, table name, and columns; this builds a fresh SQLite db once and
hands back a row-factory connection. Each Pipeline loads its working set once via the domain's
load_records(); SQLite keeps the "real database" flavor without coupling this file to any domain.
"""
from __future__ import annotations
import os
import sqlite3
import csv


def build(csv_path: str, db_path: str, table: str, columns: list, coerce: dict | None = None,
          force: bool = False) -> str:
    """Build `db_path` (table `table`) from `csv_path` once. Returns db_path.

    columns : list of (name, sqltype) e.g. [("yield", "REAL"), ("wafer_id", "INTEGER")]
    coerce  : optional {column_name: fn} to cast a CSV string before insert (e.g. {"yield": float})
    """
    if os.path.exists(db_path) and not force:
        return db_path
    if os.path.exists(db_path):
        os.remove(db_path)
    coerce = coerce or {}
    names = [c for c, _ in columns]
    conn = sqlite3.connect(db_path)
    conn.execute(f"CREATE TABLE {table} (" + ", ".join(f'"{c}" {t}' for c, t in columns) + ")")
    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    conn.executemany(
        f"INSERT INTO {table} VALUES (" + ",".join("?" for _ in names) + ")",
        [tuple((coerce[c](r[c]) if c in coerce else r[c]) for c in names) for r in rows],
    )
    conn.commit()
    conn.close()
    return db_path


def connect(db_path: str) -> sqlite3.Connection:
    """Open a fresh row-factory connection to an already-built db."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn