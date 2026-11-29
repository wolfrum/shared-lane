#!/usr/bin/env python3
"""Extract the books (Beancount ledger) into parquet tables for dbt.

Reads books/ledger.beancount with Beancount's Python API and writes three
tables to data/raw/books/ (gitignored; rebuilt by this step):

- gl_accounts:      one row per account (name, type, business, open date, metadata)
- gl_transactions:  one row per transaction (id, date, narration, source, metadata)
- gl_postings:      one row per posting (transaction id, account, amount, currency)

Transaction ids are stable: a hash of the transaction's date, payee,
narration and postings. They don't depend on where the transaction sits in
the file, so they survive reordering and unrelated edits. Identical
transactions on the same day get a numeric suffix in file order.

Run from anywhere:  python extract/extract_books.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path

import duckdb
from beancount import loader
from beancount.core import data

REPO = Path(__file__).resolve().parents[1]
LEDGER_PATH = REPO / "books" / "ledger.beancount"
OUT_DIR = REPO / "data" / "raw" / "books"

# Metadata Beancount adds itself; not part of the books' content.
INTERNAL_META = {"filename", "lineno"}

SCHEMAS = {
    "gl_accounts": {
        "account": "VARCHAR",
        "account_type": "VARCHAR",
        "business": "VARCHAR",
        "open_date": "DATE",
        "close_date": "DATE",
        "currencies": "VARCHAR",
        "metadata": "JSON",
    },
    "gl_transactions": {
        "transaction_id": "VARCHAR",
        "date": "DATE",
        "flag": "VARCHAR",
        "payee": "VARCHAR",
        "narration": "VARCHAR",
        "source": "VARCHAR",
        "metadata": "JSON",
    },
    "gl_postings": {
        "transaction_id": "VARCHAR",
        "posting_index": "INTEGER",
        "account": "VARCHAR",
        "amount": "DECIMAL(18,2)",
        "currency": "VARCHAR",
        "metadata": "JSON",
    },
}


def clean_meta(meta: dict | None, drop: set[str] = frozenset()) -> str | None:
    items = {k: str(v) for k, v in (meta or {}).items() if k not in INTERNAL_META | drop}
    return json.dumps(items, sort_keys=True, ensure_ascii=False) if items else None


def business_of(account: str) -> str | None:
    """Income and expense accounts name the business at the second level."""
    parts = account.split(":")
    if parts[0] in ("Income", "Expenses") and len(parts) > 1:
        return parts[1].lower()
    return None


def transaction_key(txn: data.Transaction) -> str:
    postings = ";".join(f"{p.account} {p.units.number} {p.units.currency}" for p in txn.postings)
    return f"{txn.date}|{txn.payee or ''}|{txn.narration}|{postings}"


def two_places(number: Decimal, where: str) -> Decimal:
    if number != number.quantize(Decimal("0.01")):
        sys.exit(f"Amount {number} in {where} has more than two decimal places")
    return number


def extract(entries: list) -> dict[str, list[dict]]:
    closes = {e.account: e.date for e in entries if isinstance(e, data.Close)}
    accounts = [
        {
            "account": e.account,
            "account_type": e.account.split(":")[0],
            "business": business_of(e.account),
            "open_date": e.date,
            "close_date": closes.get(e.account),
            "currencies": ",".join(e.currencies or []) or None,
            "metadata": clean_meta(e.meta),
        }
        for e in entries if isinstance(e, data.Open)
    ]

    transactions, postings, seen = [], [], {}
    for txn in (e for e in entries if isinstance(e, data.Transaction)):
        digest = hashlib.sha256(transaction_key(txn).encode()).hexdigest()[:16]
        seen[digest] = seen.get(digest, 0) + 1
        txn_id = digest if seen[digest] == 1 else f"{digest}-{seen[digest]}"
        transactions.append({
            "transaction_id": txn_id,
            "date": txn.date,
            "flag": txn.flag,
            "payee": txn.payee,
            "narration": txn.narration,
            "source": txn.meta.get("source"),
            "metadata": clean_meta(txn.meta, drop={"source"}),
        })
        for i, p in enumerate(txn.postings, 1):
            postings.append({
                "transaction_id": txn_id,
                "posting_index": i,
                "account": p.account,
                "amount": two_places(p.units.number, f"{txn.date} {txn.narration}"),
                "currency": p.units.currency,
                "metadata": clean_meta(p.meta),
            })
    return {"gl_accounts": accounts, "gl_transactions": transactions, "gl_postings": postings}


def write_parquet(tables: dict[str, list[dict]]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for old in OUT_DIR.glob("*.parquet"):
        old.unlink()
    con = duckdb.connect()
    con.execute("SET threads = 1")
    for name, rows in tables.items():
        cols = SCHEMAS[name]
        con.execute(f"CREATE TABLE {name} ({', '.join(f'{c} {t}' for c, t in cols.items())})")
        if rows:
            con.executemany(
                f"INSERT INTO {name} VALUES ({', '.join('?' for _ in cols)})",
                [[row[c] for c in cols] for row in rows],
            )
        con.execute(f"COPY {name} TO '{(OUT_DIR / f'{name}.parquet').as_posix()}' (FORMAT parquet)")
        print(f"  {name:<16} {len(rows):>6} rows")
    con.close()


def main() -> None:
    entries, errors, _ = loader.load_file(str(LEDGER_PATH))
    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        sys.exit(f"{LEDGER_PATH.relative_to(REPO)} has {len(errors)} error(s); run bean-check")
    print(f"Writing {OUT_DIR.relative_to(REPO)}/")
    write_parquet(extract(entries))


if __name__ == "__main__":
    main()
