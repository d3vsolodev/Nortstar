# Inventory and Warehouse Management System

Django 5.2, PostgreSQL, Bootstrap 5, HTMX, OpenPyXL, Firebase Authentication.

## Set up Firebase (once)
1. At https://console.firebase.google.com create a project.
2. **Authentication > Sign-in method:** enable **Google** only.
3. **Authentication > Settings > Authorized domains:** make sure `localhost` is listed (add it if not).
4. **Project settings > General > Your apps:** add a Web app and copy `apiKey`, `authDomain`, `projectId`.
5. Copy `.env.example` to `.env`, paste those values, set a unique `DB_PASSWORD`, set the client-facing
   `APP_NAME`, and put the administrator Gmail in `STAFF_EMAILS`.

No service account key is needed.

## Run it
Needs Python 3.10+ and PostgreSQL (or Docker).

```bash
cp .env.example .env                 # Windows: Copy-Item .env.example .env
# Fill in the Firebase values below, then:
docker compose up --build -d         # web, PostgreSQL, and background worker
docker compose exec web python manage.py seed_demo
```

Open http://localhost:8000. `docker compose logs -f web worker` shows service logs.
The Compose file exposes PostgreSQL on port 5433 for local development. It refuses to start until a
database password is set; choose a long unique value and keep `.env` private.

To run Django directly instead of in Docker, set `DB_HOST=127.0.0.1` and `DB_PORT=5433` in `.env`,
then start PostgreSQL with `docker compose up -d db` and run:

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```
In a second terminal (same virtual environment), for background tasks:

```bash
python manage.py runworker
```
Open http://localhost:8000 (use `localhost`, not `127.0.0.1`, so Firebase accepts it).

## Inventory roles

Run `python manage.py setup_roles` once, then assign users to the `Admin`, `Warehouse staff`, or
`Viewer` Django groups from the Django admin. Admin and Warehouse staff can post movements, manage
catalog data, place and receive orders, import workbooks, and queue tasks. Viewers are read-only.
Legacy `is_staff` accounts remain operational. A Google account in `STAFF_EMAILS` is a Django
superuser and can administer users and groups; group membership alone does not grant `/admin/` access.

## Large-data review

Create a separate local PostgreSQL database named `inventory_loadtest`, apply migrations, then seed it:

```powershell
$env:PGPASSWORD = $env:DB_PASSWORD
docker compose exec db createdb -U inventory inventory_loadtest
$env:DB_NAME = "inventory_loadtest"
$env:DB_HOST = "127.0.0.1"
$env:DB_PORT = "5433"
python manage.py migrate
python manage.py seed_bulk
python manage.py benchmark_pages
```

The command refuses to run unless `DEBUG=1`, the database name ends in `_loadtest`, and it has no
products or movements. Defaults are 5,000 products and 100,000 valid inbound ledger movements.
Large exports are queued through the worker and become downloadable from Background tasks.
The local warm timing sample is documented in `docs/PERFORMANCE.md`; repeat it on deployment hardware.

## Backups

Use managed PostgreSQL point-in-time recovery for production. For a manual Compose backup, store the
dump outside the application container and restrict access to it:

```powershell
docker compose exec -T db pg_dump -U inventory -Fc inventory > inventory-backup.dump
```

Test restore procedures against a separate database before relying on a backup. A backup is not
verified until it has been restored and the application can read it.

## AI inventory assistant
The assistant answers common stock and reorder questions from the live database without an AI key.
For open-ended natural-language answers, set `OPENAI_API_KEY` in the server environment. The key is
only read by Django; the browser never receives it. The server sends the question and a limited
inventory snapshot to the OpenAI Responses API. AI calls are optional, read-only, and limited to
12 requests per signed-in session per minute. Usage is billed to the API account.

## Deploying
The Docker image runs Gunicorn, serves collected static assets with WhiteNoise, and applies migrations
before the web process starts. Place it behind an HTTPS reverse proxy or managed TLS load balancer.
Before deployment, set these values in the deployment environment:

- `DJANGO_DEBUG=0`, a newly generated `DJANGO_SECRET_KEY`, and production `DJANGO_ALLOWED_HOSTS`.
- `DJANGO_CSRF_TRUSTED_ORIGINS=https://your-domain.example`.
- `DJANGO_SECURE_SSL_REDIRECT=1`; set `DJANGO_TRUST_PROXY_SSL=1` only when a trusted proxy sets
  `X-Forwarded-Proto` correctly. Set `DJANGO_SECURE_HSTS_SECONDS` after HTTPS is confirmed.
