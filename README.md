# Restaurant Reservation & Waitlist API

CPSC 449 — Web Back-End Engineering | Fall 2026

A Python/Flask REST API for a **single restaurant**. Customers can register, log in, reserve a specific table for a fixed time slot, change or cancel their reservations, and join a waitlist when the slot is full. Staff can manage tables, see and change every reservation, view the waitlist and promote the next waiting party. This repository contains the back end only; use curl or Postman to send requests.

## Requirements

- Python **3.12+**
- MySQL Server **8.0+** (running locally on port 3306 by default)
- Git
- Dependencies from `requirements.txt`: `Flask`, `Flask-JWT-Extended`, `mysql-connector-python`, `python-dotenv`, `pytest`, `tzdata`

## 1. Clone and install dependencies

In **Windows Command Prompt**, from the directory where you want the project:

```cmd
git clone https://github.com/ebongiorno/ResturantReservation.git
cd ResturantReservation
py -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

In **PowerShell**, activate with `.\.venv\Scripts\Activate.ps1` instead. All other commands in this README are written for **Command Prompt**.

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

Generate a secret with `python -c "import secrets; print(secrets.token_hex(32))"` and paste the result as `JWT_SECRET_KEY`. Do **not** commit `.env`, passwords, or JWT secrets. `.env` is already listed in `.gitignore`.

## 3. Create and seed the database

Start MySQL Server, then run these from the **repository root** in Command Prompt. Enter your MySQL password when prompted.

```cmd
mysql -u root -p < database\schema.sql
mysql -u root -p < database\seed.sql
```

Check that it worked:

```cmd
mysql -u root -p -e "USE restaurant_db; SHOW TABLES;"
```

Expected tables: `reservations`, `restaurant_tables`, `revoked_tokens`, `time_slots`, `users`, `waitlist_entries`. The seed data adds **six restaurant tables** (capacities 2, 2, 4, 4, 6 and 8) and **three fixed time slots** (5:00 PM, 6:30 PM and 8:00 PM).

- **`mysql` is not recognized:** the MySQL folder isn't on your PATH. Use the full path instead, for example `"C:\Program Files\MySQL\MySQL Server 9.4\bin\mysql.exe" -u root -p < database\schema.sql` (change `9.4` to your version). Or, in **MySQL Workbench**, use *File → Open SQL Script*, open `database/schema.sql`, click the lightning bolt to run it, then do the same for `database/seed.sql`.
- **To start over** with an empty database, run `mysql -u root -p -e "DROP DATABASE restaurant_db;"` and then both commands above again. `seed.sql` should only be run once on a fresh database.
- Use the `<` form shown above. `mysql -e "SOURCE ..."` does not work on every MySQL version.

## 4. Verify the Python database connection

From the repository root with the virtual environment activated:

```cmd
python -c "from app.db import get_db; db = get_db(); print('Connected to:', db.database); db.close()"
```

Expected output:

```text
Connected to: restaurant_db
```

## 5. Run the Flask API

```cmd
python -m flask --app app:create_app run --debug
```

The API runs at `http://127.0.0.1:5000`. Leave this window open and send requests from a **second** Command Prompt window. Do not use Flask's development server in production.

## 6. Create a staff account

Registration always creates a **customer**, so nobody can make themselves staff. To get a staff account, register normally (see section 8), then change the role in MySQL:

```cmd
mysql -u root -p -e "UPDATE restaurant_db.users SET role = 'staff' WHERE email = 'staff@example.com';"
```

Then log in as that user to get a staff token.

## 7. API routes and permissions

All routes are prefixed with `/api/v1`. Requests and responses use JSON. Protected routes need a JWT from `POST /api/v1/auth/login` in the header `Authorization: Bearer <TOKEN>`.

