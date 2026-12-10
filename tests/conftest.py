# tests/conftest.py
import pytest
from fastapi.testclient import TestClient
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app


class TestSettings(BaseSettings):
    TEST_DATABASE_URL: str

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@pytest.fixture(scope="session")
def test_engine():
    settings = TestSettings()

    # Safety check: never run destructive test operations
    # against the development or production database.
    database_url = settings.TEST_DATABASE_URL

    from sqlalchemy.engine import make_url

    database_name = make_url(database_url).database

    if not database_name or "test" not in database_name.lower():
        raise RuntimeError(
            "TEST_DATABASE_URL must point to a database whose name contains 'test'."
        )

    engine = create_engine(
        database_url,
        pool_pre_ping=True,
    )

    yield engine

    engine.dispose()


@pytest.fixture(autouse=True)
def clean_database(test_engine):
    # Start each test with empty tables.
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    yield

    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def client(test_engine):
    TestingSessionLocal = sessionmaker(
        bind=test_engine,
        autoflush=False,
        expire_on_commit=False,
    )

    def override_get_db():
        db = TestingSessionLocal()

        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    # Do not enter TestClient as a context manager here:
    # the application's lifespan currently creates tables
    # using the development engine.
    test_client = TestClient(app)

    yield test_client

    app.dependency_overrides.clear()