- Set `DJANGO_HSTS_INCLUDE_SUBDOMAINS=1` only if every subdomain is HTTPS-only; use
  `DJANGO_HSTS_PRELOAD=1` only if you intend to opt in to browser preload lists.
- Production database credentials, Firebase project settings, and the allowed/staff Gmail lists.
- `OPENAI_API_KEY` only if natural-language AI answers are wanted.
- `APP_NAME` for the client’s brand label in the sidebar, sign-in page, and assistant.

Generate a fresh Django key rather than using the example placeholder:

```powershell
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

## Client handoff

Before the client starts using the system:

1. Set the client name in `APP_NAME` and confirm the production domain, Firebase project, and HTTPS.
2. Add at least two trusted administrator Gmail addresses to `STAFF_EMAILS`; set `ALLOWED_EMAILS`
   when access should be restricted to an explicit list.
3. Create the first production staff login and confirm a normal user has read-only access.
4. Import the client’s current products and opening quantities, then verify totals against their source.
5. Agree on who owns database backups, restores, domain renewal, Firebase billing, and AI API billing.

Do not send the client the server `.env` or API keys. Share user access through the allowlist instead.

Run `python manage.py check --deploy` with the production environment before rollout. Keep `.env` out
of source control and backups that are available to untrusted users. Use managed PostgreSQL backups
and monitor application/worker logs.

## Sign-in and access
Google sign-in is the only way in. The server verifies the Firebase ID token and accepts only verified
`@gmail.com` accounts, so typed-in or unverified emails cannot get an account.

| Who | Access |
|---|---|
| Gmail listed in `STAFF_EMAILS` | superuser access, including `/admin/` |
| Admin / Warehouse staff group | inventory write workflows |
| Viewer group or unassigned Gmail | read only |
| With `ALLOWED_EMAILS` set, a Gmail on neither list | refused |

The staff allowlist is re-applied at every successful Google sign-in. Removing an address revokes its
staff role the next time that user signs in.

Run the tests with `python manage.py test inventory -v 2` (the database user needs CREATEDB).

## Lecturer demo (after `seed_demo`)
1. **Receive goods:** Purchase orders > PO-00001. Enter a quantity, pick a location, Receive goods.
2. **Issue goods:** Movements > New movement > Stock out.
3. **Transfer:** New movement > Transfer. Current stock shows beside the form.
4. **Negative stock blocked:** issue 999 of any product.
5. **Low stock:** Reports, then export to Excel.
6. **Import:** Data > Excel import with `sample_data/sample_inventory.xlsx`. Existing opening stock is skipped.
7. **Retry handling:** Tasks > Retry demonstration, with the worker running. It fails twice, then succeeds.

## Requirements and deliverables
| Item | Where |
|---|---|
| ERD | `docs/ERD.md`, `docs/erd.png` |
| Stock calculation rules | `docs/STOCK_RULES.md` |
| Importable sample inventory | `sample_data/sample_inventory.xlsx` |
| Transaction test evidence | `docs/evidence/test_results.txt`, screenshots |
| Inventory and movement reports | `docs/evidence/report_*.xlsx` |
| Extension: background task | `inventory/tasks.py`, Tasks page |

## Code map
- `inventory/auth.py`, `static/login.js`: Firebase sign-in
- `inventory/models.py`: data model and database constraints
- `inventory/services.py`: all stock rules
- `inventory/excel.py`: import and export
- `inventory/tasks.py`: PostgreSQL task queue with exponential backoff
- `inventory/views.py`, `templates/`: web interface

## Known limits
- Average cost is replayed from the movement ledger on demand. Large exports are sent to the worker,
  but a periodic balance snapshot would be needed for much larger production ledgers.
- Warehouse staff currently share write access across all warehouses; warehouse-scoped roles are not
  implemented.
- Sign-in needs internet access (Firebase). The automated tests do not.
- Before deploying, set `DJANGO_DEBUG=0`, a secret key, allowed hosts, database credentials, HTTPS
  and secure cookies, and serve static files with a web server.
