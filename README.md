# WorkHub

WorkHub is a small internal web app for a factory office. It replaces the habit of sending repair requests and paperwork back and forth over LINE. Everything lives in one place, and each part of the app has its own permissions per group, so people only see what they need.

There are three modules right now:

- **Repairs.** Someone reports a broken machine (optionally by scanning a QR code stuck on it), a technician picks it up, fixes it, writes a short report, and the person who reported it confirms the fix before the job is closed.
- **Document review.** Send a document through a chain of reviewers, step by step, and always know whose desk it's sitting on.
- **Document forms.** Fill in the company's own Word/Excel forms in the browser, download the filled file to print, and send it for review if the form needs approval.

The UI is in Thai and English (switch with TH | EN in the menu), works on phones, and has a light and dark theme. Each person can also pick the main colour in their own browser (palette button in the menu). Dates show in the Buddhist calendar when the UI is in Thai.

## Trying it out

You need Python 3.11 or newer and nothing else. Both launchers below check the PC first. If Python, a package or a firewall rule is missing, they say so, show the command, and ask before running it. On macOS and Linux you install Python itself by hand. When everything is there they just start, with no internet needed. To check without starting the site, run `scripts\check-pc.cmd` (add `--phones` to include the firewall).

**Just on your own machine:**

```
scripts\local.cmd
```

Then open http://127.0.0.1:8000. It uses SQLite and fills the database with demo data the first time. Every demo account uses the password `demo1234`, including `admin`. Phones can't open this address, so machine QR codes printed from here won't work on them.

**With other people on the same Wi-Fi/LAN** (e.g. a few technicians on their phones):

```
scripts\pilot.cmd          (Windows)
./scripts/pilot.sh         (macOS / Linux)
```

It prints a LAN address and a QR code that phones can scan. Use that address on the PC too when you print machine QR codes, because the code contains the address you have open. If this is the first launcher you run, `admin` gets the password `admin1234`; after `local.cmd` it is still `demo1234`. The window shows the one that works. The other demo accounts use `demo1234`. Change them, or add real users from the Users page. Closing the window or pressing Ctrl+C stops everything.

If phones can't connect, answer `y` when the launcher offers to open Windows Firewall for port 8000. Windows then asks for an administrator. On a company PC that is usually IT, and the command to send them is on the screen.

Both of these run in debug mode over plain HTTP. They're for trying things out, not for keeping real data long term. The machine running them has to stay awake.

### Demo accounts

| User | Who they are | Good for trying |
|---|---|---|
| `somchai`, `malee` | Production staff | Reporting repairs, confirming fixes, sending documents |
| `wichai`, `anan` | Technicians | Taking jobs, waiting for parts, writing repair reports |
| `prasert` | Maintenance lead | Assigning jobs, adding machines, printing QR codes |
| `wipa` | Manager | Dashboards, final approvals, managing review routes and forms |
| `nok`, `kanya` | Accounting | Approving the accounting step (either one is enough) |
| `tv` | Wall screen | Open `/maintenance/board.html` on the workshop TV |
| `admin` | System admin | Everything, including the Users and Groups pages |

### Testing with several users

With `WORKHUB_ALLOW_VIEW_AS=1`, which both launchers above set, a superuser such as `admin` can use the site as another user without logging out. Pick **Use as…** in the user menu to switch the current tab, or open **Side by side** to see two to four users on one screen, each in their own pane. An amber bar shows who you are using the site as. Whatever you do there really happens in that person's name; the audit log also records you. It is off by default. Leave it off on a server with real data, because it lets an admin approve and sign as anyone.

## Running it for real

