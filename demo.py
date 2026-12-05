"""Repeatable, non-destructive live demo for the Restaurant Reservation API.

Run from the project root after starting Flask: python demo.py
Requires the project's existing dependencies and .env database settings.
"""

import argparse
import json
import secrets
import sys
import time
import uuid
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import mysql.connector
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


class DemoError(Exception):
    pass


def api(base, method, path, payload=None, token=None):
    headers = {"Accept": "application/json"}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    if token:
        headers["Authorization"] = "Bearer " + token
    request = Request(base + path, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=15) as response:
            status = response.status
            raw = response.read().decode("utf-8")
    except HTTPError as error:
        status = error.code
        raw = error.read().decode("utf-8")
    except (URLError, TimeoutError) as error:
        raise DemoError(f"Cannot reach Flask at {base}: {error}") from error
    try:
        result = json.loads(raw) if raw.strip() else None
    except json.JSONDecodeError:
        raise DemoError(f"API returned non-JSON HTTP {status}: {raw[:300]}")
    return status, result


def expect(base, method, path, status, payload=None, token=None):
    actual, result = api(base, method, path, payload, token)
    if actual != status:
        raise DemoError(
            f"{method} {path}: expected HTTP {status}, got {actual}: "
            f"{json.dumps(result, ensure_ascii=False)}"
        )
    return result


def db_connection():
    import os

    try:
        return mysql.connector.connect(
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", "3306")),
            user=os.getenv("DB_USER"),
            password=os.getenv("DB_PASSWORD"),
            database=os.getenv("DB_NAME", "restaurant_db"),
        )
    except mysql.connector.Error as error:
        raise DemoError(f"Cannot connect to MySQL using .env: {error}") from error


def prepare_reference_data(db):
    """Seed only empty catalog tables; never truncate or modify existing rows."""
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute("SELECT COUNT(*) AS n FROM restaurant_tables")
        tables_count = cursor.fetchone()["n"]
        cursor.execute("SELECT COUNT(*) AS n FROM time_slots")
        slots_count = cursor.fetchone()["n"]
        if tables_count == 0:
            cursor.executemany(
                "INSERT INTO restaurant_tables (table_number, capacity) VALUES (%s, %s)",
                [(1, 2), (2, 2), (3, 4), (4, 4), (5, 6), (6, 8)],
            )
            print("  Seeded the six example tables (catalog was empty).")
        if slots_count == 0:
            cursor.executemany(
                "INSERT INTO time_slots (start_time, end_time) VALUES (%s, %s)",
                [("17:00:00", "18:30:00"), ("18:30:00", "20:00:00"), ("20:00:00", "21:30:00")],
            )
            print("  Seeded three example time slots (catalog was empty).")
        db.commit()
    except mysql.connector.Error as error:
        db.rollback()
        raise DemoError(f"Unable to seed demo catalog: {error}") from error
    finally:
        cursor.close()


def select_scenario(db):
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT id, table_number, capacity FROM restaurant_tables "
            "WHERE is_active = TRUE ORDER BY capacity DESC, table_number ASC"
        )
        tables = cursor.fetchall()
        if not tables:
            raise DemoError("No active tables. Activate a table before running this demo.")
        largest = tables[0]["capacity"]
        # Filling every table with the maximum capacity is required to
        # enter the waitlist for a party of this size.
        suitable = [t for t in tables if t["capacity"] >= largest]
        cursor.execute("SELECT id FROM time_slots ORDER BY start_time LIMIT 1")
        slot = cursor.fetchone()
        if not slot:
            raise DemoError("No time slots exist; check database/seed.sql.")
        # Find a future date without existing entries; never reset old records.
        start = date.today() + timedelta(days=75 + secrets.randbelow(45))
        chosen = None
        for offset in range(365):
            candidate = start + timedelta(days=offset)
            cursor.execute(
                "SELECT (SELECT COUNT(*) FROM reservations WHERE reservation_date=%s) "
                "+ (SELECT COUNT(*) FROM waitlist_entries WHERE reservation_date=%s) AS n",
                (candidate, candidate),
            )
            if cursor.fetchone()["n"] == 0:
                chosen = candidate.isoformat()
                break
        if not chosen:
            raise DemoError("Unable to find an unused future demo date.")
        return chosen, slot["id"], suitable, largest
    finally:
        cursor.close()


def make_demo_staff(db, email, password):
    """Role can't be assigned by public registration; local DB fixture only."""
    cursor = db.cursor()
    try:
        cursor.execute(
            "INSERT INTO users (name, email, password_hash, role) "
            "VALUES (%s, %s, %s, 'staff')",
            ("Live Demo Staff", email, generate_password_hash(password)),
        )
        db.commit()
    except mysql.connector.Error as error:
        db.rollback()
        raise DemoError(f"Could not create local demo staff user: {error}") from error
    finally:
        cursor.close()


def checkpoint(message, automatic, explanation):
    print("\n" + "=" * 67)
    print(message)
    print("=" * 67)
    print(explanation)
    if not automatic:
        try:
            input("\nPress Enter to send the request...")
        except EOFError:
            pass


def show(status, result):
    print(f"HTTP {status}")
    print(json.dumps(result, indent=2, ensure_ascii=False))


