A little reminder: The tests will not work until you spin up a database (run docker compose).  

# Event Registration API

A RESTful API built with **FastAPI, PostgreSQL, and SQLAlchemy** for managing events and participant registrations.

Supports event creation, participant registration, duplicate prevention, capacity enforcement, and event info retrieval. Uses PostgreSQL row-level locking to protect event capacity under concurrent registration requests.

## Tech Stack

| Component | Technology |
|---|---|
| Language | Python 3.12 |
| API framework | FastAPI |
| Database | PostgreSQL 17 |
| ORM | SQLAlchemy 2.0 |
| Validation | Pydantic |
| DB driver | Psycopg |
| Dependency management | uv |
| Containerization | Docker Compose |
| Testing | pytest, HTTPX |
| Code quality | Ruff |

## Project Structure

```text
event_registration_api/
├── app/
│   ├── main.py
│   ├── database.py
│   ├── models.py
│   ├── schemas.py
│   └── routers/
│       └── events.py
├── scripts/
│   └── concurrency_check.py   # manual end-to-end concurrency check
├── tests/
│   ├── conftest.py
│   ├── test_database.py
│   ├── test_events.py
│   ├── test_registrations.py
│   └── test_setup.py
├── docker-compose.yml
├── pyproject.toml
├── uv.lock
├── .env.example
└── README.md
```

## Getting Started

### Prerequisites

Python 3.12, Docker + Docker Compose, uv.

### 1. Clone and configure

```bash
git clone <repository-url>
cd event_registration_api
cp .env.example .env
```

`.env`:

```env
DATABASE_URL=postgresql+psycopg://event_user:event_password@localhost:5432/event_db
TEST_DATABASE_URL=postgresql+psycopg://event_user:event_password@localhost:5432/event_test_db
```

### 2. Start PostgreSQL

```bash
docker compose up -d
```

### 3. Create the test database

```bash
docker exec -it event_registration_db psql -U event_user -d event_db
```

```sql
CREATE DATABASE event_test_db;
\q
```

### 4. Install dependencies and run

```bash
uv sync
uv run uvicorn app.main:app --reload
```

- API: http://127.0.0.1:8000
- Docs: http://127.0.0.1:8000/docs
- Health: http://127.0.0.1:8000/health

## API Endpoints

### 1. Create an event — `POST /events/`

```json
{
  "name": "Python Conference",
  "date": "2027-05-20T10:00:00+04:00",
  "capacity": 100
}
```

`201 Created`. Validation: non-empty name (≤255 chars), `capacity > 0`, date must include timezone.

### 2. Register a participant — `POST /events/{event_id}/registrations`

```json
{
  "name": "Alice",
  "email": "alice@example.com"
}
```

`201 Created`.

| Status | Description |
|---|---|
| 404 | Event does not exist |
| 409 | Participant already registered |
| 409 | Event has reached capacity |
| 422 | Invalid request data |

### 3. Retrieve event details — `GET /events/{event_id}`

```json
{
  "id": 1,
  "name": "Python Conference",
  "date": "2027-05-20T10:00:00+04:00",
  "capacity": 100,
  "registered_count": 35,
  "remaining_spaces": 65
}
```

`404 Not Found` if the event does not exist.

## Database Design

**Events:** `id`, `name`, `date`, `capacity`, `created_at`.

**Registrations:** `id`, `event_id` (FK), `name`, `email`, `created_at`.

- `UniqueConstraint(event_id, email)` prevents duplicate registrations.
- `CheckConstraint(capacity > 0)` enforces positive capacity at the DB level.

## Concurrency Handling

A naive "count then insert" approach is unsafe: two requests can both read the same count and both conclude a seat is available.

### Implemented solution

The registration endpoint uses PostgreSQL row-level locking via `SELECT ... FOR UPDATE` on the event row. The transaction:

1. Locks the event row.
2. Verifies the event exists.
3. Checks for duplicate email.
4. Counts existing registrations.
5. Compares count against capacity.
6. Inserts the registration if a seat is free.
7. Commits and releases the lock.

Concurrent registrations for the same event are serialized by the lock. The `(event_id, email)` unique constraint is a second line of defense against duplicates.

### How to verify the race condition

The pytest suite (`tests/test_registrations.py::test_concurrent_registrations_for_last_seat`) covers the basic case. For a true end-to-end check against a running server:

```bash
# terminal 1
uv run uvicorn app.main:app

# terminal 2
python scripts/concurrency_check.py
```

The script creates an event with capacity 1, fires two concurrent registration requests, and asserts the result is exactly one `201` and one `409`.

## Testing

```bash
uv run pytest -v
```

Tests cover event creation/retrieval, input validation, registration, duplicate prevention, capacity enforcement, transaction rollback, and the health check. Fixtures reset the test database between tests — **never point `TEST_DATABASE_URL` at a real database**.

## Answers to the Two Questions

### Q1: What happens if two people try to register for the last seat at the same time?

The registration endpoint acquires a row-level lock on the event (`SELECT ... FOR UPDATE`) before checking capacity. One request acquires the lock first, sees `registered_count == capacity - 1`, inserts the registration, commits, and releases the lock with a `201 Created`. The second request then acquires the lock, sees `registered_count == capacity`, and returns `409 Conflict` without inserting. This is enforced at the database level, not in application memory, so it holds across multiple app instances. The `(event_id, email)` unique constraint provides an additional guarantee against duplicate registrations even if the capacity check were bypassed.

### Q2: What breaks first with 100,000 registrations in one minute, and how would you fix it?

100,000/min ≈ 1,667 requests/second. The first problem is **lock contention on a single event row**: because `SELECT ... FOR UPDATE` serializes every registration for a given event, all requests for one popular event queue on a single row. The SQLAlchemy connection pool (default `pool_size=5, max_overflow=10`) exhausts almost immediately, and requests begin timing out before the database is meaningfully loaded. I would address this in layers: (1) pool tuning and PgBouncer in front of Postgres to absorb connection churn; (2) horizontal scaling of stateless FastAPI instances behind a load balancer; (3) for extreme cases, replace the per-event lock with an atomic conditional `UPDATE` on a `remaining_seats` counter, which avoids holding a row lock for the whole transaction; (4) if the workload is still too large for a single Postgres row, shard capacity across multiple "seat pool" rows. Introducing a message queue (Kafka/RabbitMQ) would help with burst absorption and idempotency, but it does not by itself remove the contention — capacity enforcement must remain atomic regardless of the queue.

## Limitations

- Not benchmarked for 100,000 registrations/minute.
- Row-level locking serializes registrations per event; the lock is the throughput ceiling.
- Email normalization is enforced in application code only (the DB unique constraint is case-sensitive).
- Schema is created via `create_all`; production should use Alembic.
- Auth, rate limiting, and idempotency keys are out of scope.

## License

Developed as a technical assignment.
