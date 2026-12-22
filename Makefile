SHELL := /bin/bash
.PHONY: dev api web demo

dev:
	./scripts/dev.sh

api:
	. scripts/data_root.sh && cd backend && uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

web:
	cd frontend && VITE_API_BASE=http://127.0.0.1:8000 npm run dev -- --host 127.0.0.1 --port 5173

# The app with an invented person and job, in its own folder.
demo: export JOBAPPLY_DATA_ROOT := $(CURDIR)/demo-data
demo: export JOBAPPLY_FRESH_DATA := 1
demo:
	. scripts/data_root.sh && python scripts/seed_demo_data.py
	./scripts/dev.sh
