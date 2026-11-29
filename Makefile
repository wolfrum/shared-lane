# Shared Lane: common tasks. Run `make help` for the list.
# Every target uses the project's virtual environment in .venv.

VENV   := .venv
BIN    := $(VENV)/bin
PYTHON := $(BIN)/python
DBT    := cd dbt_project && DBT_PROFILES_DIR=. ../$(BIN)/dbt
MF     := cd dbt_project && DBT_PROFILES_DIR=. ../$(BIN)/mf

.PHONY: help setup generate check-books extract-books load build test exhibits check books-ui

help:
	@echo "make setup           create .venv and install pinned requirements"
	@echo "make generate        regenerate the register data and the books"
	@echo "make check-books     run bean-check on the books"
	@echo "make extract-books   extract the books to data/raw/books/"
	@echo "make load            load all parquet into data/shared_lane.duckdb"
	@echo "make build           dbt build (models and tests)"
	@echo "make test            dbt test, validate the semantic layer, check exhibit metrics"
	@echo "make exhibits CASE=cases/<folder>   produce a case's exhibits"
	@echo "make check           everything CI runs, in order"
	@echo "make books-ui        browse the books in Fava at http://127.0.0.1:5050"

setup:
	python3 -m venv $(VENV)
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -r requirements.txt

generate:
	$(PYTHON) generator/generate.py

check-books:
	$(BIN)/bean-check books/ledger.beancount

extract-books: check-books
	$(PYTHON) extract/extract_books.py

load: extract-books
	$(PYTHON) scripts/load.py

build:
	$(DBT) build

test:
	$(DBT) test
	$(MF) validate-configs
	$(PYTHON) scripts/check_metrics.py

exhibits:
ifndef CASE
	$(error Set CASE, e.g. make exhibits CASE=cases/_template)
endif
	$(PYTHON) scripts/run_exhibits.py $(CASE)

# Same steps as .github/workflows/ci.yml. Never regenerates data.
check: load build
	$(MF) validate-configs
	$(PYTHON) scripts/check_metrics.py

# Port 5050: macOS AirPlay Receiver already uses Fava's default, 5000.
books-ui:
	$(BIN)/fava --port 5050 books/ledger.beancount
