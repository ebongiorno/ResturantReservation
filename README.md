# Restaurant Reservation & Waitlist API

CPSC 449 — Web Back-End Engineering | Fall 2026

A Python/Flask REST API for a **single restaurant**. Customers can reserve a specific table for a fixed time slot, cancel reservations, and join a waitlist. Staff can manage tables, reservations, and waitlist entries. This repository contains the back end only; use curl or Postman to send requests.

> **Project status:** Merged so far: the database schema and seed data, the shared MySQL connection, the application factory with the shared JSON error format, tables CRUD, reservation create/list/read, the waitlist endpoints, and the shared pytest setup. Authentication (`app/auth.py`) and reservation update/cancel are in progress. Sections still marked **Pending integration** must be verified before submission.

## Requirements

- Python **3.12+**
- MySQL Server **8.0+** (running locally on port 3306 by default)
- Git
- Dependencies from `requirements.txt`: `Flask`, `Flask-JWT-Extended`, `mysql-connector-python`, `python-dotenv`, `pytest`

## 1. Clone and install dependencies

In **Windows Command Prompt**, from the directory where you want the project:

```cmd
git clone https://github.com/ebongiorno/ResturantReservation.git
cd ResturantReservation
py -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

In **PowerShell**, activate with `.\.venv\Scripts\Activate.ps1` instead.

If you already cloned the repository, use `git pull origin main` **after the shared changes are merged into `main`**. Save or commit your work first.

## 2. Configure environment variables

Copy the example file to a private local `.env`:

```cmd
copy .env.example .env
```

Fill in the settings using **your own** local MySQL credentials:

```dotenv
DB_HOST=localhost
DB_PORT=3306
DB_USER=root
DB_PASSWORD=replace_with_your_local_password
DB_NAME=restaurant_db
JWT_SECRET_KEY=replace_with_a_random_secret
```

Generate a secret with `python -c "import secrets; print(secrets.token_hex(32))"` and paste the result as `JWT_SECRET_KEY`. Do **not** commit `.env`, passwords, or JWT secrets. A non-root database account with appropriate permissions is preferable outside local development.

## 3. Create and seed the database

Start MySQL Server before running these commands. From the **repository root**, run:

```cmd
mysql -u root -p -e "SOURCE database/schema.sql"
mysql -u root -p -e "SOURCE database/seed.sql"
```

Enter your local MySQL password when prompted. The initial seed data contains **six restaurant tables** and **three fixed slots** (5:00 PM, 6:30 PM, 8:00 PM). Run `seed.sql` once on a fresh database; rerunning the inserts may cause duplicate-key errors.

Verify the tables and sample records:

```cmd
mysql -u root -p -e "USE restaurant_db; SHOW TABLES;"
mysql -u root -p -e "SELECT * FROM restaurant_db.restaurant_tables;"
mysql -u root -p -e "SELECT * FROM restaurant_db.time_slots;"
```

Expected database tables: `users`, `restaurant_tables`, `time_slots`, `reservations`, `waitlist_entries`.

> `database/schema.sql` creates and selects the `restaurant_db` database. The commands above assume the MySQL CLI is on your Windows PATH. If you use a non-root account, substitute its username for `root` and ensure it has the required permissions.

## 4. Verify the Python database connection

From the repository root with the virtual environment activated:

```cmd
python -c "from app.db import get_db; db = get_db(); print('Connected to:', db.database); db.close()"
```

Expected output:

```text
Connected to: restaurant_db
```

The Flask modules can import `get_db` from `app.db`. **Each caller must close the connection**; for write operations, commit on success or roll back on failure.

## 5. Run the Flask API

From the repository root with the virtual environment activated:

```cmd
python -m flask --app app:create_app run --debug
```

The default development address is `http://127.0.0.1:5000`. Do not use Flask's development server for production.

`create_app()` registers each module's blueprint. Currently registered: `reservations`, `tables`, `waitlist`. **Pending integration:** register `auth_bp` in `app/__init__.py` when `app/auth.py` is merged.

**Shared conventions for module owners:**

- **Errors:** `from app.errors import error`, then `return error("Table already reserved", 409)` returns `{"error": {"code": "conflict", "message": "Table already reserved"}}`. Missing or invalid JWTs, unknown routes and wrong HTTP methods are converted to this format automatically.
- **Current user:** the JWT identity is the user id as a string (`create_access_token(identity=str(user_id))`). `reservations` and `waitlist` read it with `int(get_jwt_identity())` and look up `role` in the `users` table. `tables` reads a `role` claim from the token instead. **Pending integration:** the login route should add `additional_claims={"role": role}` so both approaches keep working.

## 6. API routes and permissions (planned contract)

All routes are prefixed with `/api/v1`. Requests and responses use JSON. Authenticated routes use a JWT access token: `Authorization: Bearer <TOKEN>`.

