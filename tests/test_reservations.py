from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import date, timedelta
from flask_jwt_extended import decode_token
from app.db import get_db

# =========================================
# POST endpoint tests
# =========================================
# Test creating a valid reservation
def test_create_reservation(client, auth_headers, reservation_data):

    response = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert response.status_code == 201
    assert response.json["status"] == "confirmed"
    assert response.json["party_size"] == 4


# Test that the same table cannot be booked twice
def test_duplicate_reservation(client, auth_headers, reservation_data):

    # First reservation should succeed
    first = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    # Second reservation uses the exact same information
    second = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert first.status_code == 201
    assert second.status_code == 409


# Test that party size cannot be negative
def test_negative_party_size(client, auth_headers, reservation_data):

    # Change the valid party size to an invalid value
    reservation_data["party_size"] = -1

    response = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert response.status_code == 400
    assert response.json["error"]["code"] == "invalid_input"


# Test that party size cannot exceed table capacity
def test_table_capacity(client, auth_headers, reservation_data):

    # Table 1 has a capacity of 2
    reservation_data["table_id"] = 1
    reservation_data["party_size"] = 4

    response = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert response.status_code == 400
    assert response.json["error"]["code"] == "invalid_input"


# Test that a nonexistent table returns 404
def test_invalid_table(client, auth_headers, reservation_data):

    # Use a table ID that does not exist
    reservation_data["table_id"] = 999999

    response = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert response.status_code == 404
    assert response.json["error"]["code"] == "not_found"


# Test that reservations require authentication
def test_missing_token(client, reservation_data):

    response = client.post(
        "/api/v1/reservations",
        json=reservation_data
    )

    assert response.status_code == 401


# Test that staff cannot create customer reservations
def test_staff_cannot_book(client, staff_headers, reservation_data):

    response = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=staff_headers
    )

    assert response.status_code == 403
    assert response.json["error"]["code"] == "forbidden"


# Test that reservations cannot be made for past dates
def test_past_reservation_date(client, auth_headers, reservation_data):

    # Change the date to one in the past
    reservation_data["reservation_date"] = "2020-01-01"

    response = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert response.status_code == 400
    assert response.json["error"]["code"] == "invalid_input"


# Test that a nonexistent time slot returns 404
def test_invalid_time_slot(client, auth_headers, reservation_data):

    # Use a time slot ID that does not exist
    reservation_data["slot_id"] = 999999

    response = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert response.status_code == 404
    assert response.json["error"]["code"] == "not_found"


# Test that missing required fields return 400
def test_missing_required_field(client, auth_headers, reservation_data):

    # Remove party_size from the request
    del reservation_data["party_size"]

    response = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert response.status_code == 400
    assert response.json["error"]["code"] == "invalid_input"


# Test two requests competing for the same table
def test_concurrent_reservations(app, token, reservation_data):

    barrier = Barrier(2)

    # Each thread sends its own POST request
    def book_table():
        with app.test_client() as client:
            barrier.wait()

            response = client.post(
                "/api/v1/reservations",
                json=reservation_data,
                headers={"Authorization": f"Bearer {token}"}
            )

            return response.status_code

    # Run two booking requests concurrently
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(book_table)
        second = executor.submit(book_table)

        results = [first.result(), second.result()]

    assert sorted(results) == [201, 409]


# =========================================
# GET endpoint tests
# =========================================

# Test that customers can retrieve their reservations
def test_get_reservations(client, auth_headers, reservation_data):

    # Create a reservation first
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201

    # Retrieve the customer's reservations
    response = client.get(
        "/api/v1/reservations",
        headers=auth_headers
    )

    assert response.status_code == 200
    assert any(
        reservation["id"] == created.json["id"]
        for reservation in response.json["reservations"]
    )


# Test that a customer can retrieve a specific reservation
def test_get_reservation_by_id(client, auth_headers, reservation_data):

    # Create a reservation first
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201

    # Get the ID of the new reservation
    reservation_id = created.json["id"]

    # Retrieve that specific reservation
    response = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert response.status_code == 200
    assert response.json["id"] == reservation_id
    assert response.json["party_size"] == 4
    assert response.json["status"] == "confirmed"


# Test retrieving a reservation that doesn't exist
def test_get_invalid_reservation(client, auth_headers):

    response = client.get(
        "/api/v1/reservations/999999",
        headers=auth_headers
    )

    assert response.status_code == 404
    assert response.json["error"]["code"] == "not_found"


