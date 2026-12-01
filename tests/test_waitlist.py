"""Waitlist tests: join, list, leave, FIFO order, duplicates, permissions,
and staff promotion.

Seed data (loaded into restaurant_test_db at the start of each run):
    tables  id 1..6 -> capacities 2, 2, 4, 4, 6, 8
    slots   id 1..3 -> 17:00, 18:30, 20:00

Users come from the make_user/customer/staff fixtures in conftest.py; their
reservations and waitlist entries are deleted after each test.
"""

import threading

import pytest

WAITLIST = "/api/v1/waitlist"
PROMOTE = "/api/v1/waitlist/promote"
SLOT = 1
ALL_TABLE_IDS = [1, 2, 3, 4, 5, 6]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def book_tables(db, user_id, day, table_ids, slot_id=SLOT):
    """Insert confirmed reservations directly so tables are unavailable."""
    for table_id in table_ids:
        db.execute(
            "INSERT INTO reservations "
            "(user_id, table_id, slot_id, reservation_date, party_size, status) "
            "VALUES (%s, %s, %s, %s, 2, 'confirmed')",
            (user_id, table_id, slot_id, day),
        )


def cancel_booking(db, table_id, day, slot_id=SLOT):
    db.execute(
        "UPDATE reservations SET status = 'cancelled' "
        "WHERE table_id = %s AND reservation_date = %s AND slot_id = %s",
        (table_id, day, slot_id),
    )


def join(client, user, day, party_size=2, slot_id=SLOT):
    return client.post(
        WAITLIST,
        json={"reservation_date": day, "slot_id": slot_id,
              "party_size": party_size},
        headers=user["headers"],
    )


@pytest.fixture
def full_slot(db, staff, future_date):
    """Every table is booked for future_date / SLOT."""
    book_tables(db, staff["id"], future_date, ALL_TABLE_IDS)
    return future_date


# ---------------------------------------------------------------------------
# POST /waitlist (join)
# ---------------------------------------------------------------------------

def test_join_requires_login(client, full_slot):
    resp = client.post(WAITLIST, json={
        "reservation_date": full_slot, "slot_id": SLOT, "party_size": 2})
    assert resp.status_code == 401
    assert resp.get_json()["error"]["code"] == "unauthorized"


def test_join_success_when_slot_is_full(client, customer, full_slot):
    resp = join(client, customer, full_slot)

    assert resp.status_code == 201
    body = resp.get_json()
    assert body["user_id"] == customer["id"]
    assert body["reservation_date"] == full_slot
    assert body["slot_id"] == SLOT
    assert body["party_size"] == 2
    assert body["status"] == "waiting"
    assert body["position"] == 1


def test_join_rejected_while_a_suitable_table_is_free(client, customer,
                                                      future_date):
    resp = join(client, customer, future_date)
    assert resp.status_code == 409
    assert resp.get_json()["error"]["code"] == "conflict"


def test_join_allowed_when_only_too_small_tables_are_free(
        client, db, staff, customer, future_date):
    # Book the 6- and 8-seat tables; only 2- and 4-seat tables remain.
    book_tables(db, staff["id"], future_date, [5, 6])
    resp = join(client, customer, future_date, party_size=6)
    assert resp.status_code == 201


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
    {"reservation_date": "2099-01-01", "slot_id": SLOT, "party_size": 2.5},
])
def test_join_bad_input(client, customer, payload):
    resp = client.post(WAITLIST, json=payload, headers=customer["headers"])
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "invalid_input"


def test_join_unknown_slot(client, customer, future_date):
    resp = join(client, customer, future_date, slot_id=99)
    assert resp.status_code == 404


def test_join_party_larger_than_any_table(client, customer, full_slot):
    resp = join(client, customer, full_slot, party_size=20)
    assert resp.status_code == 400


def test_staff_cannot_join(client, staff, full_slot):
    resp = join(client, staff, full_slot)
    assert resp.status_code == 403
    assert resp.get_json()["error"]["code"] == "forbidden"


def test_duplicate_active_entry_rejected(client, customer, full_slot):
    assert join(client, customer, full_slot).status_code == 201

    resp = join(client, customer, full_slot)
    assert resp.status_code == 409


