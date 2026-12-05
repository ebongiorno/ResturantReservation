import os
import uuid
from datetime import date, timedelta
from pathlib import Path

import mysql.connector
import pytest
from flask_jwt_extended import create_access_token, decode_token
from werkzeug.security import generate_password_hash

from app import create_app
from app.db import get_db


TEST_DB = "restaurant_test_db"


@pytest.fixture
def app(monkeypatch):
    # Use the test database, not the normal database
    monkeypatch.setenv("DB_NAME", TEST_DB)
    monkeypatch.setenv("JWT_SECRET_KEY", "restaurant-api-testing-secret-key-2026-at-least-32-bytes")

    app = create_app()
    app.config["TESTING"] = True

    return app

@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def token(app):
    conn = get_db()

    # Safety check before writing anything
    if conn.database != TEST_DB:
        conn.close()
        raise RuntimeError("Not connected to test database!")

    cursor = conn.cursor()
    user_id = None

    try:
        # Create a customer with a unique email
        email = f"test-{uuid.uuid4().hex}@example.invalid"

        cursor.execute(
            """
            INSERT INTO users
                (name, email, password_hash, role)
            VALUES (%s, %s, %s, 'customer')
            """,
            (
                "Test Customer",
                email,
                generate_password_hash("test-password")
            )
        )

        user_id = cursor.lastrowid
        conn.commit()

        # Generate a JWT for this customer
        with app.app_context():
            jwt = create_access_token(identity=str(user_id))

        yield jwt

    finally:
        # Clean up records created by this customer
        if user_id is not None:
            cursor.execute(
                "DELETE FROM reservations WHERE user_id = %s",
                (user_id,)
            )
            cursor.execute(
                "DELETE FROM waitlist_entries WHERE user_id = %s",
                (user_id,)
            )
            cursor.execute(
                "DELETE FROM users WHERE id = %s",
                (user_id,)
            )
            conn.commit()

        cursor.close()
        conn.close()

@pytest.fixture
def auth_headers(token):
    return {
        "Authorization": f"Bearer {token}"
    }

@pytest.fixture
def reservation_data():
    return {
        "table_id": 3,
        "slot_id": 2,
        "reservation_date": (
            date.today() + timedelta(days=30)
        ).isoformat(),
        "party_size": 4
    }


@pytest.fixture
def staff_headers(app, token):
    # Get the user ID from our test JWT
    with app.app_context():
        user_id = decode_token(token)["sub"]

    conn = get_db()

    if conn.database != TEST_DB:
        conn.close()
        raise RuntimeError("Not connected to test database!")

    cursor = conn.cursor()

    try:
        # Change our temporary customer into a staff user
        cursor.execute(
            "UPDATE users SET role = 'staff' WHERE id = %s",
            (user_id,)
        )
        conn.commit()
    finally:
        cursor.close()
        conn.close()

    return {"Authorization": f"Bearer {token}"}


# Create a second customer for ownership tests
@pytest.fixture
def other_customer_headers(app):
    conn = get_db()

    if conn.database != TEST_DB:
        conn.close()
        raise RuntimeError("Not connected to test database!")

    cursor = conn.cursor()
    user_id = None

    try:
        email = f"other-{uuid.uuid4().hex}@example.invalid"

        cursor.execute(
            """
            INSERT INTO users
                (name, email, password_hash, role)
            VALUES (%s, %s, %s, 'customer')
            """,
            (
                "Other Customer",
                email,
                generate_password_hash("test-password")
            )
        )

        user_id = cursor.lastrowid
        conn.commit()

        with app.app_context():
            token = create_access_token(identity=str(user_id))

        yield {"Authorization": f"Bearer {token}"}

    finally:
        # Delete records belonging to this customer
        if user_id is not None:
            cursor.execute(
                "DELETE FROM reservations WHERE user_id = %s",
                (user_id,)
            )
            cursor.execute(
                "DELETE FROM waitlist_entries WHERE user_id = %s",
                (user_id,)
            )
            cursor.execute(
                "DELETE FROM users WHERE id = %s",
                (user_id,)
            )
            conn.commit()

        cursor.close()
        conn.close()


