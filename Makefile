.PHONY: setup lint test seed run evaluate docker-build docker-dev

setup:
	./scripts/setup.sh

lint:
	./scripts/lint.sh

test:
	./scripts/test.sh

seed:
	./scripts/seed.sh

run:
	./scripts/run.sh

evaluate:
	python3 scripts/evaluate_retrieval.py --mock-only

docker-build:
	docker compose build

docker-dev:
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build

install-backend:
	cd backend && pip install -e ".[dev]"

install-frontend:
	cd frontend && npm install

eval-retrieval:
	cd backend && python scripts/eval_retrieval.py --project-id "$(PID)" $(Q)
