SHELL := /bin/bash
.PHONY: dev live api web demo build serve extension extension-connect

dev:
	./scripts/dev.sh

# For everyday use: a separate copy of main that does not restart on edits.
live:
	./scripts/live.sh

api:
	. scripts/data_root.sh && cd backend && uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

web:
	cd frontend && VITE_API_BASE=http://127.0.0.1:8000 npm run dev -- --host 127.0.0.1 --port 5173

# The site as plain files that call the API at /api on their own address.
build:
	cd frontend && VITE_API_BASE=/api npm run build

# The built site and the API together on one port, as on a server.
serve: build
	. scripts/data_root.sh && cd backend && uvicorn --factory app.server:create_server --host 127.0.0.1 --port $${PORT:-8020}

# The app with an invented person and job, in its own folder.
demo: export JOBAPPLY_DATA_ROOT := $(CURDIR)/demo-data
demo: export JOBAPPLY_FRESH_DATA := 1
demo:
	. scripts/data_root.sh && python scripts/seed_demo_data.py
	./scripts/dev.sh

# The browser extension, in extension/dist/. extension-connect first asks for
# the address and key of an app that runs on another computer.
extension:
	cd extension && npm run build

extension-connect:
	./extension/scripts/connect.sh
