"""
WorkHub settings.

Everything that differs between a developer laptop and the real server comes
from environment variables (see .env.example). Nothing secret lives in git.
"""

import os
import re
import sys
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent

# Release number lives in the VERSION file (bump it with each release, see CHANGELOG.md).
# WORKHUB_BUILD is the git commit, passed in by start.sh / update.sh; both show on the health page.
WORKHUB_VERSION = (BASE_DIR / "VERSION").read_text(encoding="utf-8").strip()
WORKHUB_BUILD = os.environ.get("WORKHUB_BUILD", "")


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


DEBUG = env_bool("DJANGO_DEBUG", False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-only-insecure-key-do-not-use-in-production"
    else:
        raise RuntimeError("Set DJANGO_SECRET_KEY (see .env.example)")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "ninja",
    "core",
    "maintenance",
    "reviews",
    "documents",
    "demo",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.FrameAncestorsMiddleware",
    "core.view_as.ViewAsMiddleware",
]

# Our own pages may frame each other (settings/multiview.html); other sites never.
X_FRAME_OPTIONS = "SAMEORIGIN"

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Postgres in Docker / production, SQLite when nothing is set (tests, quick local runs).
DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=60,
    )
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "th"
TIME_ZONE = os.environ.get("TZ", "Asia/Bangkok")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

# Uploaded files are NOT served as public static files. They are only reachable
# through GET /api/files/<id>, which checks module permissions first.
MEDIA_ROOT = Path(os.environ.get("WORKHUB_MEDIA_ROOT", BASE_DIR / "media"))

# Explicit so nginx (another user in another container) can always read uploaded
# files from the shared media volume.
FILE_UPLOAD_PERMISSIONS = 0o644
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o755

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# The login page is part of the frontend (frontend/login.html).
LOGIN_URL = "/login.html"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login.html"

# Shared cache (login attempt counters, dashboard numbers). A file cache works
# across gunicorn workers in one container without extra services.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": os.environ.get("WORKHUB_CACHE_DIR", str(BASE_DIR / ".cache")),
    }
}
if "test" in sys.argv:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # fast tests

# --- WorkHub specific --------------------------------------------------------

# Max size of one uploaded file, in MB.
WORKHUB_MAX_UPLOAD_MB = int(os.environ.get("WORKHUB_MAX_UPLOAD_MB", "20"))
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = (WORKHUB_MAX_UPLOAD_MB + 5) * 1024 * 1024

# Files are shown inline from our own domain, so NEVER allow types a browser can
# execute (html, htm, svg, xml, js, xhtml...). core/tests checks this.
WORKHUB_ALLOWED_UPLOAD_EXTENSIONS = [
    "jpg", "jpeg", "png", "gif", "webp",  # no heic: nothing here can read or convert it
    "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "csv", "txt",
    "zip", "mp4", "mov",
]

# Members of this group are treated as technicians in the maintenance module
# (they see unassigned jobs and can accept them).
WORKHUB_TECHNICIAN_GROUP = os.environ.get("WORKHUB_TECHNICIAN_GROUP", "ช่างซ่อมบำรุง")

# Year in document numbers: "be" = พ.ศ. (MR-6912-0001), "ce" = ค.ศ. (MR-2612-0001).
WORKHUB_DOC_YEAR = os.environ.get("WORKHUB_DOC_YEAR", "be").strip().lower()

# Login rate limit: this many failures per username+IP within the window -> 429.
# How many reverse proxies sit in front of Django and append to X-Forwarded-For.
# 0 = ignore the header, use REMOTE_ADDR. 1 = docker-compose nginx.
WORKHUB_TRUSTED_PROXIES = int(os.environ.get("WORKHUB_TRUSTED_PROXIES", "0"))
WORKHUB_LOGIN_MAX_FAILURES = int(os.environ.get("WORKHUB_LOGIN_MAX_FAILURES", "5"))
WORKHUB_LOGIN_LOCK_SECONDS = int(os.environ.get("WORKHUB_LOGIN_LOCK_SECONDS", "900"))

# Behind nginx: file downloads are handed to nginx (X-Accel-Redirect) after the
# permission check, so Django doesn't stream big files. Off in local mode.
WORKHUB_X_ACCEL = env_bool("WORKHUB_X_ACCEL", False)
WORKHUB_X_ACCEL_PREFIX = "/protected/"

# Local mode (no nginx): Django serves frontend/ itself, including the
# <!--# include virtual="..." --> partials. Off when nginx does it.
WORKHUB_SERVE_FRONTEND = env_bool("WORKHUB_SERVE_FRONTEND", True)
FRONTEND_DIR = BASE_DIR / "frontend"

# Scheduled jobs (core/jobs.py): read notifications older than this are deleted.
WORKHUB_NOTIFICATION_RETENTION_DAYS = int(os.environ.get("WORKHUB_NOTIFICATION_RETENTION_DAYS", "180"))

# Review module: remind reviewers who have held a request for this many days
# (and then again every 24 hours).
WORKHUB_REVIEW_REMIND_DAYS = int(os.environ.get("WORKHUB_REVIEW_REMIND_DAYS", "2"))

# Where backup.sh puts db-*.sql.gz; the health page checks the newest file's age.
WORKHUB_BACKUP_DIR = Path(os.environ.get("WORKHUB_BACKUP_DIR", BASE_DIR / "backups"))

# Name shown in the header, e.g. the friend's company name.
WORKHUB_SITE_NAME = os.environ.get("WORKHUB_SITE_NAME", "WorkHub")

# Accent colour of the UI (hex, #rgb or #rrggbb), e.g. the friend's company colour. Everything else
# (hover, soft tints, dark-mode variant) is derived from it in CSS. It must keep 5.5:1 contrast with white
# text (buttons; 5.5 so the tinted badges stay AA too). Anything invalid or too light falls back to the default.
DEFAULT_ACCENT = "#1d7349"


def _accent(raw: str) -> str:
    raw = (raw or "").strip().lower()
    if not re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", raw):
        return DEFAULT_ACCENT
    if len(raw) == 4:
        raw = "#" + "".join(c * 2 for c in raw[1:])

    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(int(raw[i : i + 2], 16)) for i in (1, 3, 5))
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return raw if 1.05 / (luminance + 0.05) >= 5.5 else DEFAULT_ACCENT


WORKHUB_ACCENT = _accent(os.environ.get("WORKHUB_ACCENT", ""))

# How often (seconds) the notification bell refreshes itself.
WORKHUB_BELL_POLL_SECONDS = int(os.environ.get("WORKHUB_BELL_POLL_SECONDS", "30"))

# Testing aid: lets a superuser use the site as another user, including approving and signing
# in their name (core/view_as.py). Keep it off on a server with real data.
WORKHUB_ALLOW_VIEW_AS = env_bool("WORKHUB_ALLOW_VIEW_AS", False)

# --- Security when running behind HTTPS ---------------------------------------
if env_bool("DJANGO_SECURE_COOKIES", False):
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

SESSION_COOKIE_AGE = 60 * 60 * 12  # 12 hours: one shift

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
}