| Method | Route | Action | Access |
|---|---|---|---|
| POST | `/api/v1/auth/register` | Create a customer account | Public |
| POST | `/api/v1/auth/login` | Log in and get a token | Public |
| GET | `/api/v1/auth/me` | View your own account | Logged in |
| POST | `/api/v1/auth/logout` | Log out (the token stops working) | Logged in |
| GET | `/api/v1/tables` | List tables (paginated) | Public |
| GET | `/api/v1/tables/<id>` | Read one table | Public |
| POST | `/api/v1/tables` | Create a table | Staff |
| PUT | `/api/v1/tables/<id>` | Update a table | Staff |
| DELETE | `/api/v1/tables/<id>` | Deactivate a table | Staff |
| GET | `/api/v1/reservations` | List your reservations (all for staff, paginated) | Logged in |
| POST | `/api/v1/reservations` | Book a table | Customer |
| GET | `/api/v1/reservations/<id>` | Read one reservation | Owner or staff |
| PATCH | `/api/v1/reservations/<id>` | Change table, slot, date or party size | Owner or staff |
| DELETE | `/api/v1/reservations/<id>` | Cancel a reservation | Owner or staff |
| POST | `/api/v1/waitlist` | Join the waitlist for a full slot | Customer |
| GET | `/api/v1/waitlist` | List the waitlist (oldest first, paginated) | Staff |
| DELETE | `/api/v1/waitlist/<id>` | Leave the waitlist | Owner or staff |
| POST | `/api/v1/waitlist/promote` | Turn the next waiting party into a reservation | Staff |

**Conventions:**

- **Errors** use the format `{"error": {"code": "conflict", "message": "Table already reserved"}}`. The tables endpoints currently return a shorter `{"error": "Table not found"}` for their own validation, permission and not-found errors.
- **Status codes:** `200` OK, `201` created, `204` no content, `400` bad input, `401` missing, invalid, expired or logged-out token, `403` not allowed, `404` not found, `405` wrong method, `409` conflict (for example, a double booking).
- **Pagination:** `?page=1&per_page=10` (maximum 100) on the tables, reservations and waitlist lists.
- **Tokens expire after 15 minutes.** If requests start returning `401`, log in again.
- Dates use `YYYY-MM-DD` and must not be in the past. Time slot ids are `1` (5:00 PM), `2` (6:30 PM) and `3` (8:00 PM).

## 8. Example requests

These examples run in **Command Prompt** while the API is running. Run them **in order** on a freshly seeded database: later examples use the ids created by earlier ones. They use the date `2027-06-15`; any future date works.

After each login, copy the `access_token` value from the response and save it with `set`. The token goes in place of `<paste access_token here>`, without quotes.

### Accounts and login

**Register** three users. All of them start as customers (`201`):

```cmd
curl -X POST http://127.0.0.1:5000/api/v1/auth/register -H "Content-Type: application/json" -d "{\"name\":\"Ann Lee\",\"email\":\"ann@example.com\",\"password\":\"password123\"}"
curl -X POST http://127.0.0.1:5000/api/v1/auth/register -H "Content-Type: application/json" -d "{\"name\":\"Ben Diaz\",\"email\":\"ben@example.com\",\"password\":\"password123\"}"
curl -X POST http://127.0.0.1:5000/api/v1/auth/register -H "Content-Type: application/json" -d "{\"name\":\"Sam Staff\",\"email\":\"staff@example.com\",\"password\":\"password123\"}"
```

```json
{"email": "ann@example.com", "id": 1, "name": "Ann Lee", "role": "customer"}
```

Errors: `400` for a missing name, an invalid email or a password shorter than 8 characters; `409` if the email is already registered.

Make Sam staff, as described in section 6:

```cmd
mysql -u root -p -e "UPDATE restaurant_db.users SET role = 'staff' WHERE email = 'staff@example.com';"
```

**Log in** as each user (`200`) and save each token:

