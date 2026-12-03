
import re
from datetime import date
from datetime import datetime
from zoneinfo import ZoneInfo

from mysql.connector import Error, IntegrityError, errorcode
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from .db import get_db

# Blueprint for reservation-related endpoints
reservations_bp = Blueprint(
    "reservations",
    __name__,
    url_prefix="/api/v1/reservations"
)

# Consistent JSON error responses
def error(message, status):
    return jsonify({
        "error": {
            "code": {
                400: "invalid_input",
                401: "unauthorized",
                403: "forbidden",
                404: "not_found",
                409: "conflict",
                500: "database_error"
            }[status],
            "message": message
        }
    }), status

def valid_positive_integer(value):
    return type(value) is int and value > 0


# GET /api/v1/reservations
@reservations_bp.get("")
@jwt_required()
def get_reservations():

    user_id = int(get_jwt_identity())

    # Check pagination parameters
    try:
        page = int(request.args.get("page", 1))
        per_page = int(request.args.get("per_page", 10))
    except (ValueError, TypeError):
        return error("Invalid pagination parameters", 400)

    if page < 1 or not 1 <= per_page <= 100:
        return error("Invalid pagination parameters", 400)

    offset = (page - 1) * per_page

    conn = None
    cursor = None

    try:
        conn = get_db()
        cursor = conn.cursor(dictionary=True)

        # 1. Find the logged-in user's role
        cursor.execute(
            "SELECT role FROM users WHERE id = %s",
            (user_id,)
        )
        user = cursor.fetchone()

        if user is None:
            return error("User not found", 401)

        # 2. Staff can see all reservations
        if user["role"] == "staff":
            cursor.execute(
                """
                SELECT id, user_id, table_id, slot_id,
                       reservation_date, party_size, status
                FROM reservations
                ORDER BY reservation_date DESC, id DESC
                LIMIT %s OFFSET %s
                """,
                (per_page, offset)
            )

        # 3. Customers can only see their own
        else:
            cursor.execute(
                """
                SELECT id, user_id, table_id, slot_id,
                       reservation_date, party_size, status
                FROM reservations
                WHERE user_id = %s
                    AND status = 'confirmed'
                    AND reservation_date >= CURDATE()
                ORDER BY reservation_date DESC, id DESC
                LIMIT %s OFFSET %s
                """,
                (user_id, per_page, offset)
            )

        reservations = cursor.fetchall()

        # 4. Format dates as YYYY-MM-DD
        for reservation in reservations:
            reservation["reservation_date"] = (
                reservation["reservation_date"].isoformat()
            )

        return jsonify({
            "reservations": reservations,
            "page": page,
            "per_page": per_page
        }), 200

    except Error:
        current_app.logger.exception("Error retrieving reservations")
        return error("Database error", 500)

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

# GET /api/v1/reservations/<id>
@reservations_bp.get("/<int:reservation_id>")
@jwt_required()
def get_reservation(reservation_id):

    user_id = int(get_jwt_identity())

    conn = None
    cursor = None

    try:
        conn = get_db()
        cursor = conn.cursor(dictionary=True)

        # 1. Find the logged-in user's role
        cursor.execute(
            "SELECT role FROM users WHERE id = %s",
            (user_id,)
        )
        user = cursor.fetchone()

        if user is None:
            return error("User not found", 401)

        # 2. Find the requested reservation
        cursor.execute(
            """
            SELECT id, user_id, table_id, slot_id,
                   reservation_date, party_size, status
            FROM reservations
            WHERE id = %s
            """,
            (reservation_id,)
        )
        reservation = cursor.fetchone()

        if reservation is None:
            return error("Reservation not found", 404)

        # 3. Check reservation ownership
        if user["role"] != "staff" and reservation["user_id"] != user_id:
            return error("You cannot view this reservation", 403)

        # 4. Format the date
        reservation["reservation_date"] = (
            reservation["reservation_date"].isoformat()
        )

        return jsonify(reservation), 200

    except Error:
        current_app.logger.exception("Error retrieving reservation")
        return error("Database error", 500)

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