The real setup is a Linux box with [Docker Engine](https://docs.docker.com/engine/install/) (the free engine, not Docker Desktop), reachable only from the company network. It always runs over HTTPS with a certificate from a small CA you create yourself.

```bash
git clone https://github.com/Smild77/workhub.git
cd workhub
./scripts/start.sh            # add --demo if you want the demo data
```

The script doesn't ask anything. It creates `.env` with random secrets, makes the HTTPS certificates in `deploy/certs/`, builds and starts everything, waits until the site answers, and prints the address. It also sets up a nightly backup in cron.

What runs: `db` (PostgreSQL 16), `web` (Django), `scheduler` (reminders, cleanup and other timed jobs), and `nginx` (HTTPS on 443; port 80 redirects to it).

A few things you'll probably need:

- **Opening it from other PCs.** Go to `https://<server IP>`. The IP has to be in `DJANGO_ALLOWED_HOSTS` in `.env`. The script adds the machine's first IP for you. For a new IP or hostname, edit `.env`, run `./scripts/make-certs.sh <IP>`, then `docker compose up -d`.
- **The "not secure" warning.** Browsers will complain until each device trusts `deploy/certs/ca.crt`. You only do it once per device; [deploy/certs/README.md](deploy/certs/README.md) shows how on Windows, Android and iPhone. Never hand out `ca.key`. Once the certificates are made, move `ca.key` off the server and keep it somewhere safe. You only need it again to renew.
- **Ports.** `WORKHUB_HTTP_PORT` / `WORKHUB_HTTPS_PORT` in `.env`.
- **Brand.** `WORKHUB_SITE_NAME` and `WORKHUB_ACCENT=#rrggbb` (the main colour) in `.env`.
- **Document numbers.** They look like `MR-6912-0007`: prefix, two-digit Buddhist year, month, then a counter that restarts every month. Set `WORKHUB_DOC_YEAR=ce` before the first document if you want the Gregorian year. After that it's locked.

### First-time setup without demo data

1. `./scripts/start.sh`
2. Log in as `admin`. The password is `DJANGO_SUPERUSER_PASSWORD` in `.env`.
3. User menu → **Users** → **Groups and access** tab: create a group per department and choose what each group can do in each module (none / view / use / manage). Someone in several groups gets the highest level.
4. Technicians must be in the group named `ช่างซ่อมบำรุง` (or whatever `WORKHUB_TECHNICIAN_GROUP` says), and that group needs at least "use" on Repairs.
5. **Users** → add people and tick their groups. New users have to pick their own password the first time they log in.
6. Repairs → **Machines** → add your machines → **Print QR** and stick the codes on the machines.

Don't expose it to the internet. And ask your manager or IT before putting real data in it, especially anything financial.

## Backups

```bash
./scripts/backup.sh       # writes backups/db-*.sql.gz and backups/media-*.tar.gz, keeps the last 14
./scripts/restore.sh backups/db-XXXX.sql.gz backups/media-XXXX.tar.gz   # replaces the current data!
```

`start.sh` installs a nightly backup at 23:30 (check with `crontab -l`), and `update.sh` takes a backup before every update and stops if the backup fails. Copy the `backups` folder to another machine now and then. A backup on the same disk won't help when that disk dies.

### Practise a restore

A backup you've never restored is a guess. Do this once before going live, then every few months. It uses a separate Compose project, so your real data isn't touched.

1. Run `./scripts/backup.sh` and check you got a new pair of files.
2. Start a throwaway copy on other ports: `export COMPOSE_PROJECT_NAME=wh-drill WORKHUB_HTTP_PORT=8080 WORKHUB_HTTPS_PORT=8443`, then `docker compose up -d --build`.
3. In that same shell, restore the files you just made: `./scripts/restore.sh backups/db-XXXX.sql.gz backups/media-XXXX.tar.gz`.
4. Open `https://<IP>:8443`, log in with a real account, and look at `/health.html`.
5. Compare: same number of repair jobs, reviews and documents as the real site? Open the newest one and check its photos and attachments. Download a form and make sure it opens in Word.
6. Clean up: `docker compose down -v`, then `unset COMPOSE_PROJECT_NAME WORKHUB_HTTP_PORT WORKHUB_HTTPS_PORT`.

Write down when you did it and what happened. Fix anything that failed before real data goes in.

## Updating

```bash
./scripts/update.sh
```

It backs up, pulls the latest code (`git pull --ff-only`), rebuilds, restarts, waits until the site is up and prints the version. Your data stays; database changes are applied automatically. The version number is in `VERSION` and what changed is in `CHANGELOG.md`.

## Health page

Admins can open user menu → **System health** (`/health.html`). It shows whether the database is fine, how much disk is left, when the last backup ran (red after 36 hours), when the timed jobs last ran, and which version is running. For outside monitoring there's `GET /api/health/live`, which needs no login.

## Development

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export DJANGO_DEBUG=1                                 # Windows: set DJANGO_DEBUG=1
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Without `DATABASE_URL` it uses SQLite (`db.sqlite3`). Docker uses PostgreSQL 16.

```bash
python manage.py test                  # all Django tests (add --parallel 4 to speed up)
python manage.py run_jobs --list       # timed jobs; --force <name> runs one now
```

The browser tests in `tests/e2e/` drive a real Chromium through the main path of each module: report → take → fix → confirm a repair, send a review through every step, and fill → send → approve → download a form and open the Word file. They start their own server on a free port with a fresh demo database.

```bash
pip install -r requirements.txt -r requirements-dev.txt
playwright install chromium            # once (on a bare Linux box: playwright install --with-deps chromium)
pytest tests/e2e
```

If Playwright's Chromium won't start, point it at another one: `E2E_CHROME_PATH=/usr/bin/google-chrome pytest tests/e2e`.

The Windows launchers are tested by running the real `.cmd` files with typed answers: fresh PC, busy port, no internet, broken `.venv`, firewall, no Python. That changes firewall rules, so leave it to CI (`tests/windows/test_launchers.py`). Set `WORKHUB_TEST_WINGET=1` there to install Python for real as well.

GitHub Actions runs all of these on every push and pull request. The Django tests run against PostgreSQL 16, with a check for missing migrations.

### How the code is laid out

```
config/        settings; anything that differs between machines comes from the environment / .env
core/          the shared parts: users and groups, permissions, notifications,
               attachments, audit log, document numbers, timed jobs, health check
maintenance/   repairs
reviews/       document review (spec in docs/REVIEWS.md)
documents/     document forms (spec in docs/DOCUMENTS.md)
demo/          seed_demo, the demo data
frontend/      the web pages: plain HTML + Alpine.js, served by nginx, talking to /api
deploy/        nginx config and HTTPS certificates (certs are not in git)
scripts/       start, update, backup, restore, certificates, local and pilot launchers,
               and the PC check they run first (check-pc.cmd, check_pc.py)
pilot/         the LAN pilot runner used by pilot.cmd / pilot.sh
tests/e2e/     browser tests (Playwright + pytest)
tests/windows/ runs the .cmd launchers on a real Windows machine (CI)
```

Each module keeps its rules in `services.py` (who can do what, in which state, and who gets notified), its reads in `selectors.py`, and a thin `api.py` on top. The frontend never decides permissions on its own; it shows whatever the API says the user can do.

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) has the conventions: API shapes and error codes, how the frontend is put together, translations, theming, and how to add a new module.

## Not done yet

- Push notifications on phones
- Importing users and machines from Excel, and exporting repair reports to Excel
- Preventive maintenance plans based on each machine's history
