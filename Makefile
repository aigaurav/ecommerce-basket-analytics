PY := .venv/bin/python

.PHONY: setup data build report all synthetic test lint dashboard clean

setup:            ## create venv and install everything
	python3 -m venv .venv && $(PY) -m pip install -U pip && $(PY) -m pip install -r requirements-dev.txt

data:             ## download UCI Online Retail II and convert to Parquet (~10 s after download)
	$(PY) main.py download

build:            ## run sql/01..10 into data/warehouse.duckdb, enforce DQ checks, export CSVs
	$(PY) main.py build

report:           ## charts + reports/INSIGHTS.md
	$(PY) main.py report

all: data build report

synthetic:        ## whole pipeline on generated data (no download)
	$(PY) main.py all --synthetic

test:
	$(PY) -m pytest

lint:
	.venv/bin/ruff check .

dashboard:
	.venv/bin/streamlit run dashboard/app.py

clean:
	rm -f data/warehouse.duckdb
