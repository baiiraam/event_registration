# 🏗️ Architecture and Developer Guide

This document provides an in-depth explanation of the codebase, system design, and request workflows for the **Event Registration API**.

## 1. High-Level Architecture
The application follows a standard layered architecture, separating concerns into routing, validation, business logic, and data access.

*   **Presentation Layer**: FastAPI routers handling HTTP requests and responses.
*   **Validation Layer**: Pydantic schemas ensuring data integrity before it reaches the business logic.
*   **Business Logic Layer**: FastAPI endpoint functions orchestrating the flow, enforcing rules, and handling exceptions.
*   **Data Access Layer**: SQLAlchemy ORM managing database sessions, models, and transactions.
*   **Database Layer**: PostgreSQL 17, enforcing data integrity via constraints and managing concurrency via row-level locks.

---

## 2. Codebase Breakdown

### 2.1. Application Entry (`app/main.py`)
*   **Lifespan Management**: Uses FastAPI's `lifespan` context manager to execute startup and shutdown events. On startup, it automatically creates database tables (`Base.metadata.create_all`).
*   **Routing**: Includes the main `events` router.
*   **Health Check**: Exposes a `/health` endpoint for infrastructure monitoring (e.g., Kubernetes liveness probes).

### 2.2. Database Configuration (`app/database.py`)
*   **Settings Management**: Uses `pydantic-settings` to load the `DATABASE_URL` from environment variables (`.env` file).
*   **Engine & Session**: Configures the SQLAlchemy engine with `pool_pre_ping=True` to automatically detect and discard stale database connections. The `SessionLocal` factory creates isolated sessions for each request.

### 2.3. Data Models (`app/models.py`)
Defines the database schema using SQLAlchemy 2.0 Mapped syntax.
*   **`Event` Model**: Represents the event. Includes a `CheckConstraint` to ensure `capacity > 0` at the database level.
*   **`Registration` Model**: Represents a participant. Includes a `UniqueConstraint` on `(event_id, email)` to prevent duplicate registrations at the database level, acting as a fail-safe if the application logic is bypassed.
*   **Relationships**: Configured with `cascade="all, delete-orphan"` so deleting an event automatically cleans up its registrations.

### 2.4. Validation Schemas (`app/schemas.py`)
Uses Pydantic to validate incoming payloads.
*   **Strict Typing**: Uses `EmailStr` for automatic email format validation.
*   **Custom Validators**:
    *   `validate_name`: Strips whitespace and rejects empty strings (prevents names like `"   "`).
    *   `validate_date_timezone`: Ensures the event date includes timezone information, preventing ambiguous scheduling.

### 2.5. Business Logic & Routing (`app/routers/events.py`)
Contains the core API endpoints.
*   **Transaction Management**: Every endpoint wraps database operations in `try...except` blocks. If an error occurs, `db.rollback()` is called to ensure no partial data is committed.
*   **Concurrency Control**: The registration endpoint uses `select(...).with_for_update()` to acquire a **PostgreSQL row-level lock** on the event row, serializing concurrent requests.

---

## 3. System Workflows

### 3.1. General Request Lifecycle
1.  **Client** sends an HTTP request to the FastAPI server.
2.  **FastAPI** matches the route and parses the path/query parameters.
3.  **Pydantic** validates the request body against the defined `schemas.py`. If invalid, it immediately returns a `422 Unprocessable Entity`.
4.  **Dependency Injection** provides a fresh SQLAlchemy `Session` (`get_db`).
5.  **Router Function** executes the business logic, interacting with the database.
6.  **Database** processes the query/transaction and returns the result.
7.  **FastAPI** serializes the ORM model into a JSON response using the `response_model` schema and returns it to the client.

### 3.2. Registration Workflow (Concurrency-Safe)
The most critical workflow is registering a participant, as it must handle race conditions (e.g., two users trying to claim the last seat simultaneously).