| Method | Route | Action | Access |
|---|---|---|---|
| POST | `/api/v1/auth/register` | Register customer | Public |
| POST | `/api/v1/auth/login` | Obtain token | Public |
| GET | `/api/v1/tables` | List tables (paginated) | Public |
| POST | `/api/v1/tables` | Create table | Staff |
| GET | `/api/v1/tables/<id>` | Read table | Public |
| PUT | `/api/v1/tables/<id>` | Update table | Staff |
| DELETE | `/api/v1/tables/<id>` | Delete/deactivate table | Staff |
| GET | `/api/v1/reservations` | Own reservations (all for staff) | Authenticated |
| POST | `/api/v1/reservations` | Create booking | Customer |
| GET | `/api/v1/reservations/<id>` | Read booking | Owner/staff |
| PUT | `/api/v1/reservations/<id>` | Change booking | Owner/staff |
| DELETE | `/api/v1/reservations/<id>` | Cancel booking | Owner/staff |
| GET | `/api/v1/waitlist` | List waitlist (oldest first, paginated) | Staff |
| POST | `/api/v1/waitlist` | Join waitlist | Customer |
| DELETE | `/api/v1/waitlist/<id>` | Leave waitlist | Owner/staff |
| POST | `/api/v1/waitlist/promote` | Turn the next eligible entry into a booking | Staff |

**Conventions:** At least tables and reservations provide full CRUD. Pagination: `GET /api/v1/tables?page=1&per_page=10`. Expected errors include `400` (bad input), `401` (authentication required), `403` (forbidden), `404` (not found), and `409` (booking conflict). The team plans a uniform error object, e.g. `{"error":{"code":"conflict","message":"Table already reserved"}}`.

**Example requests (templates; verify and complete once routes are implemented):**

```cmd
curl http://127.0.0.1:5000/api/v1/tables?page=1^&per_page=10
curl http://127.0.0.1:5000/api/v1/tables/1
curl -X POST http://127.0.0.1:5000/api/v1/auth/login -H "Content-Type: application/json" -d "{\"email\":\"customer@example.com\",\"password\":\"example-password\"}"
```

**Before submission:** Add a verified curl/Postman example for **every endpoint** above, including authenticated `POST`, `PUT`, and `DELETE` calls. Confirm actual request fields and responses with each module owner; do not assume the examples above represent working endpoints yet.

### Waitlist

Each date/slot has its own queue, ordered oldest first (by `created_at`, then `id`). A customer can join only when **no active table big enough for their party is free** for that date/slot. Otherwise the API returns `409` and they should book directly. Each customer can have only one `waiting` entry per date/slot. Leaving or being promoted keeps the row as history, with `status` set to `removed` or `promoted`.

In the examples below (Windows `cmd`), set `TOKEN` to a customer token and `STAFF_TOKEN` to a staff token.

**Join (customer):** `POST /api/v1/waitlist` returns `201`.

```cmd
curl -X POST http://127.0.0.1:5000/api/v1/waitlist -H "Authorization: Bearer %TOKEN%" -H "Content-Type: application/json" -d "{\"reservation_date\":\"2026-12-05\",\"slot_id\":1,\"party_size\":2}"
```

```json
{"id": 7, "user_id": 3, "reservation_date": "2026-12-05", "slot_id": 1, "party_size": 2, "status": "waiting", "position": 1, "created_at": "2026-12-01T14:02:11"}
```

Errors:
- `400`: bad or missing fields, a past date, or a party bigger than every table.
- `401`: no token.
- `403`: staff account.
- `404`: unknown slot.
- `409`: a suitable table is free, or the customer is already waiting for this date/slot.

**List (staff):** `GET /api/v1/waitlist` returns `200`. Optional query parameters:
- `date=YYYY-MM-DD`
- `slot_id`
- `status`: `waiting` (default), `promoted`, `removed` or `all`
- `page`: default 1
- `per_page`: default 10, maximum 100

`position` is the entry's place in its date/slot queue, or `null` if it isn't waiting. Customers get `403`.

```cmd
curl "http://127.0.0.1:5000/api/v1/waitlist?date=2026-12-05&slot_id=1&page=1&per_page=10" -H "Authorization: Bearer %STAFF_TOKEN%"
```

```json
{"waitlist": [{"id": 7, "user_id": 3, "reservation_date": "2026-12-05", "slot_id": 1, "party_size": 2, "status": "waiting", "position": 1, "created_at": "2026-12-01T14:02:11"}], "page": 1, "per_page": 10, "total": 1}
```

**Leave (owner or staff):** `DELETE /api/v1/waitlist/<id>` returns `200` with the entry, now `"status": "removed"`.

```cmd
curl -X DELETE http://127.0.0.1:5000/api/v1/waitlist/7 -H "Authorization: Bearer %TOKEN%"
```

Errors:
- `403`: another customer's entry.
- `404`: unknown id.
- `409`: the entry was already removed or promoted.

**Promote next (staff):** `POST /api/v1/waitlist/promote` returns `201`. In one transaction it:
1. Finds the earliest waiting party that fits a free table.
2. Books the smallest free table that fits them.
3. Marks their entry `promoted`.

Add an optional `table_id` to offer one specific freed table instead.

```cmd
curl -X POST http://127.0.0.1:5000/api/v1/waitlist/promote -H "Authorization: Bearer %STAFF_TOKEN%" -H "Content-Type: application/json" -d "{\"reservation_date\":\"2026-12-05\",\"slot_id\":1}"
```

