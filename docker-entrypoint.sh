#!/bin/sh
set -e

echo "Applying Alembic database migrations..."
uv run --no-sync alembic upgrade head

echo "Starting CSI Cross-Cultural Annotation API..."
exec uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