def run(base, automatic):
    print("Restaurant Reservation & Waitlist — LIVE DEMO")
    print("No existing reservations, accounts, or tables will be deleted.")
    expect(base, "GET", "/api/v1/tables?page=1&per_page=1", 200)
    print("  Flask is reachable.")
    print("\nSCENARIO SETUP (performed automatically)")
    print("  The demo creates its own data; existing bookings are left alone.")
    db = db_connection()
    try:
        prepare_reference_data(db)
        demo_date, slot_id, suitable_tables, party_size = select_scenario(db)
        label = uuid.uuid4().hex[:12]
        password = secrets.token_urlsafe(16)
        customer_a_email = f"demo-owner-{label}@example.com"
        customer_b_email = f"demo-waiter-{label}@example.com"
        staff_email = f"demo-staff-{label}@example.com"
        print(f"  1. Select an unused future date ({demo_date}) and time slot #{slot_id}.")
        print(f"     Use a party of {party_size}; matching active table(s): "
              + ", ".join(f"#{t['table_number']} ({t['capacity']} seats)" for t in suitable_tables))
        # Each run uses new accounts. No credentials or JWTs are printed.
        for name, email in [("Live Demo Customer A", customer_a_email),
                            ("Live Demo Customer B", customer_b_email)]:
            expect(base, "POST", "/api/v1/auth/register", 201,
                   {"name": name, "email": email, "password": password})
        make_demo_staff(db, staff_email, password)
        print("  2. Create Customer A (booking owner), Customer B (waiting guest),")
        print("     and a staff account for promotion. All three use fresh demo logins.")
        def login(email):
            return expect(base, "POST", "/api/v1/auth/login", 200,
                          {"email": email, "password": password})["access_token"]
        token_a = login(customer_a_email)
        token_b = login(customer_b_email)
        staff_token = login(staff_email)
        print("  3. Log in all three accounts and obtain new JWTs (not displayed).")

        # Arrange real, confirmed bookings before the talk begins.
        for table in suitable_tables:
            expect(base, "POST", "/api/v1/reservations", 201,
                   {"reservation_date": demo_date, "slot_id": slot_id,
                    "table_id": table["id"], "party_size": party_size}, token_a)
        print("  4. Customer A reserves every table large enough for the party")
        print("     on that date / slot, so Customer B cannot book one directly.")
        # When every suitable table is taken, Customer B may join the queue.
        waiting = expect(base, "POST", "/api/v1/waitlist", 201,
                         {"reservation_date": demo_date, "slot_id": slot_id,
                          "party_size": party_size}, token_b)
        print(f"  5. Customer B joins the waitlist (entry #{waiting['id']}).")
        print("     Setup complete: the demo can now show a 200, 403, 409, and")
        print("     how cancelling Customer A's booking enables staff promotion (201).")
        target = suitable_tables[0]

        checkpoint("1 / 4 — Authenticated customer: GET /api/v1/auth/me", automatic,
                   "Customer A sends GET /api/v1/auth/me using their JWT to view their own account.")
        me = expect(base, "GET", "/api/v1/auth/me", 200, token=token_a)
        show(200, me)

        checkpoint("2 / 4 — Customer denied staff-only table creation", automatic,
                   "Customer A sends POST /api/v1/tables using their JWT to try adding a staff-only table.")
        # No write occurs because the customer lacks the staff role.
        forbidden = expect(base, "POST", "/api/v1/tables", 403,
                           {"table_number": 999999, "capacity": 2}, token_a)
        show(403, forbidden)

        checkpoint("3 / 4 — A second booking conflicts with an existing booking", automatic,
                   "Customer B sends POST /api/v1/reservations to book Customer A's occupied table.")
        conflict = expect(base, "POST", "/api/v1/reservations", 409,
                          {"reservation_date": demo_date, "slot_id": slot_id,
                           "table_id": target["id"], "party_size": party_size}, token_b)
        show(409, conflict)

        checkpoint("4 / 4 — Cancellation frees a table; staff promotes the waitlist", automatic,
                   "Customer A sends DELETE /api/v1/reservations/{id}; staff then sends POST /api/v1/waitlist/promote for Customer B.")
        # Look up owner A's reservation by ID from database to avoid guessing IDs.
        cursor = db.cursor(dictionary=True)
        try:
            cursor.execute(
                "SELECT id FROM reservations WHERE table_id = %s "
                "AND reservation_date = %s AND slot_id = %s "
                "AND status = 'confirmed' ORDER BY id DESC LIMIT 1",
                (target["id"], demo_date, slot_id),
            )
            owner_booking = cursor.fetchone()
        finally:
            cursor.close()
        if not owner_booking:
            raise DemoError("Prepared booking vanished before cancellation.")
        cancelled = expect(base, "DELETE", f"/api/v1/reservations/{owner_booking['id']}",
                           200, token=token_a)
        print("First, customer A cancels the reservation:")
        show(200, cancelled)
        promoted = expect(base, "POST", "/api/v1/waitlist/promote", 201,
                          {"reservation_date": demo_date, "slot_id": slot_id,
                           "table_id": target["id"]}, staff_token)
        print("Then staff promotes the next eligible waiting customer:")
        show(201, promoted)
        assert promoted["reservation"]["status"] == "confirmed"
        assert promoted["waitlist_entry"]["status"] == "promoted"
        print("\nSUCCESS: 200 / 403 / 409 / 201 demonstrated using real API requests.")
        print("Demo data remains in MySQL as historical evidence; next run uses new data.")
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:5000",
                        help="Flask API address (default: http://127.0.0.1:5000)")
    parser.add_argument("--auto", action="store_true",
                        help="Run all four steps without Enter prompts")
    args = parser.parse_args()
    try:
        run(args.base.rstrip("/"), args.auto)
    except (DemoError, mysql.connector.Error, KeyError, AssertionError) as error:
        print("\nDEMO STOPPED:", error, file=sys.stderr)
        print("No database was reset. Fix the error and rerun for a fresh scenario.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
