"""Waitlist endpoints (Teammate 4).

Routes (all under /api/v1/waitlist):
    GET    ""          staff: list entries (FIFO order, paginated, filterable)
    POST   ""          customer: join the waitlist for a date/slot
    DELETE "/<id>"     owner or staff: remove (leave) an entry
    POST   "/promote"  staff: turn the next eligible entry into a reservation

Rules (planning doc section 4, "Basic waitlist"):
    * Entries are first-in, first-out per date/slot: ORDER BY created_at, id.
    * A user may hold only one *waiting* entry per date/slot. The join
      transaction locks the user's row (SELECT ... FOR UPDATE) before checking
      for an existing entry, so simultaneous joins by the same user run one at
      a time and cannot both succeed. No schema change is needed.
    * Removed and promoted entries are kept as history (status changes, the
      row is never deleted).
"""

from datetime import date

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from mysql.connector import Error, IntegrityError, errorcode

from .db import get_db
from .errors import error

waitlist_bp = Blueprint("waitlist", __name__, url_prefix="/api/v1/waitlist")

ENTRY_STATUSES = ("waiting", "promoted", "removed")
MAX_PER_PAGE = 100


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def is_positive_int(value):
    # `type(...) is int` rejects booleans, which are ints in Python.
    return type(value) is int and value > 0


