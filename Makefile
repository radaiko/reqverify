PYTHON ?= python3
PYTHONPATH := src

.PHONY: check test lint

check: lint test

test:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m unittest discover -s tests -t . -v

lint:
	@if command -v ruff >/dev/null 2>&1; then \
		ruff check src tests && ruff format --check src tests; \
	else \
		echo "ruff not installed, running compileall only"; \
		$(PYTHON) -m compileall -q src tests; \
	fi
