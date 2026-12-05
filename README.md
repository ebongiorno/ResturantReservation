# Restaurant Reservation & Waitlist API

**CPSC 449 — Web Back-End Engineering · Fall 2026**

A Flask + MySQL REST API for **one restaurant**. Customers can register, sign in, browse restaurant tables, make/change/cancel reservations, and join a waitlist when no suitable table is available. Staff can manage tables, inspect reservations and the waitlist, and promote waiting customers. This is a backend-only project; use curl or Postman rather than a website.

Repository: https://github.com/ebongiorno/ResturantReservation

## Requirements

- Python **3.12+** (check with `python --version` after activating the virtual environment)
- MySQL Server **8.0+**, running locally (default port 3306)
- Git, and the MySQL command-line client (`mysql`) on your PATH
- Python packages from `requirements.txt`: Flask, Flask-JWT-Extended, mysql-connector-python, python-dotenv, pytest, tzdata

## 1. Clone and install (Windows CMD)

```cmd
git clone https://github.com/ebongiorno/ResturantReservation.git
cd ResturantReservation
py -m venv .venv
.venv\Scripts\activate
python --version
python -m pip install -r requirements.txt
```

If your default Python is older than 3.12, install a supported version and use the matching launcher when creating the virtual environment (for example `py -3.14 -m venv .venv`). In PowerShell, activate with `.\.venv\Scripts\Activate.ps1` instead.

If the repository is already cloned, fetch changes on the appropriate branch; on `main`, use `git pull origin main` after saving your local work.

## 2. Configure local secrets

```cmd
copy .env.example .env
```

Edit `.env` to match your local MySQL installation:

```dotenv
DB_HOST=localhost
DB_PORT=3306
DB_USER=root
DB_PASSWORD=your_local_mysql_password
DB_NAME=restaurant_db
JWT_SECRET_KEY=replace_with_a_long_random_secret
```

Generate a suitable signing secret locally:

```cmd
python -c "import secrets; print(secrets.token_hex(32))"
```

Copy the generated value into `.env`. **Never commit `.env`, credentials, access tokens, or database exports containing real account details.** A dedicated non-root MySQL account is preferable outside local development.

## 3. Create and seed MySQL

Start MySQL first. On Windows, if the service is named `MySQL80`, run `net start MySQL80` from an **administrator** CMD window; otherwise start the service by its installed name.

From the repository root:

```cmd
mysql -u root -p -e "SOURCE database/schema.sql"
mysql -u root -p -e "SOURCE database/seed.sql"
```

Enter the password when prompted. The schema creates `restaurant_db` with **six tables**: `users`, `restaurant_tables`, `time_slots`, `reservations`, `waitlist_entries`, and `revoked_tokens`. Seeding inserts six physical tables (capacities 2, 2, 4, 4, 6, 8) and three fixed time slots (17:00, 18:30, 20:00). Run the seed script only once on a fresh database to avoid duplicate-key errors.

To inspect several queries without re-entering the password, open one interactive session:

```cmd
mysql -u root -p
```

Then:

```sql
USE restaurant_db;
SHOW TABLES;
SELECT * FROM restaurant_tables;
SELECT * FROM time_slots;
```

**Existing databases:** Pulling a changed schema file does *not* alter an already-created MySQL database. In particular, the logout feature requires `revoked_tokens`. If your database predates its addition, create it once:

```sql
USE restaurant_db;
CREATE TABLE IF NOT EXISTS revoked_tokens (
    token_id CHAR(36) PRIMARY KEY,
    expires_at BIGINT UNSIGNED NOT NULL,
    INDEX idx_revoked_token_expiry (expires_at)
);
```

Do not rerun the full `schema.sql` blindly on an existing database: most CREATE TABLE statements are not idempotent.

## 4. Start the application

With `.venv` activated, from the repository root:

```cmd
python -c "from app.db import get_db; db = get_db(); print('Connected to:', db.database); db.close()"
python -m flask --app app:create_app run --debug
```

