#!/bin/sh
# Runs inside the web container on every start: apply DB changes, then serve.
set -e

python manage.py migrate --noinput

# First start: create the admin account from .env (skipped if it already exists).
if [ -n "$DJANGO_SUPERUSER_USERNAME" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
  python manage.py createsuperuser --noinput --email "${DJANGO_SUPERUSER_EMAIL:-admin@example.com}" 2>/dev/null \
    && echo "Created admin user '$DJANGO_SUPERUSER_USERNAME'" \
    || true
fi

exec gunicorn config.wsgi:application \
  --bind 0.0.0.0:8000 \
  --workers "${GUNICORN_WORKERS:-3}" \
  --timeout 120 \
  --access-logfile -