```mermaid
sequenceDiagram
    participant Client
    participant FastAPI
    participant PostgreSQL

    Client->>FastAPI: POST /events/{id}/registrations
    FastAPI->>PostgreSQL: BEGIN TRANSACTION
    FastAPI->>PostgreSQL: SELECT event WHERE id = ? FOR UPDATE
    Note over PostgreSQL: Row-level lock acquired. <br/>Other requests for this event will WAIT here.

    alt Event Not Found
        PostgreSQL-->>FastAPI: NULL
        FastAPI-->>Client: 404 Not Found
    else Event Exists
        FastAPI->>PostgreSQL: Check for existing email
        alt Email Exists
            FastAPI-->>Client: 409 Conflict (Duplicate)
        else Email is New
            FastAPI->>PostgreSQL: COUNT registrations for event
            alt Count >= Capacity
                FastAPI-->>Client: 409 Conflict (Event Full)
            else Seats Available
                FastAPI->>PostgreSQL: INSERT new registration
                FastAPI->>PostgreSQL: COMMIT (Releases Lock)
                FastAPI-->>Client: 201 Created
            end
        end
    end
```

**Step-by-Step Breakdown:**
1.  **Lock Acquisition**: The API queries the `Event` table using `FOR UPDATE`. This places an exclusive lock on that specific row.
2.  **Existence Check**: If the event doesn't exist, it aborts and returns `404`.
3.  **Duplicate Check**: Normalizes the email (lowercase, stripped) and checks if it already exists for this event.
4.  **Capacity Check**: Counts the current registrations. Because the row is locked, no other transaction can insert a registration and change this count until the current transaction finishes.
5.  **Insertion & Commit**: If a seat is available, the registration is inserted, and the transaction is committed. The commit automatically releases the `FOR UPDATE` lock.
6.  **Queue Processing**: The next waiting request in the queue acquires the lock and repeats the process, now seeing the updated capacity.

---

## 4. Testing Strategy

The project utilizes `pytest` with a strict isolation strategy to ensure tests do not interfere with each other or the development database.

*   **Database Isolation**: The `conftest.py` fixture reads `TEST_DATABASE_URL`. It includes a safety check to ensure the database name contains the word `"test"` to prevent accidental destruction of production/dev data.
*   **Teardown/Setup**: The `clean_database` fixture drops and recreates all tables before and after every test, guaranteeing a pristine state.
*   **Mocking DB Failures**: `test_database.py` uses `unittest.mock` to simulate `SQLAlchemyError` and `IntegrityError` during the `commit()` phase, verifying that the application correctly triggers `db.rollback()` and returns `500` or `409` without leaking corrupted state.
*   **Concurrency Testing**: `test_concurrent_registrations_for_last_seat` uses Python's `ThreadPoolExecutor` and `threading.Barrier` to fire two HTTP requests at the exact same millisecond, mathematically proving that the row-level lock prevents double-booking.

---

## 5. Design Decisions & Trade-offs

| Decision | Rationale | Trade-off / Limitation |
| :--- | :--- | :--- |
| **Row-Level Locking (`FOR UPDATE`)** | Guarantees 100% accuracy for capacity limits under heavy concurrency without complex application-level caching. | Creates a throughput bottleneck for extremely popular events (e.g., 100k registrations in 1 minute) as requests queue on a single DB row. |
| **DB-Level Constraints** | `UniqueConstraint` and `CheckConstraint` act as the ultimate source of truth. | Requires careful handling of `IntegrityError` in the application layer to return user-friendly `409` errors instead of `500`. |
| **Application-Level Email Normalization** | Emails are lowercased in Python before saving. | The DB constraint is case-sensitive. If a future service bypasses the API and writes directly to the DB, duplicates with different casing could occur. |
| **`create_all` for Schema** | Simplifies local development and testing setup. | Not suitable for production. Production deployments must use a migration tool like **Alembic** to handle schema changes safely. |

---
\
\
\-
# Codebase walkthrough

---

### 1. Application Entry Point: `app/main.py`

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.database import Base, engine
from app.routers import events
```
*   **Lines 1-4:** Imports the async context manager for handling app startup/shutdown, the core `FastAPI` class, the SQLAlchemy `Base` metadata and `engine` (to create tables), and the `events` router.

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield
```
*   **Lines 6-9:** Defines a `lifespan` context manager. When the FastAPI app starts up (before the `yield`), it executes `Base.metadata.create_all`, which automatically creates the database tables based on the SQLAlchemy models. The `yield` pauses execution until the app is shut down.

