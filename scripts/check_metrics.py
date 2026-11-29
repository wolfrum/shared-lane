#!/usr/bin/env python3
"""Fail if any exhibit references a metric the semantic layer doesn't define.

    python scripts/check_metrics.py

Reads every exhibits.yml under cases/ and checks each exhibit's `metrics`
(and any Metric('...') used in a `where` filter) against the metrics in
dbt_project/target/semantic_manifest.json. Parses the dbt project first so
the manifest matches the current YAML. Doesn't query the warehouse.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

from run_exhibits import DBT_DIR, REPO, refresh_semantic_manifest

CASES_DIR = REPO / "cases"
MANIFEST = DBT_DIR / "target" / "semantic_manifest.json"
METRIC_IN_FILTER = re.compile(r"""Metric\(\s*['"]([^'"]+)['"]""")


def defined_metrics() -> set[str]:
    refresh_semantic_manifest()
    manifest = json.loads(MANIFEST.read_text())
    return {metric["name"] for metric in manifest.get("metrics", [])}


def referenced_metrics(spec_path: Path) -> list[tuple[str, str]]:
    """(exhibit name, metric name) for every metric an exhibits.yml uses."""
    exhibits = (yaml.safe_load(spec_path.read_text()) or {}).get("exhibits") or []
    refs = []
    for i, ex in enumerate(exhibits, 1):
        name = ex.get("name", f"exhibit #{i}")
        for metric in ex.get("metrics") or []:
            refs.append((name, metric))
        for condition in ex.get("where") or []:
            refs.extend((name, metric) for metric in METRIC_IN_FILTER.findall(condition))
    return refs


def main() -> None:
    spec_paths = sorted(CASES_DIR.rglob("exhibits.yml"))
    if not spec_paths:
        sys.exit("check_metrics: no exhibits.yml found under cases/")

    defined = defined_metrics()
    problems, checked = [], 0
    for spec_path in spec_paths:
        for exhibit, metric in referenced_metrics(spec_path):
            checked += 1
            if metric not in defined:
                problems.append(f"  {spec_path.relative_to(REPO)}: {exhibit} uses undefined metric '{metric}'")

    if problems:
        print("Metrics not defined in the semantic layer:", *problems, sep="\n", file=sys.stderr)
        print(f"Defined metrics: {', '.join(sorted(defined)) or '(none)'}", file=sys.stderr)
        print("Reuse a defined metric, or propose a new one in the dbt semantic layer for review.", file=sys.stderr)
        sys.exit(1)
    print(f"check_metrics: {checked} metric reference(s) in {len(spec_paths)} exhibits.yml file(s), all defined")


if __name__ == "__main__":
    main()
