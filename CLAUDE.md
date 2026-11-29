# CLAUDE.md

Guidance for Claude Code (and anyone else) working in this repository.

## The project

Shared Lane is a fictional bike shop and café that share one space and one register. This repo is its full analytics stack for season one of False Flat: synthetic source data, generated accounting books, a dbt warehouse with a semantic layer, and a folder per case with its exhibits.

| Path | What it holds |
|---|---|
| `generator/` | Writes the register data and the books from `config/`. See [generator/README.md](generator/README.md). |
| `config/generator.yaml` | Public generator parameters. |
| `config/truth.example.yaml` | A neutral stand-in for the season's hidden parameters. |
| `data/raw/pos/` | The register's tables as parquet (generated, committed). |
| `books/ledger.beancount` | The books: a Beancount ledger (generated, committed). See [books/README.md](books/README.md). |
| `extract/extract_books.py` | Turns the ledger into parquet in `data/raw/books/` (not committed). |
| `scripts/load.py` | Loads both sources' parquet into `data/shared_lane.duckdb`. |
| `dbt_project/` | Staging and mart models, tests, and the semantic layer (metrics). |
| `cases/<case>/` | One folder per case: `case.md`, `resolution.md`, `exhibits/`, `analysis/`. Start from `cases/_template/`. |
| `scripts/run_exhibits.py` | Produces a case's exhibit CSVs and charts from its `exhibits.yml`. |
| `scripts/check_metrics.py` | Fails if any exhibit uses a metric the semantic layer doesn't define. |
| `styles/series.mplstyle` | The house chart style. |
| `private/` | Local-only and git-ignored. Never copy anything from it into a committed file or a commit message. |

## Commands

Use the project's virtual environment (`.venv`). Run dbt and MetricFlow from `dbt_project/` with `DBT_PROFILES_DIR=.`.

```
python generator/generate.py                       # regenerate register data and the books
bean-check books/ledger.beancount                  # validate the books
python extract/extract_books.py                    # ledger -> data/raw/books/*.parquet
python scripts/load.py                             # parquet -> data/shared_lane.duckdb
(cd dbt_project && DBT_PROFILES_DIR=. dbt build)   # models and tests
(cd dbt_project && DBT_PROFILES_DIR=. mf validate-configs)
python scripts/run_exhibits.py cases/<case>        # a case's exhibits
python scripts/check_metrics.py                    # every exhibit's metrics exist
fava books/ledger.beancount                        # browse the books
```

CI runs `bean-check`, the extract, the load, `dbt build`, `mf validate-configs` and `check_metrics.py`. It never runs the generator.

MetricFlow notes:

- `mf query` reads `dbt_project/target/semantic_manifest.json` and doesn't re-parse the project. Run `dbt parse` (or `dbt build`) after editing metrics. `run_exhibits.py` and `check_metrics.py` do this for you.
- Sort with `--order` (there is no `--order-by`); prefix a field with `-` for descending. Always pass an explicit `--limit`.

## Rules

### Metrics

- Metrics are defined only in the dbt semantic layer.
- Before using a metric, list the existing ones (`mf list metrics`) and reuse a match.
- If a needed metric doesn't exist, stop and propose a definition for review: its logic, grain, filters and assumptions. Never compute it somewhere else (not in SQL scratch work, a notebook, an exhibit query or a chart script).
- Business rules live in tested model columns, not in exhibit queries, chart scripts or filters. Filters only scope an exhibit (a date range, one business); they never define what a metric means.

### Exhibits and charts

- Exhibits are defined in a case's `exhibits/exhibits.yml` and produced by `scripts/run_exhibits.py`. Every exhibit sets `order` and `limit`.
- Chart scripts only read their CSV and draw. They never calculate metrics.
- All charts use `styles/series.mplstyle`. The shop is always the first color in the cycle and the café the second; never give either color to anything else.
- Charts must be readable on a phone: few series, large text, direct labels, a y-axis that starts at zero for amounts.

### Cases

- Every case file starts with the fictional disclaimer (copy it from `cases/_template/case.md`).
- Never reference real companies, real people, or the author's employer.
- Commit analysis notebooks with their outputs.

### The books and accounting

- `books/ledger.beancount` is generated. Never edit it by hand; change the generator or its config instead. The ledger must always pass `bean-check`.
- Accounting logic (deferrals, allocations, the register-to-books mapping) is modeled explicitly and documented. Never hide it inside a metric filter.

### Data

- The generator is deterministic: the same config gives byte-identical output. Keep it that way (named random streams, single-threaded parquet writes).
- When you change the generator or its config, regenerate and commit the parquet and the ledger together.
