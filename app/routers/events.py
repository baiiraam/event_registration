# app/routers/events.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Event, Registration
from app.schemas import (
    EventCreate,
    EventResponse,
    RegistrationCreate,
)

router = APIRouter(prefix="/events", tags=["Events"])


# 1. Create an event
@router.post("/", status_code=status.HTTP_201_CREATED)
def create_event(
    event_data: EventCreate,
    db: Session = Depends(get_db),
):
    event = Event(
        name=event_data.name,
        date=event_data.date,
        capacity=event_data.capacity,
    )

    try:
        db.add(event)
        db.commit()
        db.refresh(event)
        return event

    except Exception:
        db.rollback()
        raise


# 2. Register a participant
@router.post(
    "/{event_id}/registrations",
    status_code=status.HTTP_201_CREATED,
)
def register_participant(
    event_id: int,
    registration_data: RegistrationCreate,
    db: Session = Depends(get_db),
):
    try:
        # Lock the event row to serialize registrations for this event.
        event = db.execute(
            select(Event).where(Event.id == event_id).with_for_update()
        ).scalar_one_or_none()

        if event is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Event not found",
            )

        # Normalize email before checking for duplicates.
        email = str(registration_data.email).strip().lower()

        existing_registration = db.execute(
            select(Registration).where(
                Registration.event_id == event_id,
                Registration.email == email,
            )
        ).scalar_one_or_none()

        if existing_registration:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email is already registered for this event",
            )

        # Count registrations while holding the event row lock.
        registered_count = db.scalar(
            select(func.count())
            .select_from(Registration)
            .where(Registration.event_id == event_id)
        )

        if registered_count >= event.capacity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Event is full",
            )

        registration = Registration(
            event_id=event_id,
            name=registration_data.name,
            email=email,
        )

        db.add(registration)
        db.commit()
        db.refresh(registration)

        return registration

    except HTTPException:
        db.rollback()
        raise

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Registration conflicts with an existing record",
        )

    except Exception:
        db.rollback()
        raise


# 3. Retrieve event details
@router.get(
    "/{event_id}",
    response_model=EventResponse,
)
def get_event(
    event_id: int,
    db: Session = Depends(get_db),
):
    event = db.get(Event, event_id)

    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event not found",
        )

    registered_count = db.scalar(
        select(func.count())
        .select_from(Registration)
        .where(Registration.event_id == event_id)
    )

    return {
        "id": event.id,
        "name": event.name,
        "date": event.date,
        "capacity": event.capacity,
        "registered_count": registered_count,
        "remaining_spaces": event.capacity - registered_count,
    }
