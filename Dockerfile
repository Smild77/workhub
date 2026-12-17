FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Bangkok

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Safety net if the repo was checked out on Windows with CRLF line endings.
RUN sed -i 's/\r$//' scripts/*.sh

# Static files are collected at build time (no secrets needed for this step).
RUN DJANGO_SECRET_KEY=build-only python manage.py collectstatic --noinput -v0

RUN useradd --create-home --uid 1000 app \
    && mkdir -p /app/media \
    && chown -R app:app /app/media
USER app

EXPOSE 8000
ENTRYPOINT ["sh", "/app/scripts/entrypoint.sh"]
