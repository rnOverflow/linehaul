.PHONY: install test train dev api web build serve

install:            ## create the venv and install everything
	python3 -m venv .venv
	.venv/bin/pip install -r backend/requirements-dev.txt
	cd web && npm ci

test:               ## backend tests (unit, property-based, API) and web type-check
	cd backend && ../.venv/bin/python -m pytest
	cd web && npm run typecheck

train:              ## train the delay-risk model on simulated history (about a minute)
	cd backend && ../.venv/bin/python -m linehaul.predict --seeds 16

api:                ## API on :8000
	cd backend && ../.venv/bin/uvicorn linehaul.api:app --reload --port 8000

web:                ## web app on :5173, proxied to the API
	cd web && npm run dev

build:              ## production web bundle (served by the API when present)
	cd web && npm run build

serve: build        ## everything on http://localhost:8000
	cd backend && ../.venv/bin/uvicorn linehaul.api:app --port 8000
