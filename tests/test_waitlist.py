import threading

import pytest

# Seed data in restaurant_test_db:
#   tables 1-6 have capacities 2, 2, 4, 4, 6, 8
#   time slots 1-3 start at 17:00, 18:30, 20:00

WAITLIST = "/api/v1/waitlist"
PROMOTE = "/api/v1/waitlist/promote"
SLOT = 1
ALL_TABLE_IDS = [1, 2, 3, 4, 5, 6]


# =========================================
# Helpers
# =========================================
# Book tables directly in the database so they are unavailable
def book_tables(db, user_id, day, table_ids, slot_id=SLOT):
    for table_id in table_ids:
        db.execute(
            """
            INSERT INTO reservations
            (user_id, table_id, slot_id, reservation_date, party_size, status)
            VALUES (%s, %s, %s, %s, 2, 'confirmed')
            """,
            (user_id, table_id, slot_id, day)
        )


# Cancel a booking so its table becomes free
def cancel_booking(db, table_id, day, slot_id=SLOT):
    db.execute(
        """
        UPDATE reservations
        SET status = 'cancelled'
        WHERE table_id = %s AND reservation_date = %s AND slot_id = %s
        """,
        (table_id, day, slot_id)
    )


# Join the waitlist as the given user
def join(client, user, day, party_size=2, slot_id=SLOT):
    return client.post(
        WAITLIST,
        json={
            "reservation_date": day,
            "slot_id": slot_id,
            "party_size": party_size
        },
        headers=user["headers"]
    )


# Promote the next waiting party as the given user
def promote(client, user, day, **extra):
    return client.post(
        PROMOTE,
        json={"reservation_date": day, "slot_id": SLOT, **extra},
        headers=user["headers"]
    )


# Every table is booked for future_date and SLOT
@pytest.fixture
def full_slot(db, staff, future_date):
    book_tables(db, staff["id"], future_date, ALL_TABLE_IDS)
    return future_date


# =========================================
# POST endpoint tests (join)
# =========================================
# Test that joining requires a token
def test_join_requires_login(client, full_slot):

    response = client.post(
        WAITLIST,
        json={"reservation_date": full_slot, "slot_id": SLOT, "party_size": 2}
    )

    assert response.status_code == 401
    assert response.json["error"]["code"] == "unauthorized"


# Test joining the waitlist when every table is booked
def test_join_success_when_slot_is_full(client, customer, full_slot):

    response = join(client, customer, full_slot)

    assert response.status_code == 201
    assert response.json["user_id"] == customer["id"]
    assert response.json["reservation_date"] == full_slot
    assert response.json["slot_id"] == SLOT
    assert response.json["party_size"] == 2
    assert response.json["status"] == "waiting"
    assert response.json["position"] == 1


# Test that customers can't join while a suitable table is free
def test_join_rejected_while_a_suitable_table_is_free(
    client, customer, future_date
):

    response = join(client, customer, future_date)

    assert response.status_code == 409
    assert response.json["error"]["code"] == "conflict"


# Test that customers can join when only tables too small are free
def test_join_allowed_when_only_too_small_tables_are_free(
    client, db, staff, customer, future_date
):

    # Book the 6 and 8 seat tables, so only 2 and 4 seat tables are free
    book_tables(db, staff["id"], future_date, [5, 6])

    response = join(client, customer, future_date, party_size=6)

    assert response.status_code == 201


# Test that missing or invalid fields return 400
@pytest.mark.parametrize("payload", [
    None,
    {},
    {"slot_id": SLOT, "party_size": 2},                       # missing date
    {"reservation_date": "2099-01-01", "party_size": 2},      # missing slot
    {"reservation_date": "2099-01-01", "slot_id": SLOT},      # missing party
    {"reservation_date": "01/02/2099", "slot_id": SLOT, "party_size": 2},
    {"reservation_date": "20990101", "slot_id": SLOT, "party_size": 2},
    {"reservation_date": "2000-01-01", "slot_id": SLOT, "party_size": 2},
    {"reservation_date": "2099-01-01", "slot_id": "1", "party_size": 2},
    {"reservation_date": "2099-01-01", "slot_id": True, "party_size": 2},
    {"reservation_date": "2099-01-01", "slot_id": SLOT, "party_size": 0},
    {"reservation_date": "2099-01-01", "slot_id": SLOT, "party_size": -3},
    {"reservation_date": "2099-01-01", "slot_id": SLOT, "party_size": 2.5}
])
def test_join_bad_input(client, customer, payload):

    response = client.post(
        WAITLIST,
        json=payload,
        headers=customer["headers"]
    )

    assert response.status_code == 400
    assert response.json["error"]["code"] == "invalid_input"