def parse_iso_date(value):
    """Return a date for a strict YYYY-MM-DD string, otherwise None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    # fromisoformat also accepts e.g. "20261120"; insist on YYYY-MM-DD.
    return parsed if parsed.isoformat() == value else None


def validate_date_and_slot(data):
    """Validate reservation_date/slot_id in a JSON body.

    Returns (booking_date, None) on success or (None, error_response).
    """
    if not is_positive_int(data.get("slot_id")):
        return None, error("Invalid slot_id", 400)

    booking_date = parse_iso_date(data.get("reservation_date"))
    if booking_date is None:
        return None, error("reservation_date must use YYYY-MM-DD", 400)
    if booking_date < date.today():
        return None, error("reservation_date cannot be in the past", 400)

    return booking_date, None


def load_current_user(cursor, required_role=None, lock=False):
    """Look up the logged-in user from the JWT identity.

    lock=True also locks the user's row until the transaction ends, which
    serializes concurrent requests from the same user.

    Returns (user_row, None) or (None, error_response).
    """
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None, error("Invalid user identity", 401)

    cursor.execute(
        "SELECT id, role FROM users WHERE id = %s"
        + (" FOR UPDATE" if lock else ""),
        (user_id,),
    )
    user = cursor.fetchone()

    if user is None:
        return None, error("User not found", 401)
    if required_role is not None and user["role"] != required_role:
        return None, error(f"Only {required_role} users can do this", 403)
    return user, None


def slot_exists(cursor, slot_id):
    cursor.execute("SELECT id FROM time_slots WHERE id = %s", (slot_id,))
    return cursor.fetchone() is not None


def find_free_tables(cursor, booking_date, slot_id, min_capacity=1):
    """Active tables with no confirmed booking for the date/slot.

    Smallest suitable table first, so large tables stay free for large parties.
    """
    cursor.execute(
        """
        SELECT t.id, t.table_number, t.capacity
        FROM restaurant_tables t
        WHERE t.is_active = TRUE
          AND t.capacity >= %s
          AND NOT EXISTS (
              SELECT 1
              FROM reservations r
              WHERE r.table_id = t.id
                AND r.reservation_date = %s
                AND r.slot_id = %s
                AND r.status = 'confirmed'
          )
        ORDER BY t.capacity, t.table_number
        """,
        (min_capacity, booking_date, slot_id),
    )
    return cursor.fetchall()


def fetch_entry(cursor, entry_id, lock=False):
    """Fetch one waitlist entry plus its current FIFO position (if waiting)."""
    cursor.execute(
        """
        SELECT w.id, w.user_id, w.reservation_date, w.slot_id,
               w.party_size, w.status, w.created_at,
               CASE WHEN w.status = 'waiting' THEN (
                   SELECT COUNT(*)
                   FROM waitlist_entries ahead
                   WHERE ahead.reservation_date = w.reservation_date
                     AND ahead.slot_id = w.slot_id
                     AND ahead.status = 'waiting'
                     AND (ahead.created_at < w.created_at
                          OR (ahead.created_at = w.created_at
                              AND ahead.id <= w.id))
               ) END AS position
        FROM waitlist_entries w
        WHERE w.id = %s
        """ + (" FOR UPDATE" if lock else ""),
        (entry_id,),
    )
    return cursor.fetchone()


def entry_to_json(row):
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "reservation_date": row["reservation_date"].isoformat(),
        "slot_id": row["slot_id"],
        "party_size": row["party_size"],
        "status": row["status"],
        "position": row.get("position"),
        "created_at": (
            row["created_at"].isoformat() if row.get("created_at") else None
        ),
    }


def close_connection(conn, cursor):
    """Roll back anything unfinished and release the connection."""
    if conn is None:
        return
    if conn.in_transaction:
        conn.rollback()
    if cursor is not None:
        cursor.close()
    conn.close()


# ---------------------------------------------------------------------------
# GET /api/v1/waitlist  (staff only)
# ---------------------------------------------------------------------------

@waitlist_bp.get("")
@jwt_required()
def list_waitlist():
    """List entries in FIFO order.

    Query parameters (all optional):
        date=YYYY-MM-DD   only this date
        slot_id=<int>     only this slot
        status=waiting|promoted|removed|all   (default: waiting)
        page=<int>        (default 1)
        per_page=<int>    (default 10, max 100)
    """
    args = request.args

    try:
        page = int(args.get("page", 1))
        per_page = int(args.get("per_page", 10))
    except ValueError:
        return error("page and per_page must be integers", 400)
    if page < 1 or not 1 <= per_page <= MAX_PER_PAGE:
        return error(f"page must be >= 1 and per_page 1-{MAX_PER_PAGE}", 400)

    status = args.get("status", "waiting")
    if status != "all" and status not in ENTRY_STATUSES:
        return error("status must be waiting, promoted, removed or all", 400)

    conditions = []
    params = []

    if status != "all":
        conditions.append("q.status = %s")
        params.append(status)

    if "date" in args:
        filter_date = parse_iso_date(args["date"])
        if filter_date is None:
            return error("date must use YYYY-MM-DD", 400)
        conditions.append("q.reservation_date = %s")
        params.append(filter_date)

    if "slot_id" in args:
        try:
            slot_id = int(args["slot_id"])
        except ValueError:
            return error("slot_id must be an integer", 400)
        conditions.append("q.slot_id = %s")
        params.append(slot_id)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    # Positions are numbered across the whole waiting queue for each
    # date/slot, *before* filtering and pagination are applied.
    base_query = f"""
        FROM (
            SELECT w.id, w.user_id, w.reservation_date, w.slot_id,
                   w.party_size, w.status, w.created_at,
                   CASE WHEN w.status = 'waiting' THEN
                       ROW_NUMBER() OVER (
                           PARTITION BY w.reservation_date, w.slot_id, w.status
                           ORDER BY w.created_at, w.id
                       )
                   END AS position
            FROM waitlist_entries w
        ) q
        {where}
    """

    conn = None
    cursor = None
    try:
        conn = get_db()
        cursor = conn.cursor(dictionary=True)

        _, err = load_current_user(cursor, required_role="staff")
        if err:
            return err

        cursor.execute("SELECT COUNT(*) AS total " + base_query, params)
        total = cursor.fetchone()["total"]

        cursor.execute(
            "SELECT * " + base_query
            + " ORDER BY q.reservation_date, q.slot_id, q.created_at, q.id"
            + " LIMIT %s OFFSET %s",
            params + [per_page, (page - 1) * per_page],
        )
        rows = cursor.fetchall()

        return jsonify({
            "waitlist": [entry_to_json(row) for row in rows],
            "page": page,
            "per_page": per_page,
            "total": total,
        }), 200

    except Error:
        current_app.logger.exception("Waitlist list database error")
        return error("Database error", 500)
    finally:
        close_connection(conn, cursor)


# ---------------------------------------------------------------------------
# POST /api/v1/waitlist  (customer joins)
# ---------------------------------------------------------------------------

@waitlist_bp.post("")
@jwt_required()
def join_waitlist():
    """Body: {"reservation_date": "YYYY-MM-DD", "slot_id": 1, "party_size": 2}"""
    data = request.get_json(silent=True)
    required = ["reservation_date", "slot_id", "party_size"]
    if not isinstance(data, dict) or any(k not in data for k in required):
        return error(
            "Missing or invalid JSON fields: reservation_date, slot_id, "
            "party_size",
            400,
        )

    booking_date, err = validate_date_and_slot(data)
    if err:
        return err
    if not is_positive_int(data["party_size"]):
        return error("Invalid party_size", 400)

    slot_id = data["slot_id"]
    party_size = data["party_size"]

    conn = None
    cursor = None
    try:
        conn = get_db()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        # Locking the user's row makes the duplicate check below safe even
        # when the same customer sends several join requests at once.
        user, err = load_current_user(
            cursor, required_role="customer", lock=True
        )
        if err:
            return err

        if not slot_exists(cursor, slot_id):
            return error("Time slot not found", 404)

        cursor.execute(
            """
            SELECT id FROM waitlist_entries
            WHERE user_id = %s AND reservation_date = %s AND slot_id = %s
              AND status = 'waiting'
            LIMIT 1
            """,
            (user["id"], booking_date, slot_id),
        )
        if cursor.fetchone() is not None:
            return error(
                "You are already on the waitlist for this date and slot", 409
            )

        # A party bigger than every table can never be promoted.
        cursor.execute(
            "SELECT MAX(capacity) AS max_capacity "
            "FROM restaurant_tables WHERE is_active = TRUE"
        )
        max_capacity = cursor.fetchone()["max_capacity"] or 0
        if party_size > max_capacity:
            return error(
                f"No table can seat a party of {party_size} "
                f"(largest is {max_capacity})",
                400,
            )

        # The waitlist is for when nothing suitable is free.
        if find_free_tables(cursor, booking_date, slot_id, party_size):
            return error(
                "A suitable table is available for this date and slot; "
                "book it with POST /api/v1/reservations instead",
                409,
            )

        cursor.execute(
            """
            INSERT INTO waitlist_entries
                (user_id, reservation_date, slot_id, party_size, status)
            VALUES (%s, %s, %s, %s, 'waiting')
            """,
            (user["id"], booking_date, slot_id, party_size),
        )
        entry = fetch_entry(cursor, cursor.lastrowid)
        conn.commit()

        return jsonify(entry_to_json(entry)), 201

    except Error:
        current_app.logger.exception("Waitlist join database error")
        return error("Database error", 500)
    finally:
        close_connection(conn, cursor)


# ---------------------------------------------------------------------------
# DELETE /api/v1/waitlist/<id>  (owner or staff)
# ---------------------------------------------------------------------------

@waitlist_bp.delete("/<int:entry_id>")
@jwt_required()
def remove_waitlist_entry(entry_id):
    """Mark an entry as removed. The row is kept as history."""
    conn = None
    cursor = None
    try:
        conn = get_db()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        user, err = load_current_user(cursor)
        if err:
            return err

        entry = fetch_entry(cursor, entry_id, lock=True)
        if entry is None:
            return error("Waitlist entry not found", 404)
        if user["role"] != "staff" and entry["user_id"] != user["id"]:
            return error("You can only remove your own waitlist entry", 403)
        if entry["status"] != "waiting":
            return error(f"Waitlist entry is already {entry['status']}", 409)

        cursor.execute(
            "UPDATE waitlist_entries SET status = 'removed' WHERE id = %s",
            (entry_id,),
        )
        conn.commit()

        entry["status"] = "removed"
        entry["position"] = None
        return jsonify(entry_to_json(entry)), 200

    except Error:
        current_app.logger.exception("Waitlist remove database error")
        return error("Database error", 500)
    finally:
        close_connection(conn, cursor)


# ---------------------------------------------------------------------------
# POST /api/v1/waitlist/promote  (staff only)
# ---------------------------------------------------------------------------

@waitlist_bp.post("/promote")
@jwt_required()
def promote_next():
    """Promote the next eligible waiting entry into a confirmed reservation.

    Body: {"reservation_date": "YYYY-MM-DD", "slot_id": 1,
           "table_id": 3}            <- table_id is optional

    "Next eligible" = the earliest waiting entry (FIFO) whose party fits a
    free table. Without table_id the smallest free table that fits is used;
    with table_id that specific table is offered to the queue.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or any(
        k not in data for k in ("reservation_date", "slot_id")
    ):
        return error(
            "Missing or invalid JSON fields: reservation_date, slot_id", 400
        )

    booking_date, err = validate_date_and_slot(data)
    if err:
        return err

    table_id = data.get("table_id")
    if table_id is not None and not is_positive_int(table_id):
        return error("Invalid table_id", 400)

    slot_id = data["slot_id"]

    conn = None
    cursor = None
    try:
        conn = get_db()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        _, err = load_current_user(cursor, required_role="staff")
        if err:
            return err

        if not slot_exists(cursor, slot_id):
            return error("Time slot not found", 404)

        if table_id is not None:
            cursor.execute(
                "SELECT id, is_active FROM restaurant_tables WHERE id = %s",
                (table_id,),
            )
            table = cursor.fetchone()
            if table is None:
                return error("Table not found", 404)
            if not table["is_active"]:
                return error("Table is inactive", 400)

        # Lock the queue for this date/slot so two staff members promoting at
        # the same time cannot pick the same entry.
        cursor.execute(
            """
            SELECT id, user_id, reservation_date, slot_id, party_size,
                   status, created_at
            FROM waitlist_entries
            WHERE reservation_date = %s AND slot_id = %s AND status = 'waiting'
            ORDER BY created_at, id
            FOR UPDATE
            """,
            (booking_date, slot_id),
        )
        queue = cursor.fetchall()
        if not queue:
            return error("No one is waiting for this date and slot", 404)

        free_tables = find_free_tables(cursor, booking_date, slot_id)
        if table_id is not None:
            free_tables = [t for t in free_tables if t["id"] == table_id]
            if not free_tables:
                return error("Table already reserved for this date and slot", 409)
        if not free_tables:
            return error("No table is free for this date and slot", 409)

        # FIFO: first waiting party that fits; smallest fitting table.
        chosen_entry = chosen_table = None
        for entry in queue:
            fitting = [t for t in free_tables
                       if t["capacity"] >= entry["party_size"]]
            if fitting:
                chosen_entry, chosen_table = entry, fitting[0]
                break

        if chosen_entry is None:
            return error(
                "No free table is large enough for any waiting party", 409
            )

        cursor.execute(
            """
            INSERT INTO reservations
                (user_id, table_id, slot_id, reservation_date,
                 party_size, status)
            VALUES (%s, %s, %s, %s, %s, 'confirmed')
            """,
            (
                chosen_entry["user_id"],
                chosen_table["id"],
                slot_id,
                booking_date,
                chosen_entry["party_size"],
            ),
        )
        reservation_id = cursor.lastrowid

        cursor.execute(
            "UPDATE waitlist_entries SET status = 'promoted' "
            "WHERE id = %s AND status = 'waiting'",
            (chosen_entry["id"],),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            return error("Waitlist entry changed; try again", 409)

        conn.commit()

        chosen_entry["status"] = "promoted"
        chosen_entry["position"] = None
        return jsonify({
            "reservation": {
                "id": reservation_id,
                "user_id": chosen_entry["user_id"],
                "table_id": chosen_table["id"],
                "table_number": chosen_table["table_number"],
                "slot_id": slot_id,
                "reservation_date": booking_date.isoformat(),
                "party_size": chosen_entry["party_size"],
                "status": "confirmed",
            },
            "waitlist_entry": entry_to_json(chosen_entry),
        }), 201

    except IntegrityError as exc:
        # The unique active-booking key caught a concurrent booking.
        if exc.errno == errorcode.ER_DUP_ENTRY:
            return error("Table was just reserved; try again", 409)
        current_app.logger.exception("Waitlist promote integrity error")
        return error("Could not promote waitlist entry", 500)
    except Error:
        current_app.logger.exception("Waitlist promote database error")
        return error("Database error", 500)
    finally:
        close_connection(conn, cursor)
