# tests/test_events.py
def test_create_event(client):
    response = client.post(
        "/events/",
        json={
            "name": "Python Conference",
            "date": "2027-05-20T10:00:00+04:00",
            "capacity": 100,
        },
    )

    assert response.status_code == 201

    data = response.json()
    assert data["name"] == "Python Conference"
    assert data["capacity"] == 100
    assert "id" in data


def test_create_event_with_zero_capacity(client):
    response = client.post(
        "/events/",
        json={
            "name": "Python Conference",
            "date": "2027-05-20T10:00:00+04:00",
            "capacity": 0,
        },
    )

    assert response.status_code == 422


def test_create_event_with_empty_name(client):
    response = client.post(
        "/events/",
        json={
            "name": "   ",
            "date": "2027-05-20T10:00:00+04:00",
            "capacity": 100,
        },
    )

    assert response.status_code == 422


def test_create_event_without_timezone(client):
    response = client.post(
        "/events/",
        json={
            "name": "Python Conference",
            "date": "2027-05-20T10:00:00",
            "capacity": 100,
        },
    )

    assert response.status_code == 422


def test_get_nonexistent_event(client):
    response = client.get("/events/999999")

    assert response.status_code == 404


def test_get_event_details(client):
    create_response = client.post(
        "/events/",
        json={
            "name": "Python Conference",
            "date": "2027-05-20T10:00:00+04:00",
            "capacity": 100,
        },
    )

    event_id = create_response.json()["id"]

    response = client.get(f"/events/{event_id}")

    assert response.status_code == 200

    data = response.json()
    assert data["name"] == "Python Conference"
    assert data["registered_count"] == 0
    assert data["remaining_spaces"] == 100