```python
app = FastAPI(
    title="Event Registration API",
    description="An API for creating events and managing participant registrations.",
    version="1.0.0",
    lifespan=lifespan,
)
app.include_router(events.router)
```
*   **Lines 11-18:** Instantiates the FastAPI application with metadata (used for Swagger UI docs) and attaches the `lifespan` function. Line 18 mounts the `events` router, making all its endpoints available.

```python
@app.get("/health")
def health_check():
    return {"status": "healthy"}
```
*   **Lines 20-22:** A simple endpoint for infrastructure monitoring (like Kubernetes liveness probes) to verify the API is running.

---

### 2. Database Configuration: `app/database.py`

```python
from collections.abc import Generator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
```
*   **Lines 1-4:** Imports for type hinting, environment variable management (`pydantic_settings`), and SQLAlchemy core/ORM components.

```python
class Settings(BaseSettings):
    DATABASE_URL: str
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )
settings = Settings()
```
*   **Lines 6-14:** Defines a Pydantic settings class that automatically reads the `DATABASE_URL` from a `.env` file. `extra="ignore"` prevents errors if the `.env` file contains other unrelated variables. Line 14 instantiates it.

```python
engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)
```
*   **Lines 16-24:** Creates the SQLAlchemy `engine` (the connection pool to Postgres). `pool_pre_ping=True` ensures stale/dropped connections are refreshed before use. `SessionLocal` is a factory that creates new database sessions. `autoflush=False` gives us manual control over when SQL statements are sent to the DB.

```python
class Base(DeclarativeBase):
    pass

def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```
*   **Lines 26-34:** `Base` is the foundation class for all SQLAlchemy models. `get_db` is a FastAPI dependency that provides a database session to the request. It guarantees that the session is closed (`finally: db.close()`) even if an error occurs during the request.

---

### 3. Data Models: `app/models.py`

```python
from datetime import datetime
from sqlalchemy import (BigInteger, CheckConstraint, DateTime, ForeignKey,
                        Integer, String, UniqueConstraint, func)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base
```
*   **Lines 1-4:** Imports for data types, database constraints, and ORM mapping tools.

```python
class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
         CheckConstraint("capacity > 0", name="check_positive_capacity"),
    )
```
*   **Lines 6-11:** Defines the `Event` table. `__table_args__` enforces a database-level rule: an event's capacity can never be zero or negative.

```python
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```
*   **Lines 12-17:** Defines the columns. `BigInteger` allows for massive IDs. `DateTime(timezone=True)` ensures Postgres stores the exact timezone. `server_default=func.now()` tells Postgres to automatically insert the current timestamp upon creation.

```python
    registrations: Mapped[list["Registration"]] = relationship(
        back_populates="event",
        cascade="all, delete-orphan",
    )
```
*   **Lines 18-21:** Sets up a relationship to the `Registration` model. `cascade="all, delete-orphan"` means if an `Event` is deleted from the DB, all its `Registration` rows are automatically deleted too.

```python
class Registration(Base):
    __tablename__ = "registrations"
    __table_args__ = (
         UniqueConstraint("event_id", "email", name="unique_event_email"),
    )
```
*   **Lines 23-28:** Defines the `Registration` table. The `UniqueConstraint` is a critical safety net: the database itself will reject any attempt to insert the same email for the same event twice, even if the Python code has a bug.

```python
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    event: Mapped["Event"] = relationship(back_populates="registrations")
```
*   **Lines 29-35:** Defines the columns and the reverse relationship back to the `Event` model.

---

### 4. Validation Schemas: `app/schemas.py`

```python
from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
```
*   **Lines 1-2:** Imports Pydantic tools for data validation.

```python
class EventCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    date: datetime
    capacity: int = Field(gt=0)
```
*   **Lines 4-7:** Defines the expected JSON payload for creating an event. `Field(gt=0)` ensures capacity is strictly greater than 0.