The development API listens at **http://127.0.0.1:5000**. Keep this CMD window open, then use a **second** CMD window for requests. The application factory in `app/__init__.py` configures JWT authentication, shared error handling, and the authentication, tables, reservations, and waitlist Blueprints. The `app/db.py` helper connects to MySQL using `.env` settings. The Flask debug server is for local development, not production.

## 5. API summary

All endpoints use `/api/v1` and JSON; protected routes require `Authorization: Bearer <TOKEN>`.

| Method | Endpoint | Access | Behavior |
|---|---|---|---|
| POST | `/api/v1/auth/register` | Public | Create a customer account (201) |
| POST | `/api/v1/auth/login` | Public | Verify credentials; return JWT (200) |
| GET | `/api/v1/auth/me` | Logged in | Return current account (200) |
| POST | `/api/v1/auth/logout` | Logged in | Revoke current JWT (204) |
| GET | `/api/v1/tables` | Public | Paginated table list (200) |
| GET | `/api/v1/tables/{id}` | Public | Retrieve one table (200) |
| POST | `/api/v1/tables` | Staff | Create a table (201) |
| PUT | `/api/v1/tables/{id}` | Staff | Replace table number and capacity (200) |
| DELETE | `/api/v1/tables/{id}` | Staff | **Deactivate** table, preserving the row (204) |
| GET | `/api/v1/reservations` | Logged in | Customer's permitted reservations / all for staff; paginated (200) |
| GET | `/api/v1/reservations/{id}` | Owner / staff | Retrieve one reservation (200) |
| POST | `/api/v1/reservations` | Customer | Confirm a booking (201) |
| PATCH | `/api/v1/reservations/{id}` | Owner / staff | **Partially update** a booking (200) |
| DELETE | `/api/v1/reservations/{id}` | Owner / staff | **Cancel** booking, retaining history (200) |
| POST | `/api/v1/waitlist` | Customer | Join when no fitting active table is free (201) |
| GET | `/api/v1/waitlist` | Staff | Paginated/filterable queue (200) |
| DELETE | `/api/v1/waitlist/{id}` | Owner / staff | Mark waitlist entry removed (200) |
| POST | `/api/v1/waitlist/promote` | Staff | Convert eligible waitlist entry to confirmed booking (201) |

**Important:** Reservation modifications use **PATCH**, not PUT. Unlike table DELETE (204), reservation cancellation returns 200 and updates the status to `cancelled`.

### Error and consistency rules

- Invalid data returns **400**, missing/invalid/revoked credentials **401**, insufficient permission **403**, nonexistent resources **404**, and conflicts such as duplicate table numbers or already-booked slots **409**.
- Reservation and waitlist handlers use a structured error body, e.g. `{"error":{"code":"conflict","message":"Table already reserved"}}`; some table-handler validation/role errors currently use the shorter `{"error":"..."}` form. Do not assume every error response has identical JSON structure.
- Customers may manage only their own records; staff can manage restaurant resources. Public registration always creates a **customer**, never a staff account. For local demos, an administrator can change an existing user role directly in MySQL.
- Table capacity and party size must be positive; reservation code checks that the chosen table is active, is large enough, and is unbooked for the requested date and slot.
- The `reservations` table uses a generated `active_table_id` and a composite UNIQUE constraint on (`active_table_id`, `reservation_date`, `slot_id`). Confirmed reservations cannot double-book the same table/slot; cancelled records remain but release the booking.
- Waitlist entries use FIFO ordering by (`created_at`, `id`). Staff promotion confirms a booking and marks the entry `promoted` in one transaction.
- `revoked_tokens` stores logged-out JWT IDs and their expiry times, so reusing a logged-out token fails authorization.

## 6. Example API requests (Windows CMD)

All commands below assume Flask is running in a different terminal. Use **future dates**, active tables, and real IDs from your database. The `set` commands use CMD syntax (not PowerShell). These examples use `curl.exe` to avoid aliases in some shells.

### Authentication: register, login, account, logout

```cmd
curl.exe -i -X POST http://127.0.0.1:5000/api/v1/auth/register -H "Content-Type: application/json" -d "{\"name\":\"Example Customer\",\"email\":\"example.customer@example.com\",\"password\":\"DemoPass123!\"}"
```

