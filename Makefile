# YBY SEED — atalhos alinhados ao CI (doctor + ruff + pytest)
# Guia: docs/DEV.md

.PHONY: help setup install-dev doctor lint test test-eval test-rag check clean qdrant-up qdrant-down

PYTHON := python3
VENV := .venv
VENV_BIN := $(VENV)/bin
ifeq ($(wildcard $(VENV_BIN)/python),)
  PY := $(PYTHON)
else
  PY := $(VENV_BIN)/python
endif

help:
	@echo "YBY SEED — comandos"
	@echo ""
	@echo "  make setup        venv + requirements (+ dev)"
	@echo "  make install-dev  só requirements-dev.txt"
	@echo "  make doctor       checagem honesta do ambiente (igual CI)"
	@echo "  make lint         ruff check src tests (igual CI)"
	@echo "  make test         pytest tests -q (igual CI)"
	@echo "  make test-eval    eval da classificação de memória (skipa LLM sem Ollama)"
	@echo "  make test-rag     eval RAG local (testes offline + relatório sobre vault sintético)"
	@echo "  make check        doctor + lint + test"
	@echo "  make qdrant-up    sobe Qdrant opcional (RAG legado)"
	@echo "  make qdrant-down  para Qdrant"
	@echo "  make clean        cache pytest/ruff e __pycache__"
	@echo ""
	@echo "Núcleo: ollama pull qwen2.5-coder:3b && python yby.py ask \"...\""

setup: $(VENV_BIN)/pip
	$(VENV_BIN)/pip install --upgrade pip
	$(VENV_BIN)/pip install --require-hashes -r requirements-hashed.txt -r requirements-dev-hashed.txt
	@echo ""
	@echo "Setup OK. Próximo: ollama pull qwen2.5-coder:3b"
	@echo "Leia: docs/DEV.md"

$(VENV_BIN)/pip:
	$(PYTHON) -m venv $(VENV)

install-dev: $(VENV_BIN)/pip
	$(VENV_BIN)/pip install --require-hashes -r requirements-hashed.txt -r requirements-dev-hashed.txt

doctor:
	PYTHONPATH=. $(PY) scripts/doctor.py

lint:
	PYTHONPATH=. $(PY) -m ruff check src tests

test:
	PYTHONPATH=. $(PY) -m pytest tests -q

test-eval:
	PYTHONPATH=. $(PY) -m pytest tests/test_memory_eval.py -v -s

test-rag:
	PYTHONPATH=. $(PY) -m pytest tests/test_eval_rag.py -v
	PYTHONPATH=. $(PY) scripts/eval_rag.py --mode compare --format text

check: doctor lint test

qdrant-up:
	docker compose up -d qdrant

qdrant-down:
	docker compose stop qdrant

clean:
	rm -rf .pytest_cache .ruff_cache
	find . -type d -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