# POST /api/v1/reservations
@reservations_bp.post("")
@jwt_required()
def create_reservation():

    # 1. Check the request data
    data = request.get_json(silent=True)
    required = ["table_id", "slot_id", "reservation_date", "party_size"]

    if not isinstance(data, dict) or any(k not in data for k in required):
        return error("Missing or invalid JSON fields", 400)

    for field in ["table_id", "slot_id", "party_size"]:
        if type(data[field]) is not int or data[field] <= 0:
            return error(f"Invalid {field}", 400)

    try:
        booking_date = date.fromisoformat(data["reservation_date"])
        if booking_date.isoformat() != data["reservation_date"]:
            return error("Use YYYY-MM-DD for the date", 400)
        if booking_date < date.today():
            return error("Cannot book a past date", 400)
    except (ValueError, TypeError):
        return error("Invalid reservation date", 400)

    # 2. Get the logged-in customer
    try:
        user_id = int(get_jwt_identity())
    except (ValueError, TypeError):
        return error("Invalid user identity", 401)

    conn = None
    cursor = None

    try:
        conn = get_db()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        # 3. Verify user is a customer
        cursor.execute(
            "SELECT role FROM users WHERE id = %s",
            (user_id,)
        )
        user = cursor.fetchone()

        if user is None:
            return error("User not found", 401)
        if user["role"] != "customer":
            return error("Only customers can book tables", 403)

        # 4. Check table and party size
        cursor.execute(
            """
            SELECT capacity, is_active
            FROM restaurant_tables
            WHERE id = %s
            FOR UPDATE
            """,
            (data["table_id"],)
        )
        table = cursor.fetchone()

        if table is None:
            return error("Table not found", 404)
        if not table["is_active"]:
            return error("Table is inactive", 400)
        if data["party_size"] > table["capacity"]:
            return error("Party exceeds table capacity", 400)

        # 5. Check the time slot
        cursor.execute(
            "SELECT id FROM time_slots WHERE id = %s",
            (data["slot_id"],)
        )
        if cursor.fetchone() is None:
            return error("Time slot not found", 404)

        # 6. Create the reservation
        cursor.execute(
            """
            INSERT INTO reservations
            (user_id, table_id, slot_id,
             reservation_date, party_size, status)
            VALUES (%s, %s, %s, %s, %s, 'confirmed')
            """,
            (
                user_id,
                data["table_id"],
                data["slot_id"],
                booking_date,
                data["party_size"]
            )
        )

        reservation_id = cursor.lastrowid
        conn.commit()

        # 7. Return confirmation
        return jsonify({
            "id": reservation_id,
            "user_id": user_id,
            "table_id": data["table_id"],
            "slot_id": data["slot_id"],
            "reservation_date": booking_date.isoformat(),
            "party_size": data["party_size"],
            "status": "confirmed"
        }), 201

    except IntegrityError as exc:
        if exc.errno == errorcode.ER_DUP_ENTRY:
            return error("Table already reserved", 409)
        current_app.logger.exception("Reservation integrity error")
        return error("Could not create reservation", 500)

    except Error:
        current_app.logger.exception("Reservation database error")
        return error("Database error", 500)

    finally:
        # Roll back unfinished work and close the connection
        if conn is not None:
            if conn.in_transaction:
                conn.rollback()
            if cursor is not None:
                cursor.close()
            conn.close()


# DELETE /api/v1/reservations/<id>
@reservations_bp.delete("/<int:reservation_id>")
@jwt_required()
def cancel_reservation(reservation_id):

    user_id = int(get_jwt_identity())

    conn = None
    cursor = None

    try:
        conn = get_db()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        # 1. Check the logged-in user's role
        cursor.execute(
            "SELECT role FROM users WHERE id = %s",
            (user_id,)
        )
        user = cursor.fetchone()

        if user is None:
            return error("User not found", 401)

        if user["role"] not in ("customer", "staff"):
            return error("Not allowed to cancel reservations", 403)

        # 2. Find the reservation
        cursor.execute(
            """
            SELECT r.user_id, r.status,
                TIMESTAMP(r.reservation_date, t.end_time) AS ends_at
            FROM reservations r
            JOIN time_slots t ON r.slot_id = t.id
            WHERE r.id = %s
            FOR UPDATE
            """,
            (reservation_id,)
        )
        reservation = cursor.fetchone()

        if reservation is None:
            return error("Reservation not found", 404)

        # 3. Check ownership
        if user["role"] != "staff" and reservation["user_id"] != user_id:
            return error("You cannot cancel this reservation", 403)

        # 4. Check if already cancelled
        if reservation["status"] == "cancelled":
            return error("Reservation already cancelled", 409)
        
        # Prevent cancellation after the reservation ends
        now = datetime.now(
            ZoneInfo("America/Los_Angeles")
        ).replace(tzinfo=None)

        if reservation["ends_at"] <= now:
            return error("Cannot cancel a past reservation", 409)


        

        # 5. Cancel the reservation
        cursor.execute(
            """
            UPDATE reservations
            SET status = 'cancelled'
            WHERE id = %s
            """,
            (reservation_id,)
        )

        conn.commit()

        # 6. Return confirmation
        return jsonify({
            "id": reservation_id,
            "status": "cancelled",
            "message": "Reservation cancelled successfully"
        }), 200

    except Error:
        current_app.logger.exception("Error cancelling reservation")
        return error("Database error", 500)

    finally:
        if conn is not None:
            if conn.in_transaction:
                conn.rollback()
            if cursor is not None:
                cursor.close()
            conn.close()

