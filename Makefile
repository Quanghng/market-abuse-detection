PY ?= python

.PHONY: data detect evaluate recon test all

data:
	$(PY) -m src.fetch_market_data
	$(PY) -m src.generate_desk
	$(PY) -m src.features

detect:
	$(PY) -m src.run_rules

evaluate:
	$(PY) -m src.evaluate
	$(PY) -m src.export_powerbi
	$(PY) -m src.feedback
	$(PY) -m src.train_model

recon:
	$(PY) -m src.make_recon_files
	$(PY) -m src.reconcile

test:
	$(PY) -m pytest -q

all: data detect evaluate recon
