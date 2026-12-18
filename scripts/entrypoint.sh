#!/bin/sh
# Runs inside the container on every start.
#
#   no arguments  -> web server: migrate, create the admin once, run gunicorn
#   arguments     -> run that command (e.g. the scheduler: `python manage.py run_jobs --loop`)
#
# Only the container with WORKHUB_ROLE=web changes the database structure, so the
# scheduler never races it; the scheduler just waits until the tables are ready.
set -e

if [ "${WORKHUB_ROLE:-web}" = "web" ]; then
  python manage.py migrate --noinput

  # First start: create the admin account from .env (skipped if it already exists).
  if [ -n "$DJANGO_SUPERUSER_USERNAME" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
    python manage.py createsuperuser --noinput --email "${DJANGO_SUPERUSER_EMAIL:-admin@example.com}" 2>/dev/null \
      && echo "Created admin user '$DJANGO_SUPERUSER_USERNAME'" \
      || true
  fi
fi

if [ "$#" -gt 0 ]; then
  exec "$@"
fi

exec gunicorn config.wsgi:application \
  --bind 0.0.0.0:8000 \
  --workers "${GUNICORN_WORKERS:-3}" \
  --timeout 120 \
  --access-logfile -