```cmd
curl -X POST http://127.0.0.1:5000/api/v1/auth/login -H "Content-Type: application/json" -d "{\"email\":\"ann@example.com\",\"password\":\"password123\"}"
set TOKEN=<paste access_token here>

curl -X POST http://127.0.0.1:5000/api/v1/auth/login -H "Content-Type: application/json" -d "{\"email\":\"ben@example.com\",\"password\":\"password123\"}"
set TOKEN2=<paste access_token here>

curl -X POST http://127.0.0.1:5000/api/v1/auth/login -H "Content-Type: application/json" -d "{\"email\":\"staff@example.com\",\"password\":\"password123\"}"
set STAFF_TOKEN=<paste access_token here>
```

```json
{"access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."}
```

A wrong email or password returns `401`.

**View your account** (`200`). The password hash is never returned:

```cmd
curl http://127.0.0.1:5000/api/v1/auth/me -H "Authorization: Bearer %TOKEN%"
```

```json
{"email": "ann@example.com", "id": 1, "name": "Ann Lee", "role": "customer"}
```

### Tables

**List** (public, paginated, `200`):

```cmd
curl "http://127.0.0.1:5000/api/v1/tables?page=1&per_page=3"
```

```json
{"data": [{"capacity": 2, "id": 1, "is_active": 1, "table_number": 1}, {"capacity": 2, "id": 2, "is_active": 1, "table_number": 2}, {"capacity": 4, "id": 3, "is_active": 1, "table_number": 3}], "page": 1, "per_page": 3, "total": 6}
```

