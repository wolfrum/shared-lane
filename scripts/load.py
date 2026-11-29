#!/usr/bin/env python3
"""Build data/shared_lane.duckdb from the raw parquet files.

Each source system gets its own schema. Tables are rebuilt from scratch on
every run, one table per parquet file, named after the file.

Run from anywhere:  python scripts/load.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parents[1]
DB_PATH = REPO / "data" / "shared_lane.duckdb"

# schema name -> folder of parquet files
SOURCES = {
    "pos": REPO / "data" / "raw" / "pos",        # the register (committed)
    "books": REPO / "data" / "raw" / "books",    # the ledger, extracted (rebuilt by extract/extract_books.py)
}


def main() -> None:
    missing = [f"{folder.relative_to(REPO)}/" for folder in SOURCES.values() if not any(folder.glob("*.parquet"))]
    if missing:
        sys.exit(f"No parquet files in {', '.join(missing)}. Run the step that writes them first.")

    con = duckdb.connect(str(DB_PATH))
    for schema, folder in SOURCES.items():
        con.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        con.execute(f"CREATE SCHEMA {schema}")
        for path in sorted(folder.glob("*.parquet")):
            table = f"{schema}.{path.stem}"
            con.execute(f"CREATE TABLE {table} AS SELECT * FROM read_parquet('{path.as_posix()}')")
            rows = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            print(f"  {table:<24} {rows:>6} rows")
    con.close()
    print(f"Loaded {DB_PATH.relative_to(REPO)}")


if __name__ == "__main__":
    main()