# PATCH /api/v1/reservations/<id>
@reservations_bp.patch("/<int:reservation_id>")
@jwt_required()
def update_reservation(reservation_id):

    data = request.get_json(silent=True)
    allowed = {"table_id", "slot_id", "reservation_date", "party_size"}

    # 1. Validate the request body
    if not isinstance(data, dict) or not data:
        return error("Provide at least one field to update", 400)

    if any(field not in allowed for field in data):
        return error("Invalid field in request", 400)

    user_id = int(get_jwt_identity())
    conn = None
    cursor = None

    try:
        conn = get_db()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        # 2. Get the user's role
        cursor.execute(
            "SELECT role FROM users WHERE id = %s",
            (user_id,)
        )
        user = cursor.fetchone()

        if user is None:
            return error("User not found", 401)

        if user["role"] not in ("customer", "staff"):
            return error("Not allowed to update reservations", 403)

        # 3. Find and lock the reservation
        cursor.execute(
            """
            SELECT user_id, table_id, slot_id,
                   reservation_date, party_size, status
            FROM reservations
            WHERE id = %s
            FOR UPDATE
            """,
            (reservation_id,)
        )
        reservation = cursor.fetchone()

        if reservation is None:
            return error("Reservation not found", 404)

        # 4. Check ownership
        if user["role"] != "staff" and reservation["user_id"] != user_id:
            return error("You cannot update this reservation", 403)

        if reservation["status"] == "cancelled":
            return error("Cannot update a cancelled reservation", 409)

        # Check whether the original reservation has already ended
        cursor.execute(
            """
            SELECT TIMESTAMP(%s, end_time) AS ends_at
            FROM time_slots
            WHERE id = %s
            """,
            (reservation["reservation_date"], reservation["slot_id"])
        )

        original_slot = cursor.fetchone()

        now = datetime.now(
            ZoneInfo("America/Los_Angeles")
        ).replace(tzinfo=None)

        if original_slot["ends_at"] <= now:
            return error("Cannot update a past reservation", 409)

        # 5. Use new values or keep the existing ones
        table_id = data.get("table_id", reservation["table_id"])
        slot_id = data.get("slot_id", reservation["slot_id"])
        party_size = data.get("party_size", reservation["party_size"])
        date_value = data.get(
            "reservation_date",
            reservation["reservation_date"].isoformat()
        )

        # 6. Validate numbers
        if any(
            type(value) is not int or value <= 0
            for value in (table_id, slot_id, party_size)
        ):
            return error("IDs and party size must be positive integers", 400)

        # 7. Validate the date
        if type(date_value) is not str:
            return error("Invalid reservation date", 400)

        try:
            booking_date = date.fromisoformat(date_value)
        except ValueError:
            return error("Invalid reservation date", 400)

        if booking_date.isoformat() != date_value:
            return error("Use YYYY-MM-DD date format", 400)

        now = datetime.now(ZoneInfo("America/Los_Angeles"))

        if booking_date < now.date():
            return error("Cannot update a past reservation", 409)

        # 8. Check table capacity and availability
        cursor.execute(
            """
            SELECT capacity, is_active
            FROM restaurant_tables
            WHERE id = %s
            FOR UPDATE
            """,
            (table_id,)
        )
        table = cursor.fetchone()

        if table is None:
            return error("Table not found", 404)

        if not table["is_active"]:
            return error("Table is inactive", 400)

        if party_size > table["capacity"]:
            return error("Party size exceeds table capacity", 400)

        # 9. Check time slot and whether it has passed
        cursor.execute(
            """
            SELECT TIMESTAMP(%s, end_time) AS ends_at
            FROM time_slots
            WHERE id = %s
            """,
            (date_value, slot_id)
        )
        slot = cursor.fetchone()

        if slot is None:
            return error("Time slot not found", 404)

        if slot["ends_at"] <= now.replace(tzinfo=None):
            return error("Cannot update a past reservation", 409)

        # 10. Update the reservation
        cursor.execute(
            """
            UPDATE reservations
            SET table_id = %s,
                slot_id = %s,
                reservation_date = %s,
                party_size = %s
            WHERE id = %s
            """,
            (table_id, slot_id, date_value, party_size, reservation_id)
        )

        conn.commit()

        return jsonify({
            "id": reservation_id,
            "user_id": reservation["user_id"],
            "table_id": table_id,
            "slot_id": slot_id,
            "reservation_date": date_value,
            "party_size": party_size,
            "status": "confirmed"
        }), 200

    except IntegrityError as exc:
        if exc.errno == errorcode.ER_DUP_ENTRY:
            return error("Table already reserved for this time slot", 409)

        current_app.logger.exception("Error updating reservation")
        return error("Database error", 500)

    except Error:
        current_app.logger.exception("Error updating reservation")
        return error("Database error", 500)

    finally:
        if conn is not None:
            if conn.in_transaction:
                conn.rollback()
            if cursor is not None:
                cursor.close()
            conn.close()