```python
    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Event name cannot be empty.")
        return value
```
*   **Lines 9-15:** A custom validator. If a user sends `{"name": "   "}`, `strip()` turns it into `""`, and the validator raises an error. This prevents "empty" names from bypassing the `min_length=1` check.

```python
    @field_validator("date")
    @classmethod
    def validate_date_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Event date must include timezone information.")
        return value
```
*   **Lines 17-22:** Ensures the client sends a timezone-aware date (e.g., `2027-05-20T10:00:00+04:00`), preventing scheduling ambiguities.

```python
class RegistrationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    # ... (similar name validator as above) ...
```
*   **Lines 24-33:** Defines the registration payload. `EmailStr` automatically validates that the email format is correct (e.g., contains `@`).

```python
class EventResponse(BaseModel):
    id: int
    name: str
    date: datetime
    capacity: int
    registered_count: int
    remaining_spaces: int
    model_config = ConfigDict(from_attributes=True)
```
*   **Lines 35-43:** Defines the JSON structure returned to the client. `from_attributes=True` (formerly `orm_mode`) tells Pydantic to read data directly from SQLAlchemy ORM objects instead of dictionaries.

---

### 5. Business Logic & Routing: `app/routers/events.py`

```python
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Event, Registration
from app.schemas import EventCreate, EventResponse, RegistrationCreate

router = APIRouter(prefix="/events", tags=["Events"])
```
*   **Lines 1-9:** Imports and router initialization. All endpoints here will automatically be prefixed with `/events`.

#### Endpoint 1: Create Event
```python
@router.post("/", status_code=status.HTTP_201_CREATED)
def create_event(event_data: EventCreate, db: Session = Depends(get_db)):
    event = Event(name=event_data.name, date=event_data.date, capacity=event_data.capacity)
    try:
        db.add(event)
        db.commit()
        db.refresh(event)
        return event
    except Exception:
        db.rollback()
        raise
```
*   **Lines 11-22:** Receives validated `event_data`. Creates an ORM object, adds it to the session, and commits. If *any* exception occurs (e.g., DB connection drops), it rolls back the transaction to prevent partial data corruption and re-raises the error (which FastAPI turns into a 500 error).

#### Endpoint 2: Register Participant (The Concurrency-Safe Logic)
```python
@router.post("/{event_id}/registrations", status_code=status.HTTP_201_CREATED)
def register_participant(event_id: int, registration_data: RegistrationCreate, db: Session = Depends(get_db)):
    try:
        # 1. LOCK THE ROW
        event = db.execute(
            select(Event).where(Event.id == event_id).with_for_update()
        ).scalar_one_or_none()
```
*   **Lines 24-31:** The most critical line: `.with_for_update()`. This translates to `SELECT ... FOR UPDATE` in SQL. It places an exclusive lock on this specific event row. If another request tries to register for this same event, it will pause and wait here until the first request finishes.

```python
        if event is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
```
*   **Lines 33-36:** If the lock succeeds but the event doesn't exist, return 404.

```python
        # 2. CHECK FOR DUPLICATES
        email = str(registration_data.email).strip().lower()
        existing_registration = db.execute(
            select(Registration).where(
                Registration.event_id == event_id,
                Registration.email == email,
            )
        ).scalar_one_or_none()
        if existing_registration:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This email is already registered for this event")
```
*   **Lines 38-48:** Normalizes the email (lowercase, stripped) to prevent `Alice@test.com` and `alice@test.com` from being treated as different people. Checks if they are already registered.

```python
        # 3. CHECK CAPACITY
        registered_count = db.scalar(
            select(func.count()).select_from(Registration).where(Registration.event_id == event_id)
        )
        if registered_count >= event.capacity:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Event is full")
```
*   **Lines 50-56:** Counts current registrations. Because we are still holding the `FOR UPDATE` lock from Line 27, no other transaction can insert a new registration and change this count. It is 100% safe from race conditions.