# Test that customers cannot view another customer's reservation
def test_get_other_customer_reservation(
    client, auth_headers, other_customer_headers, reservation_data
):

    # Customer A creates a reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201

    reservation_id = created.json["id"]

    # Customer B tries to retrieve Customer A's reservation
    response = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=other_customer_headers
    )

    assert response.status_code == 403
    assert response.json["error"]["code"] == "forbidden"


# Test that staff can view a customer's reservation
def test_staff_get_reservation(
    client, staff_headers, other_customer_headers, reservation_data
):

    # Customer creates a reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=other_customer_headers
    )

    assert created.status_code == 201

    reservation_id = created.json["id"]

    # Staff retrieves the customer's reservation
    response = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=staff_headers
    )

    assert response.status_code == 200
    assert response.json["id"] == reservation_id


# Test that customers only see their own reservations
def test_get_only_own_reservations(
    client, auth_headers, other_customer_headers, reservation_data
):

    # Customer A creates a reservation
    first = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    # Customer B creates a different reservation
    other_data = reservation_data.copy()
    other_data["slot_id"] = 1

    second = client.post(
        "/api/v1/reservations",
        json=other_data,
        headers=other_customer_headers
    )

    assert first.status_code == 201
    assert second.status_code == 201

    # Customer A retrieves their reservation list
    response = client.get(
        "/api/v1/reservations",
        headers=auth_headers
    )

    assert response.status_code == 200

    reservations = response.json["reservations"]
    reservation_ids = [r["id"] for r in reservations]

    # Customer A sees their own reservation
    assert first.json["id"] in reservation_ids

    # Customer A cannot see Customer B's reservation
    assert second.json["id"] not in reservation_ids


# Test that staff can retrieve customer reservations
def test_staff_get_all_reservations(
    client, staff_headers, other_customer_headers, reservation_data
):

    # Create a reservation as a customer
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=other_customer_headers
    )

    assert created.status_code == 201

    # Staff retrieves the reservation list
    response = client.get(
        "/api/v1/reservations",
        headers=staff_headers
    )

    assert response.status_code == 200

    reservations = response.json["reservations"]
    reservation_ids = [r["id"] for r in reservations]

    # Staff can see the customer's reservation
    assert created.json["id"] in reservation_ids


# Test that reservation pagination works
def test_reservation_pagination(
    client, auth_headers, reservation_data
):

    # Create three reservations in different time slots
    created_ids = []

    for slot_id in [1, 2, 3]:
        data = reservation_data.copy()
        data["slot_id"] = slot_id

        response = client.post(
            "/api/v1/reservations",
            json=data,
            headers=auth_headers
        )

        assert response.status_code == 201
        created_ids.append(response.json["id"])

    # Get page 1 with two reservations per page
    first_page = client.get(
        "/api/v1/reservations?page=1&per_page=2",
        headers=auth_headers
    )

    # Get page 2
    second_page = client.get(
        "/api/v1/reservations?page=2&per_page=2",
        headers=auth_headers
    )

    assert first_page.status_code == 200
    assert second_page.status_code == 200

    assert len(first_page.json["reservations"]) == 2
    assert len(second_page.json["reservations"]) == 1

    # Make sure all three reservations were returned
    all_ids = [
        r["id"] for r in first_page.json["reservations"]
    ] + [
        r["id"] for r in second_page.json["reservations"]
    ]

    assert set(all_ids) == set(created_ids)


# Test that invalid pagination parameters return 400
def test_invalid_pagination(client, auth_headers):

    response = client.get(
        "/api/v1/reservations?page=-1&per_page=10",
        headers=auth_headers
    )

    assert response.status_code == 400
    assert response.json["error"]["code"] == "invalid_input"


# Test that GET requests require authentication
def test_get_without_token(client):

    response = client.get(
        "/api/v1/reservations"
    )

    assert response.status_code == 401


# =========================================
# DELETE endpoint tests
# =========================================


