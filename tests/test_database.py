# tests/test_database.py
from unittest.mock import Mock

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.database import get_db
from app.main import app


def test_create_event_rolls_back_when_commit_fails():
    mock_db = Mock()

    # Simulate a database failure during commit.
    mock_db.commit.side_effect = SQLAlchemyError("Simulated database failure")

    def override_get_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_get_db

    try:
        # Do not use a context manager: that would trigger
        # the application lifespan and its development DB setup.
        client = TestClient(
            app,
            raise_server_exceptions=False,
        )

        response = client.post(
            "/events/",
            json={
                "name": "Python Conference",
                "date": "2027-05-20T10:00:00+04:00",
                "capacity": 100,
            },
        )

    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 500
    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()
    mock_db.rollback.assert_called_once()


from sqlalchemy.exc import IntegrityError


def test_registration_rolls_back_on_integrity_error():
    mock_db = Mock()

    mock_event = Mock()
    mock_event.id = 1
    mock_event.capacity = 10

    # First query: event exists.
    event_result = Mock()
    event_result.scalar_one_or_none.return_value = mock_event

    # Second query: participant is not registered.
    registration_result = Mock()
    registration_result.scalar_one_or_none.return_value = None

    mock_db.execute.side_effect = [
        event_result,
        registration_result,
    ]

    # No existing registrations.
    mock_db.scalar.return_value = 0

    # Simulate a database constraint violation on commit.
    mock_db.commit.side_effect = IntegrityError(
        "INSERT",
        {},
        Exception("Unique constraint violation"),
    )

    def override_get_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_get_db

    try:
        client = TestClient(
            app,
            raise_server_exceptions=False,
        )

        response = client.post(
            "/events/1/registrations",
            json={
                "name": "Alice",
                "email": "alice@example.com",
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 409
    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()
    mock_db.rollback.assert_called_once()