# =========================================
# Shared test database and fixtures
# =========================================
ROOT = Path(__file__).resolve().parent.parent


def _connect(database=None):
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=database
    )


# Split a .sql file into statements
# Skips comments, CREATE DATABASE and USE, since tests always use TEST_DB
def _sql_statements(path):
    lines = [
        line for line in path.read_text(encoding="utf-8").splitlines()
        if not line.strip().startswith(("#", "--"))
    ]

    for statement in "\n".join(lines).split(";"):
        statement = statement.strip()
        if statement and not statement.upper().startswith(
            ("CREATE DATABASE", "USE ")
        ):
            yield statement


# Rebuild the test database from schema.sql and seed.sql once per run,
# so tests work on a new machine and always match the current schema
# The normal database (DB_NAME) is never touched
@pytest.fixture(scope="session", autouse=True)
def _build_test_database():
    if os.getenv("DB_NAME", "restaurant_db") == TEST_DB:
        raise RuntimeError("DB_NAME in .env must not be the test database")

    try:
        conn = _connect()
    except mysql.connector.Error as exc:
        pytest.exit(
            f"Cannot connect to MySQL with the DB_* settings in .env: {exc}",
            returncode=1
        )

    cursor = conn.cursor()
    cursor.execute(f"DROP DATABASE IF EXISTS `{TEST_DB}`")
    cursor.execute(f"CREATE DATABASE `{TEST_DB}`")
    cursor.execute(f"USE `{TEST_DB}`")

    for sql_file in ("schema.sql", "seed.sql"):
        for statement in _sql_statements(ROOT / "database" / sql_file):
            cursor.execute(statement)

    conn.commit()
    cursor.close()
    conn.close()


# Run SQL directly on the test database to set up or check data
class _TestDB:

    def __init__(self):
        self.conn = _connect(TEST_DB)

    # Returns the rows as dictionaries
    def query(self, sql, params=()):
        cursor = self.conn.cursor(dictionary=True)
        cursor.execute(sql, params)
        rows = cursor.fetchall()
        cursor.close()

        # End the read snapshot so later reads see new data
        self.conn.commit()
        return rows

    # Returns the id of the inserted row
    def execute(self, sql, params=()):
        cursor = self.conn.cursor()
        cursor.execute(sql, params)
        self.conn.commit()
        last_id = cursor.lastrowid
        cursor.close()
        return last_id

    def close(self):
        self.conn.close()


@pytest.fixture
def db():
    helper = _TestDB()
    yield helper
    helper.close()


# make_user("customer") or make_user("staff") creates a user and returns
# their id, email, password, role, token and headers
# Their reservations and waitlist entries are deleted after the test
@pytest.fixture
def make_user(app, db):
    created_ids = []

    def _make_user(role="customer", password="test-password"):
        email = f"{role}-{uuid.uuid4().hex}@example.invalid"

        user_id = db.execute(
            """
            INSERT INTO users
                (name, email, password_hash, role)
            VALUES (%s, %s, %s, %s)
            """,
            (
                f"Test {role.title()}",
                email,
                generate_password_hash(password),
                role
            )
        )
        created_ids.append(user_id)

        with app.app_context():
            token = create_access_token(
                identity=str(user_id),
                additional_claims={"role": role}
            )

        return {
            "id": user_id,
            "email": email,
            "password": password,
            "role": role,
            "token": token,
            "headers": {"Authorization": f"Bearer {token}"}
        }

    yield _make_user

    # Delete records belonging to the created users
    for user_id in created_ids:
        db.execute("DELETE FROM reservations WHERE user_id = %s", (user_id,))
        db.execute(
            "DELETE FROM waitlist_entries WHERE user_id = %s",
            (user_id,)
        )
        db.execute("DELETE FROM users WHERE id = %s", (user_id,))


@pytest.fixture
def customer(make_user):
    return make_user("customer")


# A second customer for ownership tests
@pytest.fixture
def other_customer(make_user):
    return make_user("customer")


@pytest.fixture
def staff(make_user):
    return make_user("staff")


# A date one week from today
@pytest.fixture
def future_date():
    return (date.today() + timedelta(days=7)).isoformat()