# Test that a customer can cancel their own reservation
def test_cancel_reservation(client, auth_headers, reservation_data):

    # Create a reservation first
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201

    reservation_id = created.json["id"]

    # Cancel the reservation
    response = client.delete(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert response.status_code == 200
    assert response.json["status"] == "cancelled"

    # Verify the reservation was actually updated
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert check.status_code == 200
    assert check.json["status"] == "cancelled"


# Test that past reservations cannot be cancelled
def test_cancel_past_reservation(app, client, token):

    # Get the test customer's ID from their JWT
    with app.app_context():
        user_id = int(decode_token(token)["sub"])

    # Insert a past reservation directly into the test database
    conn = get_db()

    try:
        assert conn.database == "restaurant_test_db"
        cursor = conn.cursor()

        try:
            cursor.execute(
                """
                INSERT INTO reservations
                    (user_id, table_id, slot_id,
                     reservation_date, party_size, status)
                VALUES (%s, %s, %s, %s, %s, 'confirmed')
                """,
                (
                    user_id,
                    3,
                    2,
                    date.today() - timedelta(days=2),
                    4
                )
            )

            reservation_id = cursor.lastrowid
            conn.commit()

        finally:
            cursor.close()
    finally:
        conn.close()

    # Attempt to cancel the past reservation
    response = client.delete(
        f"/api/v1/reservations/{reservation_id}",
        headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 409
    assert response.json["error"]["code"] == "conflict"

    # Verify the reservation was not changed
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers={"Authorization": f"Bearer {token}"}
    )

    assert check.status_code == 200
    assert check.json["status"] == "confirmed"


# Test that an already-cancelled reservation cannot be cancelled again
def test_cancel_already_cancelled(client, auth_headers, reservation_data):

    # Create a reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Cancel the reservation
    first = client.delete(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    # Try cancelling the same reservation again
    second = client.delete(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json["error"]["code"] == "conflict"

# Test that a nonexistent reservation cannot be cancelled
def test_cancel_nonexistent_reservation(client, auth_headers):

    response = client.delete(
        "/api/v1/reservations/999999999",
        headers=auth_headers
    )

    assert response.status_code == 404
    assert response.json["error"]["code"] == "not_found"

# Test that a customer cannot cancel another customer's reservation
def test_cancel_other_customer_reservation(
    client, auth_headers, other_customer_headers, reservation_data
):

    # Customer A creates a reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Customer B tries to cancel Customer A's reservation
    response = client.delete(
        f"/api/v1/reservations/{reservation_id}",
        headers=other_customer_headers
    )

    assert response.status_code == 403
    assert response.json["error"]["code"] == "forbidden"

    # Verify Customer A's reservation is still confirmed
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert check.status_code == 200
    assert check.json["status"] == "confirmed"

# Test that staff can cancel a customer's reservation
def test_staff_cancel_reservation(
    client, staff_headers, other_customer_headers, reservation_data
):

    # Customer creates a reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=other_customer_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Staff cancels the customer's reservation
    response = client.delete(
        f"/api/v1/reservations/{reservation_id}",
        headers=staff_headers
    )

    assert response.status_code == 200
    assert response.json["status"] == "cancelled"

    # Customer verifies the reservation was cancelled
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=other_customer_headers
    )

    assert check.status_code == 200
    assert check.json["status"] == "cancelled"

# Test that DELETE requires authentication
def test_cancel_without_token(client):

    response = client.delete(
        "/api/v1/reservations/1"
    )

    assert response.status_code == 401

# Test that cancelling a reservation frees the table
def test_table_available_after_cancellation(
    client, auth_headers, other_customer_headers, reservation_data
):

    # Customer A creates a reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Customer B tries to book the same table and time
    blocked = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=other_customer_headers
    )

    assert blocked.status_code == 409

    # Customer A cancels their reservation
    cancelled = client.delete(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert cancelled.status_code == 200

    # Customer B tries again after cancellation
    new_booking = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=other_customer_headers
    )

    assert new_booking.status_code == 201
    assert new_booking.json["status"] == "confirmed"
    assert new_booking.json["id"] != reservation_id


# =========================================
# PATCH endpoint tests
# =========================================

# Test that a customer can update their reservation
def test_update_reservation(client, auth_headers, reservation_data):

    # Create a reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Update only the party size
    response = client.patch(
        f"/api/v1/reservations/{reservation_id}",
        json={"party_size": 2},
        headers=auth_headers
    )

    assert response.status_code == 200
    assert response.json["party_size"] == 2
    assert response.json["status"] == "confirmed"

    # Verify the updated reservation was saved
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert check.status_code == 200
    assert check.json["party_size"] == 2
    assert check.json["table_id"] == reservation_data["table_id"]
    assert check.json["slot_id"] == reservation_data["slot_id"]
    assert check.json["reservation_date"] == reservation_data["reservation_date"]

# Test that a customer can change their reserved table
def test_update_reservation_table(client, auth_headers, reservation_data):

    # Create a reservation at Table 3
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Change to Table 1, which has a capacity of 2
    response = client.patch(
        f"/api/v1/reservations/{reservation_id}",
        json={"table_id": 1, "party_size": 2},
        headers=auth_headers
    )

    assert response.status_code == 200
    assert response.json["table_id"] == 1
    assert response.json["party_size"] == 2

    # Verify the changes were saved
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert check.status_code == 200
    assert check.json["table_id"] == 1
    assert check.json["party_size"] == 2
    assert check.json["slot_id"] == reservation_data["slot_id"]
    assert check.json["reservation_date"] == reservation_data["reservation_date"]

# Test that a customer can change their reservation's time slot
def test_update_reservation_slot(client, auth_headers, reservation_data):

    # Create a reservation using Slot 2
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Change the reservation to Slot 3
    response = client.patch(
        f"/api/v1/reservations/{reservation_id}",
        json={"slot_id": 3},
        headers=auth_headers
    )

    assert response.status_code == 200
    assert response.json["slot_id"] == 3

    # Verify the updated time slot was saved
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert check.status_code == 200
    assert check.json["slot_id"] == 3
    assert check.json["table_id"] == reservation_data["table_id"]
    assert check.json["party_size"] == reservation_data["party_size"]
    assert check.json["reservation_date"] == reservation_data["reservation_date"]

# Test that a customer can change their reservation date
def test_update_reservation_date(client, auth_headers, reservation_data):

    # Create a reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Move the reservation one day later
    original_date = date.fromisoformat(reservation_data["reservation_date"])
    new_date = (original_date + timedelta(days=1)).isoformat()

    response = client.patch(
        f"/api/v1/reservations/{reservation_id}",
        json={"reservation_date": new_date},
        headers=auth_headers
    )

    assert response.status_code == 200
    assert response.json["reservation_date"] == new_date

    # Verify the new date was saved
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert check.status_code == 200
    assert check.json["reservation_date"] == new_date
    assert check.json["table_id"] == reservation_data["table_id"]
    assert check.json["slot_id"] == reservation_data["slot_id"]
    assert check.json["party_size"] == reservation_data["party_size"]

# Test that PATCH prevents double bookings
def test_update_reservation_conflict(
    client, auth_headers, other_customer_headers, reservation_data
):

    # Customer A books Table 3
    first = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert first.status_code == 201

    # Customer B books Table 1 for the same date and slot
    second_data = reservation_data.copy()
    second_data["table_id"] = 1
    second_data["party_size"] = 2

    second = client.post(
        "/api/v1/reservations",
        json=second_data,
        headers=other_customer_headers
    )

    assert second.status_code == 201
    reservation_id = second.json["id"]

    # Customer B tries changing to Table 3
    response = client.patch(
        f"/api/v1/reservations/{reservation_id}",
        json={"table_id": 3},
        headers=other_customer_headers
    )

    assert response.status_code == 409
    assert response.json["error"]["code"] == "conflict"

    # Verify Customer B's reservation was not changed
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=other_customer_headers
    )

    assert check.status_code == 200
    assert check.json["table_id"] == 1
    assert check.json["status"] == "confirmed"

