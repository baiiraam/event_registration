# Event Registration API

A RESTful API built with **FastAPI, PostgreSQL, and SQLAlchemy** for managing events and participant registrations.

The application supports event creation, participant registration, duplicate prevention, capacity enforcement, and event information retrieval. It uses PostgreSQL transactions and row-level locking to protect event capacity when multiple registration requests arrive concurrently.

## Features

- Create events with a name, date, and registration capacity.
- Register participants for existing events.
- Validate participant information and email addresses.
- Prevent duplicate registrations for the same event.
- Enforce event capacity under concurrent requests.
- Retrieve event details, including registration counts and remaining spaces.
- Persist data in PostgreSQL.
- Automated tests covering API behavior, database operations, and concurrency.

## Technology Stack

| Component | Technology |
|---|---|
| Language | Python 3.12 |
| API framework | FastAPI |
| Database | PostgreSQL 17 |
| ORM | SQLAlchemy 2.0 |
| Validation | Pydantic |
| Database driver | Psycopg |
| Dependency management | uv |
| Containerization | Docker Compose |
| Testing | pytest, HTTPX, pytest-cov |
| Code quality | Ruff |

## Project Structure

```text
event_registration_api/
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── database.py
│   ├── models.py
│   ├── schemas.py
│   └── routers/
│       ├── __init__.py
│       └── events.py
├── tests/
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_database.py
│   ├── test_events.py
│   ├── test_registrations.py
│   └── concurrency_check.py
├── docker-compose.yml
├── pyproject.toml
├── uv.lock
├── .env.example
├── .gitignore
└── README.md
```

## Getting Started

### Prerequisites

- Python 3.12
- Docker and Docker Compose
- uv

### 1. Clone the repository

```bash
git clone <repository-url>
cd event_registration_api
```

### 2. Configure environment variables

Create a local `.env` file using the example:

```bash
cp .env.example .env
```

On Windows Command Prompt, use:

```cmd
copy .env.example .env
```

Configure the database connection:

```env
DATABASE_URL=postgresql+psycopg://event_user:event_password@localhost:5432/event_db
TEST_DATABASE_URL=postgresql+psycopg://event_user:event_password@localhost:5432/event_test_db
```

The test database must be separate from the development database.

### 3. Start PostgreSQL

```bash
docker compose up -d
```

The Docker Compose configuration starts PostgreSQL and uses a persistent volume for database storage.

### 4. Create the test database

The test database is used by the automated test suite.

Connect to PostgreSQL:

```bash
docker exec -it event_registration_db psql -U event_user -d event_db
```

Create the database:

```sql
CREATE DATABASE event_test_db;
```

Exit:

```sql
\q
```

### 5. Install dependencies

```bash
uv sync
```

### 6. Start the API

```bash
uv run uvicorn app.main:app --reload
```

The API will be available at:

```text
http://127.0.0.1:8000
```

Interactive API documentation:

```text
http://127.0.0.1:8000/docs
```

Health check:

```text
http://127.0.0.1:8000/health
```

## API Endpoints

### 1. Create an event

**POST** `/events/`

Creates a new event.

Request:

```json
{
  "name": "Python Conference",
  "date": "2027-05-20T10:00:00+04:00",
  "capacity": 100
}
```

Successful response: `201 Created`

Validation includes:
- Event name must not be empty.
- Event name cannot exceed 255 characters.
- Capacity must be greater than zero.
- Event date must include timezone information.

### 2. Register a participant

**POST** `/events/{event_id}/registrations`

Registers a participant for an existing event.

Request:

```json
{
  "name": "Alice",
  "email": "alice@example.com"
}
```

Successful response: `201 Created`

Possible error responses:

| Status | Description |
|---|---|
| 404 | Event does not exist |
| 409 | Participant already registered |
| 409 | Event has reached its capacity |
| 409 | Database constraint conflict |
| 422 | Invalid request data |

### 3. Retrieve event details

**GET** `/events/{event_id}`

Returns event information and registration statistics.

Example response:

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

Returns `404 Not Found` if the event does not exist.

## Database Design

The application uses two relational tables:

**Events**
- `id`: Primary key.
- `name`: Event name.
- `date`: Timezone-aware event date.
- `capacity`: Maximum number of participants.
- `created_at`: Record creation timestamp.

**Registrations**
- `id`: Primary key.
- `event_id`: Foreign key referencing the event.
- `name`: Participant name.
- `email`: Participant email.
- `created_at`: Record creation timestamp.

A unique database constraint on `(event_id, email)` prevents the same email address from being registered more than once for an event.

The `event_id` foreign key establishes the relationship between events and registrations.

## Concurrency Handling

