.PHONY: test infra-up infra-down api worker

test:
	sh scripts/test.sh

infra-up:
	sh scripts/infra.sh up

infra-down:
	sh scripts/infra.sh down

api: infra-up
	set -a; . ./.env; set +a; cd py-backend && uv run --locked uvicorn app.main:app --host 0.0.0.0 --port 8000

worker: infra-up
	set -a; . ./.env; set +a; cd py-backend && uv run --locked celery -A app.celery_app:celery_app worker --loglevel=INFO
