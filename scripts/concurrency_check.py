# scripts/concurrency_check.py
import json
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE_URL = "http://127.0.0.1:8000"


def post(url, data):
    request = Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(request) as response:
            return response.status, json.loads(response.read())
    except HTTPError as error:
        return error.code, json.loads(error.read())


# Create an event with one available seat.
event_status, event = post(
    f"{BASE_URL}/events/",
    {
        "name": "Concurrency Test",
        "date": "2026-12-20T18:00:00+04:00",
        "capacity": 1,
    },
)

print("Event creation:", event_status)

event_id = event["id"]


def register(email):
    status, _ = post(
        f"{BASE_URL}/events/{event_id}/registrations",
        {
            "name": "Test Participant",
            "email": email,
        },
    )
    return status


# Send two registrations concurrently.
with ThreadPoolExecutor(max_workers=2) as executor:
    results = list(
        executor.map(
            register,
            ["alice@example.com", "bob@example.com"],
        )
    )

print("Registration results:", results)

assert sorted(results) == [201, 409], (
    f"Expected one success and one conflict, got {results}"
)

print("Concurrency test passed!")