A critical requirement is preventing an event from exceeding its registration capacity when multiple requests arrive simultaneously.

A simple approach of counting registrations and then inserting a new record is insufficient under concurrent execution.

For example, consider an event with one remaining seat. Two requests could independently read the same registration count and both conclude that a seat is available.

This creates a race condition.

### Implemented solution

The registration operation uses PostgreSQL's row-level locking through SQLAlchemy's `SELECT ... FOR UPDATE`.

The transaction follows this sequence:

1. Acquire a row-level lock on the requested event.
2. Verify that the event exists.
3. Check whether the participant is already registered.
4. Count existing registrations.
5. Compare the registration count against event capacity.
6. Insert the registration if a seat is available.
7. Commit the transaction and release the lock.

Concurrent registration requests for the same event must wait for the transaction holding the event lock to finish.

Under PostgreSQL's default `READ COMMITTED` isolation level, the subsequent count query sees registrations committed by earlier transactions.

The unique `(event_id, email)` constraint provides an additional database-level guarantee against duplicate registrations.

If a transaction fails, it is rolled back.

### Concurrency testing

The test suite includes a concurrent registration test in which two participants attempt to register for an event with only one available seat.

The expected result is:
- One successful registration (`201 Created`).
- One rejected registration (`409 Conflict`).
- Exactly one participant registered in the database.

## Testing

The project uses pytest and a dedicated PostgreSQL test database.

Run the complete test suite:

```bash
uv run pytest -v
```

Run tests with coverage:

```bash
uv run pytest --cov=app --cov-report=term-missing
```

The tests cover:

- Event creation and retrieval.
- Input validation.
- Registration and duplicate prevention.
- Event capacity enforcement.
- Concurrent registration attempts.
- Database integrity errors.
- Transaction rollback behavior.
- Health check endpoint.

The test suite uses real PostgreSQL integration tests for database behavior and mocks for selected database failure scenarios.

**Important:** The test fixtures reset database tables between tests. Never configure `TEST_DATABASE_URL` to point to a database containing production or development data.

## Scaling Considerations: 100,000 Registrations per Minute

A throughput of 100,000 registrations per minute corresponds to approximately **1,667 registration requests per second**.

The current implementation focuses on correctness and transactional consistency. It has not been benchmarked to demonstrate that it can sustain this throughput.

Supporting this workload would require additional architectural and infrastructure improvements.

### 1. Horizontal application scaling

Deploy multiple stateless FastAPI application instances behind a load balancer.

This allows incoming requests to be distributed across application instances rather than relying on a single process.

### 2. Database optimization

The database would need to be optimized for high-throughput transactional workloads.

Potential improvements include:
- Connection pooling and connection pool management.
- PgBouncer for connection pooling.
- Query optimization and appropriate indexing.
- Database monitoring and performance analysis.
- Read replicas for suitable read-heavy workloads.

### 3. Asynchronous processing

Introduce a message broker such as Kafka or RabbitMQ to decouple request acceptance from registration processing.

A possible architecture:

```text
Clients
   |
   v
Load Balancer
   |
   v
FastAPI Instances
   |
   v
Message Broker
   |
   v
Registration Workers
   |
   v
PostgreSQL
```

The API could acknowledge accepted requests with `202 Accepted`, while background workers process registration requests.

The system would need a registration status mechanism so clients can determine whether their registration was confirmed or rejected.

Capacity enforcement must remain atomic. Introducing a queue does not, by itself, prevent overbooking.

### 4. Idempotency

Introduce idempotency keys to protect against duplicate processing when clients retry requests because of network failures or timeouts.

### 5. Database contention

The current row-level locking strategy serializes registration transactions for the same event.

For events receiving very high registration traffic, this event-level lock may become a bottleneck.

Potential alternatives include atomic conditional database updates, carefully designed reservation mechanisms, or partitioning workloads across independently managed capacity pools.

Any alternative must preserve the invariant that confirmed registrations never exceed event capacity.

### 6. Load testing and observability

Before claiming support for the target throughput, conduct load testing with tools such as Locust or k6.

Measure:
- Requests per second.
- Response latency (p50, p95, p99).
- Error rate.
- Database connection utilization.
- Lock contention.
- Queue processing latency.

Use monitoring and distributed tracing to identify bottlenecks and validate performance under realistic traffic.

---

## Limitations

- The current implementation has not been benchmarked for 100,000 registrations per minute.
- The current concurrency strategy serializes registrations for the same event.
- Database schema creation uses SQLAlchemy `create_all`; a production deployment should use a migration tool such as Alembic.
- Authentication, authorization, and rate limiting are outside the current assignment scope.

## License

This project was developed as a technical assignment.