# Test that PATCH rejects a party size exceeding table capacity
def test_update_exceeds_table_capacity(
    client, auth_headers, reservation_data
):

    # Create a reservation at Table 3 (capacity 4)
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Try increasing the party size to 5
    response = client.patch(
        f"/api/v1/reservations/{reservation_id}",
        json={"party_size": 5},
        headers=auth_headers
    )

    assert response.status_code == 400
    assert response.json["error"]["code"] == "invalid_input"

    # Verify the original party size was not changed
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert check.status_code == 200
    assert check.json["party_size"] == 4

# Test that PATCH rejects fields that cannot be updated
def test_update_invalid_field(client, auth_headers, reservation_data):

    # Create a reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Try changing the status directly
    response = client.patch(
        f"/api/v1/reservations/{reservation_id}",
        json={"status": "cancelled"},
        headers=auth_headers
    )

    assert response.status_code == 400
    assert response.json["error"]["code"] == "invalid_input"

    # Verify the reservation is still confirmed
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert check.status_code == 200
    assert check.json["status"] == "confirmed"

# Test that a nonexistent reservation cannot be updated
def test_update_nonexistent_reservation(client, auth_headers):

    response = client.patch(
        "/api/v1/reservations/999999999",
        json={"party_size": 2},
        headers=auth_headers
    )

    assert response.status_code == 404
    assert response.json["error"]["code"] == "not_found"

