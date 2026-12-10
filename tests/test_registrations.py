# tests/test_registrations.py
def create_event(client, capacity=2):
    response = client.post(
        "/events/",
        json={
            "name": "Python Conference",
            "date": "2027-05-20T10:00:00+04:00",
            "capacity": capacity,
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_register_participant(client):
    event_id = create_event(client)

    response = client.post(
        f"/events/{event_id}/registrations",
        json={
            "name": "Alice",
            "email": "alice@example.com",
        },
    )

    assert response.status_code == 201

    data = response.json()
    assert data["name"] == "Alice"
    assert data["email"] == "alice@example.com"
    assert data["event_id"] == event_id


def test_register_for_nonexistent_event(client):
    response = client.post(
        "/events/999999/registrations",
        json={
            "name": "Alice",
            "email": "alice@example.com",
        },
    )

    assert response.status_code == 404


def test_duplicate_registration(client):
    event_id = create_event(client)

    payload = {
        "name": "Alice",
        "email": "alice@example.com",
    }

    first_response = client.post(
        f"/events/{event_id}/registrations",
        json=payload,
    )

    second_response = client.post(
        f"/events/{event_id}/registrations",
        json=payload,
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409


def test_registration_when_event_is_full(client):
    event_id = create_event(client, capacity=1)

    first_response = client.post(
        f"/events/{event_id}/registrations",
        json={
            "name": "Alice",
            "email": "alice@example.com",
        },
    )

    second_response = client.post(
        f"/events/{event_id}/registrations",
        json={
            "name": "Bob",
            "email": "bob@example.com",
        },
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409
    assert second_response.json()["detail"] == "Event is full"


def test_invalid_email(client):
    event_id = create_event(client)

    response = client.post(
        f"/events/{event_id}/registrations",
        json={
            "name": "Alice",
            "email": "not-an-email",
        },
    )

    assert response.status_code == 422


def test_duplicate_email_with_different_case(client):
    event_id = create_event(client)

    first_response = client.post(
        f"/events/{event_id}/registrations",
        json={
            "name": "Alice",
            "email": "Alice@example.com",
        },
    )

    second_response = client.post(
        f"/events/{event_id}/registrations",
        json={
            "name": "Alice",
            "email": "alice@example.com",
        },
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409


from concurrent.futures import ThreadPoolExecutor
from threading import Barrier


def test_concurrent_registrations_for_last_seat(client):
    event_id = create_event(client, capacity=1)

    # Both requests wait here until they're ready to start.
    barrier = Barrier(2)

    def register(name, email):
        barrier.wait()

        return client.post(
            f"/events/{event_id}/registrations",
            json={
                "name": name,
                "email": email,
            },
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        future_alice = executor.submit(register, "Alice", "alice@example.com")
        future_bob = executor.submit(register, "Bob", "bob@example.com")

        responses = [
            future_alice.result(),
            future_bob.result(),
        ]

    statuses = sorted(response.status_code for response in responses)

    # Exactly one participant should get the last seat.
    assert statuses == [201, 409]

    # Verify the final database state.
    event_response = client.get(f"/events/{event_id}")

    assert event_response.status_code == 200

    data = event_response.json()
    assert data["registered_count"] == 1
    assert data["remaining_spaces"] == 0


def test_register_with_empty_name(client):
    event_id = create_event(client)

    response = client.post(
        f"/events/{event_id}/registrations",
        json={
            "name": "   ",
            "email": "alice@example.com",
        },
    )

    assert response.status_code == 422
