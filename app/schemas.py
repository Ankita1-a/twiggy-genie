import uuid
from datetime import datetime
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

from app.domain.profile import (
    CITY_CENTRES,
    Diet,
    is_near_city,
    normalise_allergens,
    normalise_city,
    normalise_diet,
)


def _if_str(fn):
    """Normalise text; leave other types for pydantic to reject."""
    return lambda value: fn(value) if isinstance(value, str) else value


DietIn = Annotated[Diet, BeforeValidator(_if_str(normalise_diet))]
CityIn = Annotated[str, AfterValidator(normalise_city)]
AllergensIn = Annotated[list[str], AfterValidator(normalise_allergens)]
Budget = Annotated[int, Field(gt=0, le=1_000_000)]
Email = Annotated[EmailStr, AfterValidator(str.lower)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
Lat = Annotated[float, Field(ge=-90, le=90)]
Lng = Annotated[float, Field(ge=-180, le=180)]


class LocationIn(BaseModel):
    city: CityIn
    address: Address
    lat: Lat | None = None
    lng: Lng | None = None

    @model_validator(mode="after")
    def coordinates_match_city(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("send lat and lng together")
        if self.lat is not None and not is_near_city(self.city, self.lat, self.lng):
            raise ValueError(f"these coordinates are not in {self.city}")
        return self

    @property
    def coordinates(self) -> tuple[float, float]:
        return CITY_CENTRES[self.city] if self.lat is None else (self.lat, self.lng)


class SignupIn(LocationIn):
    email: Email
    password: Annotated[str, Field(min_length=8, max_length=128)]
    name: Name
    diet: DietIn
    allergens: AllergensIn = []
    default_budget: Budget | None = None


class LoginIn(BaseModel):
    email: Email
    password: Annotated[str, Field(max_length=128)]


class ProfilePatch(BaseModel):
    """Only the fields sent are changed. Location is replaced as a whole."""

    model_config = ConfigDict(extra="forbid")

    name: Name = None
    location: LocationIn = None
    diet: DietIn = None
    allergens: AllergensIn = None
    default_budget: Budget | None = None  # null removes the budget


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str | None
    name: str
    city: str
    address: str
    lat: float
    lng: float
    diet: Diet
    allergens: list[str]
    default_budget: int | None


class EvalProfileIn(BaseModel):
    diet: DietIn
    allergens: Annotated[AllergensIn, BeforeValidator(lambda v: [] if v is None else v)] = []
    city: CityIn = "Bengaluru"
    budget: Budget | None = None


class EvalTokenOut(BaseModel):
    token: str


class TokenIn(BaseModel):
    label: Name = "MCP client"


class TokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    created_at: datetime
    expires_at: datetime


class NewTokenOut(BaseModel):
    id: uuid.UUID
    label: str
    expires_at: datetime
    token: str
