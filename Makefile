PY ?= python

.PHONY: data detect link evaluate test all

data:
	$(PY) -m src.fetch_market_data
	$(PY) -m src.generate_desk
	$(PY) -m src.generate_messages

detect:
	$(PY) -m src.run_rules
	$(PY) -m src.classify_messages

link:
	$(PY) -m src.link_cases

evaluate:
	$(PY) -m src.evaluate
	$(PY) -m src.export_powerbi

test:
	$(PY) -m pytest -q

all: data detect link evaluate
