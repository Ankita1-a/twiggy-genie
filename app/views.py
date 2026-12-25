"""What the API and the MCP tools return. Raw restaurant descriptions never appear here."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.domain.lifecycle import Status
from app.domain.profile import Diet


class DishOut(BaseModel):
    id: str = Field(description="Use this id to add the dish. Names are not unique.")
    name: str
    price: int = Field(description="Rupees, for one")
    spice_level: int = Field(description="0 (none) to 5 (very hot)")
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    allergens: list[str]
    rating: float
    eta_minutes: int = Field(description="Preparation plus travel to the user's address")


class MenuDishOut(DishOut):
    can_order: bool
    blocked_reason: str | None = None


class RestaurantOut(BaseModel):
    id: str
    name: str
    description: str
    rating: float
    price_band: int
    is_open: bool
    open_hours: str


class SearchHit(RestaurantOut):
    matching_dishes: int
    dishes: list[DishOut] = Field(description="The best few matches that this user can order")


class SearchOut(BaseModel):
    city: str
    total_restaurants: int
    restaurants: list[SearchHit]
    message: str | None = Field(None, description="Why there are few or no results")
    similar_restaurants: list[str] = Field(
        default=[], description="Closest real names when no restaurant has the name asked for"
    )
    unverified_allergens: list[str] = Field(
        default=[], description="Allergies the menu data cannot confirm. Tell the user."
    )


class MenuOut(BaseModel):
    restaurant: RestaurantOut
    deliverable: bool = Field(description="False if it is in another city")
    dishes: list[MenuDishOut]
    unverified_allergens: list[str] = []


class LimitsOut(BaseModel):
    diet: Diet
    allergens: list[str]
    max_total: int | None = Field(description="Hard limit the user stated for this order")
    budget: int | None = Field(description="Usual budget. Going over needs a second yes")


class CartLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    spice_level: int
    veg_type: Literal["veg", "egg", "nonveg"]


class CartOut(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartLine]
    total: int
    eta_minutes: int | None
    limits: LimitsOut
    problems: list[str] = Field(description="Must be fixed before this cart can be ordered")


class PreviewOut(BaseModel):
    confirmation_id: str
    expires_at: datetime
    restaurant_name: str
    items: list[CartLine]
    total: int
    address: str
    eta_minutes: int
    needs_second_confirmation: bool
    reasons: list[str] = []
    unverified_allergens: list[str] = []
    next_step: str


class StageOut(BaseModel):
    status: Status
    at: datetime


class OrderLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int


class OrderOut(BaseModel):
    order_id: str
    status: Status
    restaurant_id: str
    restaurant_name: str
    items: list[OrderLine]
    total: int
    address: str
    eta_minutes: int = Field(description="Estimate when ordered. The demo delivers much faster")
    placed_at: datetime
    can_cancel: bool
    timeline: list[StageOut]


class PlaceOut(BaseModel):
    status: Literal["PLACED", "NEEDS_RECONFIRMATION"]
    message: str
    order: OrderOut | None = None
    confirmation_id: str | None = Field(
        None, description="Only with NEEDS_RECONFIRMATION: use it after the user says yes again"
    )


class UsualOut(BaseModel):
    dish_id: str
    name: str
    price: int
    restaurant_id: str
    restaurant_name: str
    times_ordered: int


class SuggestionsOut(BaseModel):
    greeting: str
    usuals: list[UsualOut]
    prompts: list[str] = Field(description="Things the user could say, fitting the time of day")


class GroupItemOut(BaseModel):
    guest_name: str
    dish_name: str
    quantity: int


class GroupOut(BaseModel):
    group_id: str
    is_open: bool
    host_name: str
    restaurant: RestaurantOut
    items: list[GroupItemOut]
    dishes: list[DishOut] = Field([], description="What guests may add")