**Read one** (public, `200`; `404` if it doesn't exist):

```cmd
curl http://127.0.0.1:5000/api/v1/tables/1
```

**Create** (staff, `201`; `409` if the table number exists; `403` for a customer):

```cmd
curl -X POST http://127.0.0.1:5000/api/v1/tables -H "Authorization: Bearer %STAFF_TOKEN%" -H "Content-Type: application/json" -d "{\"table_number\":7,\"capacity\":4}"
```

```json
{"capacity": 4, "id": 7, "is_active": 1, "table_number": 7}
```

**Update** (staff, `200`):

```cmd
curl -X PUT http://127.0.0.1:5000/api/v1/tables/7 -H "Authorization: Bearer %STAFF_TOKEN%" -H "Content-Type: application/json" -d "{\"table_number\":7,\"capacity\":6}"
```

**Deactivate** (staff, `204` with no body). The row is kept but the table can no longer be booked:

```cmd
curl -X DELETE http://127.0.0.1:5000/api/v1/tables/7 -H "Authorization: Bearer %STAFF_TOKEN%"
```

### Reservations

**Book** (customer, `201`). Ann books the only 8-seat table:

```cmd
curl -X POST http://127.0.0.1:5000/api/v1/reservations -H "Authorization: Bearer %TOKEN%" -H "Content-Type: application/json" -d "{\"table_id\":6,\"slot_id\":3,\"reservation_date\":\"2027-06-15\",\"party_size\":8}"
```

```json
{"id": 1, "party_size": 8, "reservation_date": "2027-06-15", "slot_id": 3, "status": "confirmed", "table_id": 6, "user_id": 1}
```

Errors:
- `400`: bad fields, a past date, or a party bigger than the table.
- `403`: staff account.
- `404`: unknown table or slot.
- `409`: the table is already booked for that date and slot.

**List** your reservations (`200`). Staff see everyone's:

```cmd
curl "http://127.0.0.1:5000/api/v1/reservations?page=1&per_page=10" -H "Authorization: Bearer %TOKEN%"
```

**Read one** (owner or staff, `200`; another customer gets `403`):

```cmd
curl http://127.0.0.1:5000/api/v1/reservations/1 -H "Authorization: Bearer %TOKEN%"
```

**Change** any of `table_id`, `slot_id`, `reservation_date`, `party_size` (owner or staff, `200`). Fields you leave out keep their old values:

```cmd
curl -X PATCH http://127.0.0.1:5000/api/v1/reservations/1 -H "Authorization: Bearer %TOKEN%" -H "Content-Type: application/json" -d "{\"party_size\":7}"
```

```json
{"id": 1, "party_size": 7, "reservation_date": "2027-06-15", "slot_id": 3, "status": "confirmed", "table_id": 6, "user_id": 1}
```

Errors: `400` for an unknown field or bad value, and `409` for a cancelled or past reservation or a table that's already booked.

**Cancel** — shown in the waitlist steps below.

### Waitlist

A customer can join only when **no active table big enough for their party is free** for that date and slot; otherwise the API returns `409` and they should book directly. Each date and slot has its own queue, oldest first. Each customer can have one waiting entry per date and slot. Leaving or being promoted keeps the row as history, with `status` set to `removed` or `promoted`.

**Join** (customer, `201`). Ben wants the 8-seat table that Ann booked, so he joins the waitlist:

```cmd
curl -X POST http://127.0.0.1:5000/api/v1/waitlist -H "Authorization: Bearer %TOKEN2%" -H "Content-Type: application/json" -d "{\"reservation_date\":\"2027-06-15\",\"slot_id\":3,\"party_size\":8}"
```

```json
{"created_at": "2026-12-04T18:53:47", "id": 1, "party_size": 8, "position": 1, "reservation_date": "2027-06-15", "slot_id": 3, "status": "waiting", "user_id": 2}
```

Errors:
- `400`: bad fields, a past date, or a party bigger than every table.
- `403`: staff account.
- `404`: unknown slot.
- `409`: a suitable table is free, or the customer is already waiting for this date and slot.

**List** (staff, `200`). Optional filters: `date`, `slot_id`, `status` (`waiting` by default, `promoted`, `removed` or `all`), `page`, `per_page`. `position` is the entry's place in line, or `null` if it isn't waiting. Customers get `403`.

```cmd
curl "http://127.0.0.1:5000/api/v1/waitlist?date=2027-06-15&slot_id=3&page=1&per_page=10" -H "Authorization: Bearer %STAFF_TOKEN%"
```

```json
{"page": 1, "per_page": 10, "total": 1, "waitlist": [{"created_at": "2026-12-04T18:53:47", "id": 1, "party_size": 8, "position": 1, "reservation_date": "2027-06-15", "slot_id": 3, "status": "waiting", "user_id": 2}]}
```

**Cancel a reservation** (owner or staff, `200`). Ann cancels, which frees the 8-seat table:

```cmd
curl -X DELETE http://127.0.0.1:5000/api/v1/reservations/1 -H "Authorization: Bearer %TOKEN%"
```

```json
{"id": 1, "message": "Reservation cancelled successfully", "status": "cancelled"}
```

The reservation is kept with status `cancelled`. Cancelling twice, or cancelling a past reservation, returns `409`.

**Promote the next party** (staff, `201`). In one transaction this:
1. Finds the earliest waiting party that fits a free table.
2. Books the smallest free table that fits them.
3. Marks their entry `promoted`.

Add an optional `"table_id"` to offer one specific free table instead.

```cmd
curl -X POST http://127.0.0.1:5000/api/v1/waitlist/promote -H "Authorization: Bearer %STAFF_TOKEN%" -H "Content-Type: application/json" -d "{\"reservation_date\":\"2027-06-15\",\"slot_id\":3}"
```

```json
{"reservation": {"id": 2, "party_size": 8, "reservation_date": "2027-06-15", "slot_id": 3, "status": "confirmed", "table_id": 6, "table_number": 6, "user_id": 2}, "waitlist_entry": {"created_at": "2026-12-04T18:53:47", "id": 1, "party_size": 8, "position": null, "reservation_date": "2027-06-15", "slot_id": 3, "status": "promoted", "user_id": 2}}
```

Errors:
- `403`: customer account.
- `404`: nobody is waiting, or the slot or table doesn't exist.
- `409`: no free table, none big enough, or the chosen `table_id` is already booked.

**Leave** (owner or staff, `200`). The 8-seat table is now Ben's, so Ann joins the waitlist (entry `2`), then leaves it:

```cmd
curl -X POST http://127.0.0.1:5000/api/v1/waitlist -H "Authorization: Bearer %TOKEN%" -H "Content-Type: application/json" -d "{\"reservation_date\":\"2027-06-15\",\"slot_id\":3,\"party_size\":8}"
curl -X DELETE http://127.0.0.1:5000/api/v1/waitlist/2 -H "Authorization: Bearer %TOKEN%"
```

```json
{"created_at": "2026-12-04T18:53:47", "id": 2, "party_size": 8, "position": null, "reservation_date": "2027-06-15", "slot_id": 3, "status": "removed", "user_id": 1}
```

Errors: `403` for another customer's entry, `404` for an unknown id, and `409` if the entry was already removed or promoted.

### Log out

**Log out** (`204` with no body). The token is saved in `revoked_tokens` and stops working, even after a restart:

```cmd
curl -X POST http://127.0.0.1:5000/api/v1/auth/logout -H "Authorization: Bearer %TOKEN%"
curl http://127.0.0.1:5000/api/v1/auth/me -H "Authorization: Bearer %TOKEN%"
```

The second request returns `401`:

```json
{"error": {"code": "unauthorized", "message": "Invalid or logged-out session"}}
```

## 9. Run the tests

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

**Test suites:**
- `tests/test_tables.py`: tables CRUD, pagination and staff-only access, using a mocked database.
- `tests/test_reservations.py`: create, list, read, change and cancel; double booking, including simultaneous bookings; past dates; ownership and staff rules.
- `tests/test_waitlist.py`: join, list, leave and promote; queue order and positions; pagination and filters; duplicate prevention, including simultaneous joins; and customer/staff/owner permissions.

## Design and consistency rules

- **One restaurant**, with fixed, non-overlapping time slots; customers choose a specific available table.
- **Passwords** are stored as salted hashes (Werkzeug). Registration always creates customers; staff accounts are set by an administrator. Roles are checked against the database on every request, so a role change takes effect immediately.
- **Logout** stores the token's id in `revoked_tokens`, and every protected route rejects revoked tokens.
- **Confirmed bookings** for a given table, date and slot cannot overlap. The schema has a generated active-booking column with a unique constraint; cancelled reservations stay in history and free their slot.
- **Waitlist:** each date and slot's queue is ordered oldest first (by `created_at`, then `id`). Each customer can have one `waiting` entry per date and slot. A join locks the customer's `users` row before checking for an existing entry, so simultaneous joins can't create duplicates. Staff promote entries with `POST /api/v1/waitlist/promote`.
- No website, payments, notifications, multi-restaurant setup, Redis, Docker or microservices are included.

## Repository layout

```text
app/
  __init__.py        # Flask app factory
  auth.py            # Register, login, logout and current user
  db.py              # Shared MySQL connection
  errors.py          # Shared JSON error format and handlers
  tables.py          # Restaurant table endpoints
  reservations.py    # Booking endpoints
  waitlist.py        # Waitlist endpoints
database/
  schema.sql         # MySQL schema
  seed.sql           # Sample tables and time slots
tests/
  conftest.py        # Shared test database setup and fixtures
  test_*.py          # One test module per feature
pytest.ini           # pytest settings
requirements.txt     # Python dependencies
.env.example         # Safe configuration template
README.md            # Setup and API documentation
```

## Team responsibilities

| Member | Workstream |
|---|---|
| Arman Madatyan | Authentication, JWT login and logout, role/ownership authorization |
| Kurtis Volker | MySQL schema and seed data, connection helper, tables CRUD, pagination and tests |
| Emily Bongiorno | Reservations CRUD, availability, transactions and conflict tests |
| Madhavan Iyer | Waitlist, shared pytest setup and integration, README |

All team members contribute to the report, scaling analysis, testing, Git history and presentation.