# Test that a time slot that doesn't exist returns 404
def test_join_unknown_slot(client, customer, future_date):

    response = join(client, customer, future_date, slot_id=99)

    assert response.status_code == 404


# Test that a party bigger than every table can't join
def test_join_party_larger_than_any_table(client, customer, full_slot):

    response = join(client, customer, full_slot, party_size=20)

    assert response.status_code == 400


# Test that staff can't join the waitlist
def test_staff_cannot_join(client, staff, full_slot):

    response = join(client, staff, full_slot)

    assert response.status_code == 403
    assert response.json["error"]["code"] == "forbidden"


# Test that a customer can't be on the same waitlist twice
def test_duplicate_active_entry_rejected(client, customer, full_slot):

    first = join(client, customer, full_slot)
    second = join(client, customer, full_slot)

    assert first.status_code == 201
    assert second.status_code == 409


# Test that a customer can wait for two different slots
def test_same_user_can_wait_for_different_slots(
    client, db, staff, customer, full_slot
):

    book_tables(db, staff["id"], full_slot, ALL_TABLE_IDS, slot_id=2)

    first = join(client, customer, full_slot, slot_id=SLOT)
    second = join(client, customer, full_slot, slot_id=2)

    assert first.status_code == 201
    assert second.status_code == 201


# Test that a customer can join again after leaving
def test_can_rejoin_after_leaving(client, customer, full_slot):

    entry_id = join(client, customer, full_slot).json["id"]

    client.delete(
        f"{WAITLIST}/{entry_id}",
        headers=customer["headers"]
    )

    response = join(client, customer, full_slot)

    assert response.status_code == 201
    assert response.json["id"] != entry_id


# Test that simultaneous joins by the same customer only add one entry
def test_concurrent_duplicate_joins_only_one_succeeds(
    app, db, customer, full_slot
):

    attempts = 5
    barrier = threading.Barrier(attempts)
    statuses = []
    lock = threading.Lock()

    # Each thread waits at the barrier so all requests start together
    def attempt():
        local_client = app.test_client()
        barrier.wait()
        response = join(local_client, customer, full_slot)
        with lock:
            statuses.append(response.status_code)

    threads = [threading.Thread(target=attempt) for _ in range(attempts)]

    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    rows = db.query(
        """
        SELECT id
        FROM waitlist_entries
        WHERE user_id = %s AND status = 'waiting'
        """,
        (customer["id"],)
    )

    assert sorted(statuses) == [201] + [409] * (attempts - 1)
    assert len(rows) == 1


# =========================================
# GET endpoint tests (staff list)
# =========================================
# Test that listing requires a token
def test_list_requires_login(client):

    response = client.get(WAITLIST)

    assert response.status_code == 401


# Test that customers can't see the waitlist
def test_customer_cannot_list(client, customer):

    response = client.get(
        WAITLIST,
        headers=customer["headers"]
    )

    assert response.status_code == 403


# Test that the list is first come, first served with positions
def test_list_is_fifo_with_positions(client, make_user, staff, full_slot):

    customers = [make_user("customer") for _ in range(3)]
    joined_ids = [
        join(client, customer, full_slot).json["id"]
        for customer in customers
    ]

    response = client.get(
        WAITLIST,
        headers=staff["headers"]
    )
    entries = response.json["waitlist"]

    assert response.status_code == 200
    assert [entry["id"] for entry in entries] == joined_ids
    assert [entry["position"] for entry in entries] == [1, 2, 3]
    assert response.json["total"] == 3


# Test that everyone moves up when someone leaves
def test_positions_move_up_after_someone_leaves(
    client, make_user, staff, full_slot
):

    first, second, third = (make_user("customer") for _ in range(3))

    first_id = join(client, first, full_slot).json["id"]
    join(client, second, full_slot)
    join(client, third, full_slot)

    client.delete(
        f"{WAITLIST}/{first_id}",
        headers=first["headers"]
    )

    response = client.get(
        WAITLIST,
        headers=staff["headers"]
    )
    entries = response.json["waitlist"]

    assert [entry["user_id"] for entry in entries] == [second["id"], third["id"]]
    assert [entry["position"] for entry in entries] == [1, 2]


# Test that the list is split into pages
def test_list_pagination(client, make_user, staff, full_slot):

    ids = [
        join(client, make_user("customer"), full_slot).json["id"]
        for _ in range(5)
    ]

    response = client.get(
        f"{WAITLIST}?page=2&per_page=2",
        headers=staff["headers"]
    )
    entries = response.json["waitlist"]

    assert response.status_code == 200
    assert response.json["page"] == 2
    assert response.json["per_page"] == 2
    assert response.json["total"] == 5
    assert [entry["id"] for entry in entries] == ids[2:4]

    # Position counts the whole queue, not just this page
    assert [entry["position"] for entry in entries] == [3, 4]