```json
{"reservation": {"id": 12, "user_id": 3, "table_id": 1, "table_number": 1, "slot_id": 1, "reservation_date": "2026-12-05", "party_size": 2, "status": "confirmed"}, "waitlist_entry": {"id": 7, "user_id": 3, "reservation_date": "2026-12-05", "slot_id": 1, "party_size": 2, "status": "promoted", "position": null, "created_at": "2026-12-01T14:02:11"}}
```

Errors:
- `403`: customer account.
- `404`: nobody is waiting, or the slot or table doesn't exist.
- `409`: no free table, none big enough, or the chosen `table_id` is already booked.

## 7. Test the application

MySQL must be running and `.env` must contain working `DB_*` credentials. From the repository root with the virtual environment activated:

```cmd
python -m pytest -v
```

To run one module, add its file, for example `python -m pytest tests/test_waitlist.py -v`.

**How the test database works (`tests/conftest.py`):**

- Tests use a separate database, `restaurant_test_db`. At the start of each `pytest` run it is **dropped and rebuilt** from `database/schema.sql` and `database/seed.sql`, so you don't need to create it yourself. Your MySQL user needs permission to create and drop databases.
- `restaurant_db` is never touched. The run refuses to start if `DB_NAME` in `.env` is set to the test database.
- Each fixture deletes the users it created after the test, along with their reservations and waitlist entries.

**Shared fixtures:**

| Fixture | Gives you |
|---|---|
| `client`, `app` | Flask test client and app, connected to the test database |
| `token`, `auth_headers` | A temporary customer's JWT, and the matching `Authorization` header |
| `staff_headers` | The same temporary user, changed to `staff` |
| `other_customer_headers` | A second customer, for ownership tests |
| `reservation_data` | A valid reservation request body |
| `make_user(role="customer")` | A new user dict with `id`, `email`, `password`, `role`, `token` and `headers` |
| `customer`, `other_customer`, `staff` | Ready-made `make_user` users |
| `db` | `db.query(sql, params)` returns rows as dicts; `db.execute(sql, params)` commits and returns `lastrowid` |
| `future_date` | The ISO date one week from today |

Current suites:
- `tests/test_tables.py`: tables CRUD, using a mocked database.
- `tests/test_reservations.py`: reservation create/list/read, including a test with simultaneous bookings.
- `tests/test_waitlist.py`: join, list, leave and promote; queue order and positions; pagination and filters; duplicate prevention, including simultaneous joins; and customer/staff/owner permissions.

**Pending integration:** auth tests.

## Design and consistency rules

- **One restaurant**, with fixed, non-overlapping slots; customers choose an available specific table.
- **Customer/staff authorization**; customers may manage only their own bookings and waitlist entries, while staff manage restaurant resources. Staff registration must not be publicly self-selectable.
- **Confirmed bookings** for a given table/date/slot cannot overlap. The database schema includes a generated active-booking key and a unique constraint; canceled reservations remain in history and release their slot.
- **Waitlist:** each date/slot's queue is ordered oldest first (by `created_at`, then `id`). Each customer can have one `waiting` entry per date/slot. A join locks the customer's `users` row before checking for an existing entry, so simultaneous joins can't create duplicates. Staff promote entries with `POST /api/v1/waitlist/promote`. Automatic promotion is optional.
- No website, payments, notifications, multi-restaurant setup, Redis, Docker, or microservices are required.

## Repository layout

```text
app/
  __init__.py        # Flask app factory (team integration)
  auth.py            # Authentication and roles
  db.py              # Shared MySQL connection
  errors.py          # Shared JSON error format and handlers
  tables.py          # Restaurant table endpoints
  reservations.py    # Booking endpoints
  waitlist.py        # Waitlist endpoints
database/
  schema.sql         # MySQL schema
  seed.sql           # Sample database rows
tests/
  conftest.py        # Shared test database setup and fixtures
  test_*.py          # One test module per feature
pytest.ini           # pytest settings
requirements.txt     # Python dependencies
.env.example         # Safe configuration template
README.md            # Setup and API documentation
```

The listed application modules and test files are the **planned final layout**; some may not exist yet.

## Team responsibilities

| Member | Workstream |
|---|---|
| 1 | Authentication, JWT login, role/ownership authorization and auth tests |
| 2 | MySQL schema/seed, connection helper, tables CRUD, pagination and tests |
| 3 | Reservations CRUD, availability, transactions and conflict tests |
| 4 | Waitlist, pytest/integration coordination, README integration |

All team members contribute to the report, scaling analysis, testing, Git history, and presentation.

## Submission and presentation

- **November 21, 2026:** Final repository link and tagged release/ZIP; 8–12 page report PDF; individual peer evaluations.
- **December 5, 2026:** Team presentation (10 minutes + 3 minutes of questions). All members speak.

## Final README verification checklist

Before submitting, confirm on a clean machine that: environment setup works; the database builds and seeds successfully; the app starts; each route has a working curl/Postman example; `pytest` uses isolated test data and passes; and the documented sample responses match the real API. Remove all **Pending integration** notes only after those steps are verified.
