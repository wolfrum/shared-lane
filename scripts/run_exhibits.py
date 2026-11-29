#!/usr/bin/env python3
"""Produce a case's exhibits from its exhibits.yml.

For each exhibit: run `mf query` against the dbt semantic layer to write its
CSV into the case's exhibits folder, then run its chart script (if any) to
draw a PNG next to the CSV.

    python scripts/run_exhibits.py cases/<case-folder>

Every query passes --order and --limit explicitly. A result that reaches the
limit fails the run, so exhibits are never silently cut off.

Parses the dbt project first so queries use the current metric definitions.
The warehouse must already be built (make load build), because queries read
the dbt models' tables.
"""

from __future__ import annotations

import csv
import os
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
DBT_DIR = REPO / "dbt_project"

REQUIRED = {"name", "metrics", "group_by", "order", "limit", "csv"}
OPTIONAL = {"description", "where", "start_time", "end_time", "chart"}


def fail(message: str) -> None:
    sys.exit(f"run_exhibits: {message}")


def load_exhibits(exhibits_dir: Path) -> list[dict]:
    spec_path = exhibits_dir / "exhibits.yml"
    if not spec_path.exists():
        fail(f"{spec_path.relative_to(REPO)} not found")
    exhibits = (yaml.safe_load(spec_path.read_text()) or {}).get("exhibits") or []

    names, outputs = set(), set()
    for i, ex in enumerate(exhibits, 1):
        label = ex.get("name", f"exhibit #{i}")
        missing = REQUIRED - ex.keys()
        unknown = ex.keys() - REQUIRED - OPTIONAL
        if missing:
            fail(f"{label}: missing required field(s): {', '.join(sorted(missing))}")
        if unknown:
            fail(f"{label}: unknown field(s): {', '.join(sorted(unknown))}")
        if not ex["metrics"]:
            fail(f"{label}: list at least one metric")
        if not ex["order"]:
            fail(f"{label}: order must list at least one field so results come out in a stable order")
        if not isinstance(ex["limit"], int) or ex["limit"] < 1:
            fail(f"{label}: limit must be a positive integer")
        if ex["name"] in names:
            fail(f"duplicate exhibit name: {ex['name']}")
        if ex["csv"] in outputs:
            fail(f"two exhibits write {ex['csv']}")
        if ex.get("chart") and not (exhibits_dir / ex["chart"]).exists():
            fail(f"{label}: chart script {ex['chart']} not found in {exhibits_dir.relative_to(REPO)}")
        names.add(ex["name"])
        outputs.add(ex["csv"])
    return exhibits


def executable(name: str) -> str:
    found = shutil.which(name) or shutil.which(name, path=str(Path(sys.executable).parent))
    if not found:
        fail(f"{name} is not installed; run make setup")
    return found


def dbt_env() -> dict:
    return {**os.environ, "DBT_PROFILES_DIR": str(DBT_DIR)}


def refresh_semantic_manifest() -> None:
    """mf query reads target/semantic_manifest.json and never re-parses the
    project, so parse first: exhibits always use the current metric definitions."""
    result = subprocess.run(
        [executable("dbt"), "parse", "--quiet"], cwd=DBT_DIR, env=dbt_env(), capture_output=True, text=True
    )
    if result.returncode != 0:
        print(result.stdout, result.stderr, sep="\n", file=sys.stderr)
        fail("dbt parse failed")


def run_query(ex: dict, csv_path: Path) -> int:
    cmd = [
        executable("mf"), "query",
        "--metrics", ",".join(ex["metrics"]),
        "--order", ",".join(ex["order"]),
        "--limit", str(ex["limit"]),
        "--csv", str(csv_path),
        "--quiet",
    ]
    if ex["group_by"]:
        cmd += ["--group-by", ",".join(ex["group_by"])]
    for condition in ex.get("where") or []:
        cmd += ["--where", condition]
    if ex.get("start_time"):
        cmd += ["--start-time", str(ex["start_time"])]
    if ex.get("end_time"):
        cmd += ["--end-time", str(ex["end_time"])]

    result = subprocess.run(cmd, cwd=DBT_DIR, env=dbt_env(), capture_output=True, text=True)
    if result.returncode != 0 or not csv_path.exists():
        print(result.stdout, result.stderr, sep="\n", file=sys.stderr)
        fail(f"{ex['name']}: mf query failed")

    with csv_path.open(newline="") as f:
        rows = sum(1 for _ in csv.reader(f)) - 1
    if rows == 0:
        fail(f"{ex['name']}: query returned no rows")
    if rows >= ex["limit"]:
        fail(f"{ex['name']}: query returned {rows} rows, reaching its limit of {ex['limit']}; "
             "results may be cut off. Raise the limit.")
    return rows


def run_chart(ex: dict, exhibits_dir: Path, csv_path: Path) -> Path:
    png_path = csv_path.with_suffix(".png")
    png_path.unlink(missing_ok=True)
    script = exhibits_dir / ex["chart"]
    # Run from the repo root so scripts can use plt.style.use("styles/series.mplstyle").
    result = subprocess.run([sys.executable, str(script), str(csv_path), str(png_path)], cwd=REPO)
    if result.returncode != 0 or not png_path.exists():
        fail(f"{ex['name']}: chart script {ex['chart']} did not produce {png_path.name}")
    return png_path


def main() -> None:
    if len(sys.argv) != 2:
        fail("usage: python scripts/run_exhibits.py cases/<case-folder>")
    case_dir = Path(sys.argv[1]).resolve()
    exhibits_dir = case_dir / "exhibits"
    exhibits = load_exhibits(exhibits_dir)
    if not exhibits:
        print(f"No exhibits defined in {exhibits_dir.relative_to(REPO)}/exhibits.yml")
        return

    refresh_semantic_manifest()
    for ex in exhibits:
        csv_path = exhibits_dir / ex["csv"]
        rows = run_query(ex, csv_path)
        line = f"  {ex['name']}: {csv_path.relative_to(REPO)} ({rows} rows)"
        if ex.get("chart"):
            line += f", {run_chart(ex, exhibits_dir, csv_path).relative_to(REPO)}"
        print(line)


if __name__ == "__main__":
    main()