# Test filtering by date, slot and status
def test_list_filters(client, db, make_user, staff, full_slot):

    book_tables(db, staff["id"], full_slot, ALL_TABLE_IDS, slot_id=2)

    first = make_user("customer")
    second = make_user("customer")

    join(client, first, full_slot, slot_id=SLOT)
    second_entry = join(client, second, full_slot, slot_id=2).json

    client.delete(
        f"{WAITLIST}/{second_entry['id']}",
        headers=second["headers"]
    )

    by_slot = client.get(
        f"{WAITLIST}?date={full_slot}&slot_id={SLOT}",
        headers=staff["headers"]
    ).json

    removed = client.get(
        f"{WAITLIST}?status=removed",
        headers=staff["headers"]
    ).json

    everything = client.get(
        f"{WAITLIST}?status=all",
        headers=staff["headers"]
    ).json

    assert [e["user_id"] for e in by_slot["waitlist"]] == [first["id"]]
    assert [e["id"] for e in removed["waitlist"]] == [second_entry["id"]]
    assert removed["waitlist"][0]["position"] is None
    assert everything["total"] == 2


# Test that invalid query parameters return 400
@pytest.mark.parametrize("query", [
    "page=0",
    "page=abc",
    "per_page=0",
    "per_page=101",
    "status=bogus",
    "date=tomorrow",
    "slot_id=x"
])
def test_list_bad_query_params(client, staff, query):

    response = client.get(
        f"{WAITLIST}?{query}",
        headers=staff["headers"]
    )

    assert response.status_code == 400


# =========================================
# DELETE endpoint tests (leave)
# =========================================
# Test that a customer can leave and the entry is kept as history
def test_customer_leaves_own_entry_and_history_is_kept(
    client, db, customer, full_slot
):

    entry_id = join(client, customer, full_slot).json["id"]

    response = client.delete(
        f"{WAITLIST}/{entry_id}",
        headers=customer["headers"]
    )

    rows = db.query(
        "SELECT status FROM waitlist_entries WHERE id = %s",
        (entry_id,)
    )

    assert response.status_code == 200
    assert response.json["status"] == "removed"
    assert rows == [{"status": "removed"}]


# Test that a customer can't remove someone else's entry
def test_cannot_remove_another_customers_entry(
    client, customer, other_customer, full_slot
):

    entry_id = join(client, customer, full_slot).json["id"]

    response = client.delete(
        f"{WAITLIST}/{entry_id}",
        headers=other_customer["headers"]
    )

    assert response.status_code == 403
    assert response.json["error"]["code"] == "forbidden"


# Test that staff can remove any entry
def test_staff_can_remove_any_entry(client, customer, staff, full_slot):

    entry_id = join(client, customer, full_slot).json["id"]

    response = client.delete(
        f"{WAITLIST}/{entry_id}",
        headers=staff["headers"]
    )

    assert response.status_code == 200


# Test that removing requires a token
def test_remove_requires_login(client, customer, full_slot):

    entry_id = join(client, customer, full_slot).json["id"]

    response = client.delete(f"{WAITLIST}/{entry_id}")

    assert response.status_code == 401


# Test that removing an entry that doesn't exist returns 404
def test_remove_missing_entry(client, customer):

    response = client.delete(
        f"{WAITLIST}/9999",
        headers=customer["headers"]
    )

    assert response.status_code == 404
    assert response.json["error"]["code"] == "not_found"


# Test that an entry can't be removed twice
def test_remove_twice_conflicts(client, customer, full_slot):

    entry_id = join(client, customer, full_slot).json["id"]

    client.delete(
        f"{WAITLIST}/{entry_id}",
        headers=customer["headers"]
    )

    response = client.delete(
        f"{WAITLIST}/{entry_id}",
        headers=customer["headers"]
    )

    assert response.status_code == 409


# =========================================
# POST /promote endpoint tests (staff)
# =========================================
# Test that the first party in line gets the free table
def test_promote_first_in_line(client, db, make_user, staff, full_slot):

    first = make_user("customer")
    second = make_user("customer")

    first_id = join(client, first, full_slot, party_size=4).json["id"]
    join(client, second, full_slot, party_size=2)

    # A 4 seat table opens up
    cancel_booking(db, table_id=3, day=full_slot)

    response = promote(client, staff, full_slot)

    assert response.status_code == 201
    assert response.json["waitlist_entry"]["id"] == first_id
    assert response.json["waitlist_entry"]["status"] == "promoted"
    assert response.json["reservation"]["user_id"] == first["id"]
    assert response.json["reservation"]["table_id"] == 3
    assert response.json["reservation"]["party_size"] == 4

    # The reservation was saved in the database
    reservation = db.query(
        "SELECT user_id, table_id, status FROM reservations WHERE id = %s",
        (response.json["reservation"]["id"],)
    )

    assert reservation == [{
        "user_id": first["id"],
        "table_id": 3,
        "status": "confirmed"
    }]

    # The second customer is now first in line
    remaining = client.get(
        WAITLIST,
        headers=staff["headers"]
    ).json

    assert [e["user_id"] for e in remaining["waitlist"]] == [second["id"]]
    assert remaining["waitlist"][0]["position"] == 1