Public registration creates only customer accounts. To log in and **automatically capture the JWT** in CMD (without printing it in screenshots):

```cmd
for /f "delims=" %i in ('curl.exe -s -X POST http://127.0.0.1:5000/api/v1/auth/login -H "Content-Type: application/json" -d "{\"email\":\"example.customer@example.com\",\"password\":\"DemoPass123!\"}" ^| python -c "import sys,json; print(json.load(sys.stdin)['access_token'])"') do @set "TOKEN=%i"
```

Alternatively, run login alone, copy its `access_token`, and use `set "TOKEN=PASTE_TOKEN_HERE"`. (Inside a `.bat` script, replace `%i` with `%%i`.)

```cmd
curl.exe -i http://127.0.0.1:5000/api/v1/auth/me -H "Authorization: Bearer %TOKEN%"
```

**Logout (run this last when finished with the customer token):**

```cmd
curl.exe -i -X POST http://127.0.0.1:5000/api/v1/auth/logout -H "Authorization: Bearer %TOKEN%"
```

Reusing that token with `/api/v1/auth/me` should now return **401**.

### Staff account for testing

Register a second account through `/api/v1/auth/register` with `email=example.staff@example.com`, then from a local MySQL admin session:

```sql
USE restaurant_db;
UPDATE users SET role = 'staff' WHERE email = 'example.staff@example.com';
```

Log in with that account via `/api/v1/auth/login`, copy its returned token, and set `STAFF_TOKEN` in CMD:

```cmd
set "STAFF_TOKEN=PASTE_STAFF_ACCESS_TOKEN_HERE"
```

Do not expose this administrative promotion as a public endpoint. The following requests use `%TOKEN%` for a customer and `%STAFF_TOKEN%` for staff.

### Tables: GET, POST, PUT, DELETE

```cmd
curl.exe -i "http://127.0.0.1:5000/api/v1/tables?page=1&per_page=3"
curl.exe -i http://127.0.0.1:5000/api/v1/tables/3
curl.exe -i -X POST http://127.0.0.1:5000/api/v1/tables -H "Authorization: Bearer %STAFF_TOKEN%" -H "Content-Type: application/json" -d "{\"table_number\":90,\"capacity\":4}"
```

Use the **ID returned by POST**, not the table number. Assuming the new row's ID is `7` (replace if different):

```cmd
curl.exe -i -X PUT http://127.0.0.1:5000/api/v1/tables/7 -H "Authorization: Bearer %STAFF_TOKEN%" -H "Content-Type: application/json" -d "{\"table_number\":90,\"capacity\":6}"
curl.exe -i -X DELETE http://127.0.0.1:5000/api/v1/tables/7 -H "Authorization: Bearer %STAFF_TOKEN%"
```

To verify role restrictions, try the POST command with `%TOKEN%` (customer) instead: expected **403 Forbidden**.

### Reservations: GET, POST, PATCH, DELETE

Choose a future date that is not already reserved. These examples use `2027-03-20`, table ID 3, slot ID 1; change the date/IDs if needed.

```cmd
curl.exe -i -X POST http://127.0.0.1:5000/api/v1/reservations -H "Authorization: Bearer %TOKEN%" -H "Content-Type: application/json" -d "{\"table_id\":3,\"slot_id\":1,\"reservation_date\":\"2027-03-20\",\"party_size\":2}"
curl.exe -i "http://127.0.0.1:5000/api/v1/reservations?page=1&per_page=10" -H "Authorization: Bearer %TOKEN%"
```

Set `RES_ID` to the `id` returned by the successful POST, then:

```cmd
set "RES_ID=PASTE_RETURNED_RESERVATION_ID"
curl.exe -i http://127.0.0.1:5000/api/v1/reservations/%RES_ID% -H "Authorization: Bearer %TOKEN%"
curl.exe -i -X PATCH http://127.0.0.1:5000/api/v1/reservations/%RES_ID% -H "Authorization: Bearer %TOKEN%" -H "Content-Type: application/json" -d "{\"party_size\":3}"
curl.exe -i -X DELETE http://127.0.0.1:5000/api/v1/reservations/%RES_ID% -H "Authorization: Bearer %TOKEN%"
```

