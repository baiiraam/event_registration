# app/main.py
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database import Base, engine
from app.routers import events


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Event Registration API",
    description="An API for creating events and managing participant registrations.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(events.router)


@app.get("/health")
def health_check():
    return {"status": "healthy"}