# Test that a party too big for the free table is skipped
def test_promote_skips_party_that_does_not_fit(
    client, db, make_user, staff, full_slot
):

    big = make_user("customer")
    small = make_user("customer")

    join(client, big, full_slot, party_size=6)
    small_id = join(client, small, full_slot, party_size=2).json["id"]

    # Only a 2 seat table opens up
    cancel_booking(db, table_id=1, day=full_slot)

    response = promote(client, staff, full_slot)

    assert response.status_code == 201
    assert response.json["waitlist_entry"]["id"] == small_id


# Test that the smallest table that fits is used
def test_promote_uses_smallest_fitting_table(
    client, db, customer, staff, full_slot
):

    join(client, customer, full_slot, party_size=2)

    # An 8 seat and a 2 seat table open up
    cancel_booking(db, table_id=6, day=full_slot)
    cancel_booking(db, table_id=2, day=full_slot)

    response = promote(client, staff, full_slot)

    assert response.json["reservation"]["table_id"] == 2


# Test that staff can choose a specific table
def test_promote_to_specific_table(client, db, customer, staff, full_slot):

    join(client, customer, full_slot, party_size=2)
    cancel_booking(db, table_id=2, day=full_slot)
    cancel_booking(db, table_id=6, day=full_slot)

    response = promote(client, staff, full_slot, table_id=6)

    assert response.status_code == 201
    assert response.json["reservation"]["table_id"] == 6


# Test that choosing a booked table returns 409
def test_promote_to_booked_table_conflicts(
    client, db, customer, staff, full_slot
):

    join(client, customer, full_slot)
    cancel_booking(db, table_id=2, day=full_slot)

    # Table 3 is still booked
    response = promote(client, staff, full_slot, table_id=3)

    assert response.status_code == 409


# Test that a table that doesn't exist returns 404
def test_promote_unknown_table(client, customer, staff, full_slot):

    join(client, customer, full_slot)

    response = promote(client, staff, full_slot, table_id=999)

    assert response.status_code == 404


# Test that promoting with an empty waitlist returns 404
def test_promote_with_nobody_waiting(client, staff, future_date):

    response = promote(client, staff, future_date)

    assert response.status_code == 404


# Test that promoting with no free table returns 409
def test_promote_with_no_free_table(client, customer, staff, full_slot):

    join(client, customer, full_slot)

    response = promote(client, staff, full_slot)

    assert response.status_code == 409


# Test that promoting fails when no free table is big enough
def test_promote_when_no_free_table_is_big_enough(
    client, db, customer, staff, full_slot
):

    join(client, customer, full_slot, party_size=8)
    cancel_booking(db, table_id=1, day=full_slot)

    response = promote(client, staff, full_slot)

    assert response.status_code == 409


# Test that customers can't promote
def test_customer_cannot_promote(client, customer, full_slot):

    join(client, customer, full_slot)

    response = promote(client, customer, full_slot)

    assert response.status_code == 403


# Test that promoting requires a token
def test_promote_requires_login(client, full_slot):

    response = client.post(
        PROMOTE,
        json={"reservation_date": full_slot, "slot_id": SLOT}
    )

    assert response.status_code == 401


# Test that missing or invalid fields return 400
@pytest.mark.parametrize("payload", [
    None,
    {"slot_id": SLOT},
    {"reservation_date": "2099-01-01"},
    {"reservation_date": "bad", "slot_id": SLOT},
    {"reservation_date": "2099-01-01", "slot_id": SLOT, "table_id": "3"},
    {"reservation_date": "2099-01-01", "slot_id": SLOT, "table_id": 0}
])
def test_promote_bad_input(client, staff, payload):

    response = client.post(
        PROMOTE,
        json=payload,
        headers=staff["headers"]
    )

    assert response.status_code == 400


# Test that a promoted entry can't be removed
def test_promoted_entry_cannot_be_removed(
    client, db, customer, staff, full_slot
):

    entry_id = join(client, customer, full_slot).json["id"]
    cancel_booking(db, table_id=1, day=full_slot)
    promote(client, staff, full_slot)

    response = client.delete(
        f"{WAITLIST}/{entry_id}",
        headers=customer["headers"]
    )

    assert response.status_code == 409
