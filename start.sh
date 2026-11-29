#!/bin/bash
cd /workspaces/DairyVoice/backend
export DAIRYVOICE_DB=demo.db
export DAIRYVOICE_OWNER_PASSWORD="mypass123"
uvicorn main:app --host 0.0.0.0 --port 8000
