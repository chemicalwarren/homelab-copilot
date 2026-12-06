.PHONY: install test lint typecheck demo

install:
	pip install -e ".[dev]"

test:
	pytest

lint:
	ruff check src tests
	ruff format --check src tests

typecheck:
	mypy src

demo:
	homelab-copilot demo