# Test that a customer cannot update another customer's reservation
def test_update_other_customer_reservation(
    client, auth_headers, other_customer_headers, reservation_data
):

    # Customer A creates a reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Customer B tries to update Customer A's reservation
    response = client.patch(
        f"/api/v1/reservations/{reservation_id}",
        json={"party_size": 2},
        headers=other_customer_headers
    )

    assert response.status_code == 403
    assert response.json["error"]["code"] == "forbidden"

    # Verify Customer A's reservation was not changed
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert check.status_code == 200
    assert check.json["party_size"] == reservation_data["party_size"]
    assert check.json["status"] == "confirmed"

# Test that staff can update a customer's reservation
def test_staff_update_reservation(
    client, staff_headers, other_customer_headers, reservation_data
):

    # Customer creates a reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=other_customer_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Staff updates the customer's party size
    response = client.patch(
        f"/api/v1/reservations/{reservation_id}",
        json={"party_size": 2},
        headers=staff_headers
    )

    assert response.status_code == 200
    assert response.json["party_size"] == 2

    # Customer verifies the update was saved
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=other_customer_headers
    )

    assert check.status_code == 200
    assert check.json["party_size"] == 2
    assert check.json["status"] == "confirmed"

# Test that a cancelled reservation cannot be updated
def test_update_cancelled_reservation(
    client, auth_headers, reservation_data
):

    # Create a reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Cancel the reservation
    cancelled = client.delete(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert cancelled.status_code == 200

    # Try updating the cancelled reservation
    response = client.patch(
        f"/api/v1/reservations/{reservation_id}",
        json={"party_size": 2},
        headers=auth_headers
    )

    assert response.status_code == 409
    assert response.json["error"]["code"] == "conflict"

    # Verify the reservation remains cancelled
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert check.status_code == 200
    assert check.json["status"] == "cancelled"
    assert check.json["party_size"] == reservation_data["party_size"]

# Test that a past reservation cannot be moved to a future date
def test_update_past_reservation(app, client, token):

    # Get the test customer's ID
    with app.app_context():
        user_id = int(decode_token(token)["sub"])

    # Insert a past reservation directly into MySQL
    conn = get_db()

    try:
        assert conn.database == "restaurant_test_db"
        cursor = conn.cursor()

        try:
            cursor.execute(
                """
                INSERT INTO reservations
                    (user_id, table_id, slot_id,
                     reservation_date, party_size, status)
                VALUES (%s, %s, %s, %s, %s, 'confirmed')
                """,
                (
                    user_id,
                    3,
                    2,
                    date.today() - timedelta(days=2),
                    4
                )
            )

            reservation_id = cursor.lastrowid
            conn.commit()

        finally:
            cursor.close()
    finally:
        conn.close()

    headers = {"Authorization": f"Bearer {token}"}

    # Try moving the past reservation to a future date
    future_date = (date.today() + timedelta(days=40)).isoformat()

    response = client.patch(
        f"/api/v1/reservations/{reservation_id}",
        json={"reservation_date": future_date},
        headers=headers
    )

    assert response.status_code == 409
    assert response.json["error"]["code"] == "conflict"

    # Verify the original reservation was not changed
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=headers
    )

    assert check.status_code == 200
    assert check.json["status"] == "confirmed"
    assert check.json["reservation_date"] == (
        date.today() - timedelta(days=2)
    ).isoformat()

# Test that PATCH requires authentication
def test_update_without_token(client):

    response = client.patch(
        "/api/v1/reservations/1",
        json={"party_size": 2}
    )

    assert response.status_code == 401

# Test that PATCH rejects a negative party size
def test_update_invalid_party_size(client, auth_headers, reservation_data):

    # Create a valid reservation
    created = client.post(
        "/api/v1/reservations",
        json=reservation_data,
        headers=auth_headers
    )

    assert created.status_code == 201
    reservation_id = created.json["id"]

    # Try changing the party size to a negative number
    response = client.patch(
        f"/api/v1/reservations/{reservation_id}",
        json={"party_size": -2},
        headers=auth_headers
    )

    assert response.status_code == 400
    assert response.json["error"]["code"] == "invalid_input"

    # Verify the original party size was not changed
    check = client.get(
        f"/api/v1/reservations/{reservation_id}",
        headers=auth_headers
    )

    assert check.status_code == 200
    assert check.json["party_size"] == reservation_data["party_size"]
    assert check.json["status"] == "confirmed"
