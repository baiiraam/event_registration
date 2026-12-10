# app/schemas.py
from datetime import datetime

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
)


class EventCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    date: datetime
    capacity: int = Field(gt=0)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Event name cannot be empty.")

        return value

    @field_validator("date")
    @classmethod
    def validate_date_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Event date must include timezone information.")

        return value


class RegistrationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: EmailStr

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Participant name cannot be empty.")

        return value


class EventResponse(BaseModel):
    id: int
    name: str
    date: datetime
    capacity: int
    registered_count: int
    remaining_spaces: int

    model_config = ConfigDict(from_attributes=True)