```python
        # 4. INSERT AND COMMIT
        registration = Registration(event_id=event_id, name=registration_data.name, email=email)
        db.add(registration)
        db.commit()
        db.refresh(registration)
        return registration
```
*   **Lines 58-63:** Creates the registration, commits (which implicitly releases the `FOR UPDATE` lock), and returns the data.

```python
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Registration conflicts with an existing record")
    except Exception:
        db.rollback()
        raise
```
*   **Lines 64-73:** Error handling. If an `HTTPException` is raised, we rollback and re-raise. If an `IntegrityError` occurs (e.g., the DB's `UniqueConstraint` caught a duplicate that slipped past the Python check), we catch it and return a clean 409. Any other exception triggers a rollback and a 500 error.

#### Endpoint 3: Get Event Details
```python
@router.get("/{event_id}", response_model=EventResponse)
def get_event(event_id: int, db: Session = Depends(get_db)):
    event = db.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    registered_count = db.scalar(
        select(func.count()).select_from(Registration).where(Registration.event_id == event_id)
    )
    return {
        "id": event.id, "name": event.name, "date": event.date, "capacity": event.capacity,
        "registered_count": registered_count,
        "remaining_spaces": event.capacity - registered_count,
    }
```
*   **Lines 75-88:** Fetches the event. If missing, 404. Calculates the count of registrations and the remaining spaces mathematically, returning it in the `EventResponse` schema format.

---

### 6. Test Configuration: `tests/conftest.py`

```python
class TestSettings(BaseSettings):
    TEST_DATABASE_URL: str
    # ... config ...
```
*   **Lines 5-11:** Reads the `TEST_DATABASE_URL` from the `.env` file.

```python
@pytest.fixture(scope="session")
def test_engine():
    settings = TestSettings()
    database_url = settings.TEST_DATABASE_URL
    from sqlalchemy.engine import make_url
    database_name = make_url(database_url).database
    if not database_name or "test" not in database_name.lower():
        raise RuntimeError("TEST_DATABASE_URL must point to a database whose name contains 'test'.")
    engine = create_engine(database_url, pool_pre_ping=True)
    yield engine
    engine.dispose()
```
*   **Lines 13-25:** A session-scoped fixture (runs once per test suite). **Crucial safety check:** It parses the URL and ensures the database name contains the word "test". This prevents a misconfigured `.env` file from accidentally dropping your production or development database.

```python
@pytest.fixture(autouse=True)
def clean_database(test_engine):
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)
```
*   **Lines 27-33:** `autouse=True` means this runs before *every single test*. It drops all tables, recreates them empty, runs the test, and drops them again. This guarantees absolute test isolation.

```python
@pytest.fixture
def client(test_engine):
    TestingSessionLocal = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)
    def override_get_db():
        db = TestingSessionLocal()
        try: yield db
        finally: db.close()
    app.dependency_overrides[get_db] = override_get_db
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()
```
*   **Lines 35-46:** Creates a `TestClient` (a mock HTTP client). It overrides the `get_db` dependency so that the API uses the *test* database engine instead of the *development* engine.

---

### 7. Database Error Testing: `tests/test_database.py`

```python
def test_create_event_rolls_back_when_commit_fails():
    mock_db = Mock()
    mock_db.commit.side_effect = SQLAlchemyError("Simulated database failure")
    # ... overrides get_db with mock_db ...
    response = client.post("/events/", json={...})
    assert response.status_code == 500
    mock_db.rollback.assert_called_once()
```
*   **Lines 1-30:** Uses `unittest.mock` to simulate a database crash during `commit()`. Verifies that the API catches the error, triggers `rollback()`, and returns a 500 status code without leaking bad state.

```python
def test_registration_rolls_back_on_integrity_error():
    # ... mocks DB to return an event, no duplicates, but throws IntegrityError on commit ...
    mock_db.commit.side_effect = IntegrityError(...)
    # ... asserts response is 409 and rollback was called ...
```
*   **Lines 33-70:** Simulates a scenario where the database's `UniqueConstraint` catches a duplicate email at the very last millisecond. Verifies the API translates this raw DB error into a clean `409 Conflict` HTTP response.

---

### 8. Event Endpoint Testing: `tests/test_events.py`

*   **Lines 1-12 (`test_create_event`):** Verifies a happy path. Sends valid JSON, expects `201 Created` and checks the returned data.
*   **Lines 14-21 (`test_create_event_with_zero_capacity`):** Sends `capacity: 0`. Expects `422 Unprocessable Entity` (caught by Pydantic's `gt=0`).
*   **Lines 23-30 (`test_create_event_with_empty_name`):** Sends `"name": "   "`. Expects `422` (caught by the custom Pydantic validator).
*   **Lines 32-39 (`test_create_event_without_timezone`):** Sends a naive datetime. Expects `422` (caught by the timezone validator).
*   **Lines 41-44 (`test_get_nonexistent_event`):** Requests ID `999999`. Expects `404 Not Found`.
*   **Lines 46-58 (`test_get_event_details`):** Creates an event, fetches it, and verifies `registered_count` is 0 and `remaining_spaces` equals capacity.

---

### 9. Registration & Concurrency Testing: `tests/test_registrations.py`

*   **Lines 1-13 (`create_event` helper):** A utility function to quickly create an event for testing.
*   **Lines 15-28 (`test_register_participant`):** Happy path for registration.
*   **Lines 30-39 (`test_register_for_nonexistent_event`):** Tries to register for event `999999`. Expects `404`.
*   **Lines 41-56 (`test_duplicate_registration`):** Registers Alice twice. First is `201`, second is `409`.
*   **Lines 58-75 (`test_registration_when_event_is_full`):** Creates event with `capacity=1`. Alice gets `201`, Bob gets `409` with the exact message `"Event is full"`.
*   **Lines 77-86 (`test_invalid_email`):** Sends `"not-an-email"`. Expects `422`.
*   **Lines 88-105 (`test_duplicate_email_with_different_case`):** Registers `Alice@example.com`, then `alice@example.com`. Second fails with `409`, proving the Python-side email normalization works.

#### The Concurrency Test (The most important test)
```python
def test_concurrent_registrations_for_last_seat(client):
    event_id = create_event(client, capacity=1)
    barrier = Barrier(2) # Synchronization primitive

    def register(name, email):
        barrier.wait() # Both threads wait here until both are ready
        return client.post(f"/events/{event_id}/registrations", json={"name": name, "email": email})

    with ThreadPoolExecutor(max_workers=2) as executor:
        future_alice = executor.submit(register, "Alice", "alice@example.com")
        future_bob = executor.submit(register, "Bob", "bob@example.com")
        responses = [future_alice.result(), future_bob.result()]

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [201, 409] # Exactly one wins, one loses
```
*   **Lines 107-130:** Uses `Barrier(2)` to force two separate threads to fire their HTTP requests at the *exact same millisecond*. This mathematically proves that the `SELECT ... FOR UPDATE` row lock in `events.py` works. If the lock failed, both would get `201`. Because it succeeds, one gets `201` and the other gets `409`.

*   **Lines 132-140 (`test_register_with_empty_name`):** Verifies the custom Pydantic validator for registration names.

---

### 10. Setup Testing: `tests/test_setup.py`

```python
def test_health_check(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}
```
*   **Lines 1-4:** Simply verifies the `/health` endpoint is responding correctly.

---

### 11. Infrastructure: `docker-compose.yml`

```yaml
services:
  db:
    image: postgres:17
    container_name: event_registration_db
    restart: unless-stopped
    environment:
      POSTGRES_USER: event_user
      POSTGRES_PASSWORD: event_password
      POSTGRES_DB: event_db
    ports:
      - "5432:5432"
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U event_user -d event_db"]
      interval: 5s
      timeout: 5s
      retries: 5
volumes:
  postgres_data:
```
*   **Lines 1-21:** Defines a Docker Compose service running PostgreSQL 17.
    *   It sets up the user, password, and database name via environment variables.
    *   It maps port `5432` so your local Python app can connect to it.
    *   It uses a named volume (`postgres_data`) so your data isn't lost when the container restarts.
    *   The `healthcheck` runs `pg_isready` every 5 seconds, allowing orchestration tools to know exactly when the database is fully booted and ready to accept connections.