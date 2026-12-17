# OpsBridge — single entry point for local development.
#
#   make up          build and start the whole stack
#   make migrate     apply database migrations
#   make seed        seed users, SLA policies and demo tickets
#   make train       fetch Banking77 and train the intent classifier
#   make test        run backend + ML test suites
#
# Everything runs through Docker Compose so the host machine needs only
# Docker, make and (for `make train`) network access to Hugging Face.

SHELL := /bin/bash
COMPOSE := docker compose -f docker/compose.yaml --env-file .env
API := $(COMPOSE) exec -T api
WEB := $(COMPOSE) exec -T web
WORKER := $(COMPOSE) exec -T worker

.DEFAULT_GOAL := help
.PHONY: help env up down build restart logs ps migrate revision seed fetch-data train evaluate test test-api test-ml lint fmt typecheck e2e clean

help: ## Show this help
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

env: ## Create .env from the template if it does not exist
	@test -f .env || (cp .env.example .env && echo "Created .env from .env.example — review the secrets before deploying.")

up: env ## Build and start the full stack
	$(COMPOSE) up -d --build
	@echo ""
	@echo "  API       http://localhost:8000/docs"
	@echo "  Web       http://localhost:5173"
	@echo "  Mock CRM  http://localhost:3001"
	@echo ""
	@$(MAKE) --no-print-directory ps

down: ## Stop the stack and remove volumes
	$(COMPOSE) down -v

build: ## Rebuild images without starting
	$(COMPOSE) build

restart: ## Restart all services
	$(COMPOSE) restart

logs: ## Tail logs from every service
	$(COMPOSE) logs -f --tail=100

ps: ## Show container health
	$(COMPOSE) ps

migrate: ## Apply Alembic migrations to head
	$(API) alembic upgrade head

revision: ## Autogenerate a migration: make revision m="add table"
	@test -n "$(m)" || (echo 'Usage: make revision m="description"' && exit 1)
	$(API) alembic revision --autogenerate -m "$(m)"

seed: ## Seed users, SLA policies and demo tickets
	$(API) python -m scripts.seed

fetch-data: ## Download Banking77 and build the train/validation/test splits
	$(COMPOSE) --profile tools run --rm --no-deps ml-train python training/fetch_data.py

train: fetch-data ## Fetch Banking77 and train the intent classifier
	$(COMPOSE) --profile tools run --rm --no-deps ml-train

eda: ## Explore the dataset: class balance, lengths, frequent words, confusable intents
	$(COMPOSE) --profile tools run --rm --no-deps ml-train python evaluation/eda.py

evaluate: ## Evaluate the current model artifact on the held-out test split
	$(COMPOSE) --profile tools run --rm --no-deps ml-train python evaluation/evaluate.py

test: test-api test-ml ## Run every backend and ML test suite

test-api: ## Run the FastAPI test suite
	$(API) pytest

test-ml: ## Run the ML pipeline tests
	$(COMPOSE) --profile tools run --rm --no-deps ml-train pytest

lint: ## Lint everything
	$(API) ruff check app scripts tests
	$(API) ruff format --check app scripts tests
	$(COMPOSE) run --rm --no-deps mock-crm npm run lint
	$(WEB) npm run lint

fmt: ## Auto-format everything
	$(API) ruff check --fix app scripts tests
	$(API) ruff format app scripts tests
	@command -v terraform >/dev/null && terraform fmt -recursive infra || echo "terraform not installed — skipped"

typecheck: ## Static type checks
	$(API) mypy app
	$(WEB) npx tsc --noEmit

e2e: ## Run the Playwright suite against the running stack
	cd tests/e2e && npx playwright test

clean: ## Remove containers, volumes and build artefacts
	$(COMPOSE) down -v --remove-orphans
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -rf apps/web/dist services/mock-crm/dist .pytest_cache