For a **409 double-booking example**, have a *different* customer attempt to POST the same table/date/slot **before** the first reservation is cancelled. The first confirmed reservation should return 201, and the conflicting request should return 409.

### Waitlist: POST, GET, DELETE, promote

Waitlist requests need a date/slot with **no active table large enough** for the requested party. With the original seed data, an 8-person booking occupies the only 8-seat table; while it is confirmed, another 8-person request can join the waitlist for that same date/slot.

```cmd
curl.exe -i -X POST http://127.0.0.1:5000/api/v1/waitlist -H "Authorization: Bearer %TOKEN%" -H "Content-Type: application/json" -d "{\"reservation_date\":\"2027-04-20\",\"slot_id\":1,\"party_size\":8}"
curl.exe -i "http://127.0.0.1:5000/api/v1/waitlist?date=2027-04-20&slot_id=1&status=waiting&page=1&per_page=10" -H "Authorization: Bearer %STAFF_TOKEN%"
```

To **leave** the queue, set `WAIT_ID` to an ID returned by POST (this removes that entry, so use a separate waiting entry if you also want to demo promotion):

```cmd
set "WAIT_ID=PASTE_WAITLIST_ENTRY_ID"
curl.exe -i -X DELETE http://127.0.0.1:5000/api/v1/waitlist/%WAIT_ID% -H "Authorization: Bearer %TOKEN%"
```

For **promotion**, keep a waiting entry and cancel the existing reservation to free a fitting table, then have staff run:

```cmd
curl.exe -i -X POST http://127.0.0.1:5000/api/v1/waitlist/promote -H "Authorization: Bearer %STAFF_TOKEN%" -H "Content-Type: application/json" -d "{\"reservation_date\":\"2027-04-20\",\"slot_id\":1,\"table_id\":6}"
```

Expected promotion response: **201 Created**, containing `reservation.status = "confirmed"` and `waitlist_entry.status = "promoted"`. An unavailable table produces 409, and no eligible waiting entry can produce 404.

## 7. Automated tests

With MySQL running and `.env` configured:

```cmd
python -m pytest
```

The team ran the full suite successfully: **126 passed** (December 2026 rehearsal). Individual modules can be tested, for example:

```cmd
python -m pytest tests/test_tables.py -v
```

`tests/conftest.py` builds and uses a **separate `restaurant_test_db`**, recreating it for test sessions rather than modifying `restaurant_db`. The configured MySQL user must have permission to create/drop test databases. Some table-route tests mock database operations; reservation/waitlist tests use the isolated test configuration. Test results are not a substitute for manually validating auth and booking behavior against the development database.

## 8. Project structure

```text
app/
  __init__.py       Flask application factory / Blueprint registration
  auth.py           Registration, login, account, logout and JWT checks
  db.py             MySQL connection helper
  errors.py         Shared error handlers
  tables.py         Restaurant table CRUD and pagination
  reservations.py   Reservation CRUD and conflict protection
  waitlist.py       Waitlist queue and promotion

database/
  schema.sql        Six database tables and integrity constraints
  seed.sql          Six sample restaurant tables and three time slots

tests/
  conftest.py       Shared fixtures and isolated test database
  test_tables.py    Table endpoint tests
  test_reservations.py  Reservation tests
  test_waitlist.py  Waitlist tests

pytest.ini
requirements.txt
.env.example
README.md
```

## 9. Implementation notes and scope

The project intentionally uses one restaurant, fixed time slots, two roles (`customer` and `staff`), and a staff-managed waitlist. It has no frontend, payment handling, email notifications, or automatic waitlist promotion. The main scaling decision is to use database indexes now and consider caching, connection pooling, or load balancing only if traffic justifies their complexity.

For the class presentation, show a successful authenticated request, staff-only authorization (403), duplicate-booking protection (409), and waitlist promotion (201). Never display actual JWTs or `.env` secrets in slides or recordings.
