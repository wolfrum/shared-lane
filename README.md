# Shared Lane

Season one of **False Flat**: a fictional bike shop and café, with its full analytics stack.

*Shared Lane is a fictional company used to illustrate problems common across small businesses and data teams. Any resemblance to a real business is coincidental.*

Shared Lane is a bike shop and a café that share one space and one register. Each False Flat case is a business decision that seems simple until the data says otherwise. The case is published on Substack, and this repo holds everything behind it: the synthetic data, the books, the dbt models and metrics, and the analysis.

Read the cases on Substack: **[False Flat](https://example.com/false-flat)** *(link coming soon)*.

## Quickstart

You need Python 3.11 or newer and `make`.

```
make setup                              # create .venv and install pinned requirements
make load                               # check and extract the books, load everything into DuckDB
make build                              # build the dbt models and run their tests
make exhibits CASE=cases/_template      # produce the example exhibit (CSV and chart)
```

Other useful targets:

```
make check       # everything CI runs
make books-ui    # browse the books (income statement, balance sheet) in Fava
make generate    # regenerate the data (not needed: it's committed)
make help        # the full list
```

## How it fits together

```
config/ ──> generator/ ──> data/raw/pos/*.parquet   (the register)
                      └──> books/ledger.beancount   (the books)
                                    │
                         extract/extract_books.py
                                    │
                           data/raw/books/*.parquet
                                    │
          scripts/load.py ──> data/shared_lane.duckdb
                                    │
           dbt_project/ (models, tests, semantic layer metrics)
                                    │
         scripts/run_exhibits.py ──> cases/<case>/exhibits/
```

| Path | What it holds |
|---|---|
| `config/` | The generator's public parameters, and a neutral stand-in for its hidden ones |
| `generator/` | Writes the register data and the books ([README](generator/README.md)) |
| `data/raw/pos/` | The register's tables, as parquet |
| `books/` | The books: a double-entry Beancount ledger ([README](books/README.md)) |
| `extract/` | Turns the ledger into tables |
| `dbt_project/` | Staging and mart models, tests, and the metrics |
| `cases/` | One folder per case: the case, its resolution, exhibits and analysis notebooks. `_template/` is the starting point. |
| `styles/` | The house chart style |
| `scripts/` | Loading, exhibit production and checks |

The data is synthetic and deterministic: the same config always produces the same files. Some of the generator's parameters are hidden during the season so the cases can't be solved by reading the config. They're published at the end of each season.

## License

[MIT](LICENSE), for everything in this repository, including the case writing.