def test_same_user_can_wait_for_different_slots(client, db, staff, customer,
                                                full_slot):
    book_tables(db, staff["id"], full_slot, ALL_TABLE_IDS, slot_id=2)
    assert join(client, customer, full_slot, slot_id=SLOT).status_code == 201
    assert join(client, customer, full_slot, slot_id=2).status_code == 201


def test_can_rejoin_after_leaving(client, customer, full_slot):
    entry_id = join(client, customer, full_slot).get_json()["id"]
    client.delete(f"{WAITLIST}/{entry_id}", headers=customer["headers"])

    resp = join(client, customer, full_slot)
    assert resp.status_code == 201
    assert resp.get_json()["id"] != entry_id


def test_concurrent_duplicate_joins_only_one_succeeds(app, db, customer,
                                                      full_slot):
    """Two simultaneous joins by the same user: the unique key lets one win."""
    attempts = 5
    barrier = threading.Barrier(attempts)
    statuses = []
    lock = threading.Lock()

    def attempt():
        local_client = app.test_client()
        barrier.wait()
        resp = join(local_client, customer, full_slot)
        with lock:
            statuses.append(resp.status_code)

    threads = [threading.Thread(target=attempt) for _ in range(attempts)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(statuses) == [201] + [409] * (attempts - 1)
    rows = db.query(
        "SELECT id FROM waitlist_entries WHERE user_id = %s "
        "AND status = 'waiting'",
        (customer["id"],),
    )
    assert len(rows) == 1


# ---------------------------------------------------------------------------
# GET /waitlist (staff list)
# ---------------------------------------------------------------------------

def test_list_requires_login(client):
    assert client.get(WAITLIST).status_code == 401


def test_customer_cannot_list(client, customer):
    resp = client.get(WAITLIST, headers=customer["headers"])
    assert resp.status_code == 403


def test_list_is_fifo_with_positions(client, make_user, staff, full_slot):
    customers = [make_user("customer") for _ in range(3)]
    joined_ids = [join(client, c, full_slot).get_json()["id"]
                  for c in customers]

    resp = client.get(WAITLIST, headers=staff["headers"])

    assert resp.status_code == 200
    body = resp.get_json()
    assert [e["id"] for e in body["waitlist"]] == joined_ids
    assert [e["position"] for e in body["waitlist"]] == [1, 2, 3]
    assert body["total"] == 3


def test_positions_move_up_after_someone_leaves(client, make_user, staff,
                                                full_slot):
    first, second, third = (make_user("customer") for _ in range(3))
    first_id = join(client, first, full_slot).get_json()["id"]
    join(client, second, full_slot)
    join(client, third, full_slot)

    client.delete(f"{WAITLIST}/{first_id}", headers=first["headers"])

    entries = client.get(WAITLIST, headers=staff["headers"]).get_json()[
        "waitlist"]
    assert [e["user_id"] for e in entries] == [second["id"], third["id"]]
    assert [e["position"] for e in entries] == [1, 2]


def test_list_pagination(client, make_user, staff, full_slot):
    ids = [join(client, make_user("customer"), full_slot).get_json()["id"]
           for _ in range(5)]

    resp = client.get(f"{WAITLIST}?page=2&per_page=2", headers=staff["headers"])

    body = resp.get_json()
    assert resp.status_code == 200
    assert body["page"] == 2
    assert body["per_page"] == 2
    assert body["total"] == 5
    assert [e["id"] for e in body["waitlist"]] == ids[2:4]
    # Position reflects the whole queue, not the page.
    assert [e["position"] for e in body["waitlist"]] == [3, 4]


def test_list_filters(client, db, make_user, staff, full_slot):
    book_tables(db, staff["id"], full_slot, ALL_TABLE_IDS, slot_id=2)
    a, b = make_user("customer"), make_user("customer")
    join(client, a, full_slot, slot_id=SLOT)
    b_entry = join(client, b, full_slot, slot_id=2).get_json()
    client.delete(f"{WAITLIST}/{b_entry['id']}", headers=b["headers"])

    by_slot = client.get(f"{WAITLIST}?date={full_slot}&slot_id={SLOT}",
                         headers=staff["headers"]).get_json()
    assert [e["user_id"] for e in by_slot["waitlist"]] == [a["id"]]

    removed = client.get(f"{WAITLIST}?status=removed",
                         headers=staff["headers"]).get_json()
    assert [e["id"] for e in removed["waitlist"]] == [b_entry["id"]]
    assert removed["waitlist"][0]["position"] is None

    everything = client.get(f"{WAITLIST}?status=all",
                            headers=staff["headers"]).get_json()
    assert everything["total"] == 2


@pytest.mark.parametrize("query", [
    "page=0", "page=abc", "per_page=0", "per_page=101",
    "status=bogus", "date=tomorrow", "slot_id=x",
])
def test_list_bad_query_params(client, staff, query):
    resp = client.get(f"{WAITLIST}?{query}", headers=staff["headers"])
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# DELETE /waitlist/<id> (leave)
# ---------------------------------------------------------------------------

def test_customer_leaves_own_entry_and_history_is_kept(client, db, customer,
                                                       full_slot):
    entry_id = join(client, customer, full_slot).get_json()["id"]

    resp = client.delete(f"{WAITLIST}/{entry_id}", headers=customer["headers"])

    assert resp.status_code == 200
    assert resp.get_json()["status"] == "removed"
    rows = db.query("SELECT status FROM waitlist_entries WHERE id = %s",
                    (entry_id,))
    assert rows == [{"status": "removed"}]


def test_cannot_remove_another_customers_entry(client, customer,
                                               other_customer, full_slot):
    entry_id = join(client, customer, full_slot).get_json()["id"]

    resp = client.delete(f"{WAITLIST}/{entry_id}",
                         headers=other_customer["headers"])

    assert resp.status_code == 403
    assert resp.get_json()["error"]["code"] == "forbidden"


def test_staff_can_remove_any_entry(client, customer, staff, full_slot):
    entry_id = join(client, customer, full_slot).get_json()["id"]

    resp = client.delete(f"{WAITLIST}/{entry_id}", headers=staff["headers"])
    assert resp.status_code == 200


def test_remove_requires_login(client, customer, full_slot):
    entry_id = join(client, customer, full_slot).get_json()["id"]
    assert client.delete(f"{WAITLIST}/{entry_id}").status_code == 401


def test_remove_missing_entry(client, customer):
    resp = client.delete(f"{WAITLIST}/9999", headers=customer["headers"])
    assert resp.status_code == 404
    assert resp.get_json()["error"]["code"] == "not_found"


def test_remove_twice_conflicts(client, customer, full_slot):
    entry_id = join(client, customer, full_slot).get_json()["id"]
    client.delete(f"{WAITLIST}/{entry_id}", headers=customer["headers"])

    resp = client.delete(f"{WAITLIST}/{entry_id}", headers=customer["headers"])
    assert resp.status_code == 409


# ---------------------------------------------------------------------------
# POST /waitlist/promote (staff)
# ---------------------------------------------------------------------------

def promote(client, user, day, **extra):
    return client.post(PROMOTE, json={"reservation_date": day,
                                      "slot_id": SLOT, **extra},
                       headers=user["headers"])


def test_promote_first_in_line(client, db, make_user, staff, full_slot):
    first, second = make_user("customer"), make_user("customer")
    first_id = join(client, first, full_slot, party_size=4).get_json()["id"]
    join(client, second, full_slot, party_size=2)

    cancel_booking(db, table_id=3, day=full_slot)  # a 4-seat table opens up
    resp = promote(client, staff, full_slot)

    assert resp.status_code == 201
    body = resp.get_json()
    assert body["waitlist_entry"]["id"] == first_id
    assert body["waitlist_entry"]["status"] == "promoted"
    assert body["reservation"]["user_id"] == first["id"]
    assert body["reservation"]["table_id"] == 3
    assert body["reservation"]["party_size"] == 4

    reservation = db.query(
        "SELECT user_id, table_id, status FROM reservations WHERE id = %s",
        (body["reservation"]["id"],),
    )
    assert reservation == [{"user_id": first["id"], "table_id": 3,
                            "status": "confirmed"}]

    remaining = client.get(WAITLIST, headers=staff["headers"]).get_json()
    assert [e["user_id"] for e in remaining["waitlist"]] == [second["id"]]
    assert remaining["waitlist"][0]["position"] == 1


def test_promote_skips_party_that_does_not_fit(client, db, make_user, staff,
                                               full_slot):
    big, small = make_user("customer"), make_user("customer")
    join(client, big, full_slot, party_size=6)
    small_id = join(client, small, full_slot, party_size=2).get_json()["id"]

    cancel_booking(db, table_id=1, day=full_slot)  # only a 2-seat table opens
    resp = promote(client, staff, full_slot)

    assert resp.status_code == 201
    assert resp.get_json()["waitlist_entry"]["id"] == small_id


def test_promote_uses_smallest_fitting_table(client, db, customer, staff,
                                             full_slot):
    join(client, customer, full_slot, party_size=2)
    cancel_booking(db, table_id=6, day=full_slot)  # 8 seats
    cancel_booking(db, table_id=2, day=full_slot)  # 2 seats

    resp = promote(client, staff, full_slot)
    assert resp.get_json()["reservation"]["table_id"] == 2


def test_promote_to_specific_table(client, db, customer, staff, full_slot):
    join(client, customer, full_slot, party_size=2)
    cancel_booking(db, table_id=2, day=full_slot)
    cancel_booking(db, table_id=6, day=full_slot)

    resp = promote(client, staff, full_slot, table_id=6)

    assert resp.status_code == 201
    assert resp.get_json()["reservation"]["table_id"] == 6


def test_promote_to_booked_table_conflicts(client, db, customer, staff,
                                           full_slot):
    join(client, customer, full_slot)
    cancel_booking(db, table_id=2, day=full_slot)

    resp = promote(client, staff, full_slot, table_id=3)  # still booked
    assert resp.status_code == 409


def test_promote_unknown_table(client, customer, staff, full_slot):
    join(client, customer, full_slot)
    resp = promote(client, staff, full_slot, table_id=999)
    assert resp.status_code == 404


def test_promote_with_nobody_waiting(client, staff, future_date):
    resp = promote(client, staff, future_date)
    assert resp.status_code == 404


def test_promote_with_no_free_table(client, customer, staff, full_slot):
    join(client, customer, full_slot)
    resp = promote(client, staff, full_slot)
    assert resp.status_code == 409


def test_promote_when_no_free_table_is_big_enough(client, db, customer, staff,
                                                  full_slot):
    join(client, customer, full_slot, party_size=8)
    cancel_booking(db, table_id=1, day=full_slot)

    resp = promote(client, staff, full_slot)
    assert resp.status_code == 409


def test_customer_cannot_promote(client, customer, full_slot):
    join(client, customer, full_slot)
    resp = promote(client, customer, full_slot)
    assert resp.status_code == 403


def test_promote_requires_login(client, full_slot):
    resp = client.post(PROMOTE, json={"reservation_date": full_slot,
                                      "slot_id": SLOT})
    assert resp.status_code == 401


@pytest.mark.parametrize("payload", [
    None,
    {"slot_id": SLOT},
    {"reservation_date": "2099-01-01"},
    {"reservation_date": "bad", "slot_id": SLOT},
    {"reservation_date": "2099-01-01", "slot_id": SLOT, "table_id": "3"},
    {"reservation_date": "2099-01-01", "slot_id": SLOT, "table_id": 0},
])
def test_promote_bad_input(client, staff, payload):
    resp = client.post(PROMOTE, json=payload, headers=staff["headers"])
    assert resp.status_code == 400


def test_promoted_entry_cannot_be_removed(client, db, customer, staff,
                                          full_slot):
    entry_id = join(client, customer, full_slot).get_json()["id"]
    cancel_booking(db, table_id=1, day=full_slot)
    promote(client, staff, full_slot)

    resp = client.delete(f"{WAITLIST}/{entry_id}", headers=customer["headers"])
    assert resp.status_code == 409
