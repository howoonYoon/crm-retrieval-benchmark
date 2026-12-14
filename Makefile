PYTHON ?= python

.PHONY: install run eval build-corpus build-html fetch-html inspect plot clean-results

install:
	$(PYTHON) -m pip install -r requirements.txt

run: eval

eval:
	$(PYTHON) run_eval.py

build-corpus: build-html
	$(PYTHON) -m src.corpus.build_corpus

build-html:
	$(PYTHON) -m src.corpus.build_html_corpus --offline

fetch-html:
	$(PYTHON) -m src.corpus.build_html_corpus --render

inspect:
	$(PYTHON) -m src.corpus.inspect_corpus

plot:
	$(PYTHON) -m evaluation.retrieval.plot_results

clean-results:
	$(PYTHON) -c "from pathlib import Path; root = Path('evaluation/retrieval/results'); [(root / name).unlink(missing_ok=True) for name in ('metrics.csv', 'per_query_results.csv', 'metrics_plot.png')]"
