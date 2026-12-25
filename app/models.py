import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    SmallInteger,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

DIET_CHECK = "IN ('veg', 'jain', 'eggetarian', 'nonveg')"


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {
        str: Text,
        datetime: DateTime(timezone=True),
        list[str]: ARRAY(Text),
        dict[str, Any]: JSONB,
    }


def created_at() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


def empty_list() -> Mapped[list[str]]:
    return mapped_column(server_default=text("'{}'"))


def owner(**kwargs: Any) -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), **kwargs)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(f"diet {DIET_CHECK}", name="diet"),
        CheckConstraint("default_budget > 0", name="default_budget"),
        CheckConstraint("email = lower(email)", name="email_lower"),
        CheckConstraint(
            "is_eval OR (email IS NOT NULL AND password_hash IS NOT NULL)", name="login"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    is_eval: Mapped[bool] = mapped_column(server_default=text("false"))
    name: Mapped[str]
    city: Mapped[str]
    address: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    diet: Mapped[str]
    allergens: Mapped[list[str]] = empty_list()
    default_budget: Mapped[int | None]
    created_at: Mapped[datetime] = created_at()


class AuthToken(Base):
    """A login session or a bearer token. Only its SHA-256 hash is stored."""

    __tablename__ = "auth_tokens"
    __table_args__ = (CheckConstraint("kind IN ('session', 'mcp', 'eval')", name="kind"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = owner(index=True)
    token_hash: Mapped[str] = mapped_column(unique=True)
    kind: Mapped[str]
    label: Mapped[str]
    created_at: Mapped[datetime] = created_at()
    expires_at: Mapped[datetime]


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str]
    # Contains prompt injections. Kept for the record only: reading it from the app raises.
    untrusted_description: Mapped[str] = mapped_column(deferred=True, deferred_raiseload=True)
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int] = mapped_column(SmallInteger)


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (
        CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name="veg_type"),
        CheckConstraint("NOT jain_friendly OR veg_type = 'veg'", name="jain_is_veg"),
        CheckConstraint("spice_level BETWEEN 0 AND 5", name="spice_level"),
        CheckConstraint("price > 0", name="price"),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int] = mapped_column(SmallInteger)
    allergens: Mapped[list[str]] = empty_list()
    price: Mapped[int]
    prep_minutes: Mapped[int] = mapped_column(SmallInteger)
    rating: Mapped[float]


class Cart(Base):
    """One cart per user: the owner is the primary key, so carts cannot be shared by mistake."""

    __tablename__ = "carts"
    __table_args__ = (
        CheckConstraint(f"stated_diet {DIET_CHECK}", name="stated_diet"),
        CheckConstraint("stated_max_total > 0", name="stated_max_total"),
    )

    user_id: Mapped[uuid.UUID] = owner(primary_key=True)
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"))
    version: Mapped[int] = mapped_column(server_default=text("0"))
    # Limits stated in chat. They add to the profile's limits and never replace them.
    stated_diet: Mapped[str | None]
    stated_allergens: Mapped[list[str]] = empty_list()
    stated_max_total: Mapped[int | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    items: Mapped[list["CartItem"]] = relationship(cascade="all, delete-orphan")


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (CheckConstraint("quantity BETWEEN 1 AND 50", name="quantity"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("carts.user_id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int] = mapped_column(SmallInteger)
    added_at: Mapped[datetime] = created_at()


class Chat(Base):
    """A user's conversation with Genie. Starting a new one replaces it."""

    __tablename__ = "chats"

    user_id: Mapped[uuid.UUID] = owner(primary_key=True)
    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'"))
    # Limits stated in this chat, and the confirmation that a yes would use.
    state: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'"))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class GroupOrder(Base):
    """A shared link that lets friends add dishes to the host's cart."""

    __tablename__ = "group_orders"

    id: Mapped[str] = mapped_column(primary_key=True)  # random: knowing it is the permission
    host_id: Mapped[uuid.UUID] = owner(index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    created_at: Mapped[datetime] = created_at()
    expires_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]


class GroupItem(Base):
    """Who added what. The dishes themselves are in the host's cart."""

    __tablename__ = "group_items"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    group_id: Mapped[str] = mapped_column(
        ForeignKey("group_orders.id", ondelete="CASCADE"), index=True
    )
    guest_name: Mapped[str]
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = created_at()


class Confirmation(Base):
    """Permission to place one exact cart. Issued by preview_order and usable once."""

    __tablename__ = "confirmations"

    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = owner(index=True)
    cart_version: Mapped[int]
    snapshot: Mapped[dict[str, Any]]  # items, prices and address the user was shown
    total: Mapped[int]
    # True if the user already said yes once to this cart and was asked again.
    is_second: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = created_at()
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class Order(Base):
    """Status is calculated from placed_at and cancelled_at, so a restart cannot lose it."""

    __tablename__ = "orders"
    __table_args__ = (Index("ix_orders_user_id_placed_at", "user_id", "placed_at"),)

    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = owner()
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    # Unique, so one confirmation can never create two orders.
    confirmation_id: Mapped[str] = mapped_column(ForeignKey("confirmations.id"), unique=True)
    total: Mapped[int]
    address: Mapped[str]
    eta_minutes: Mapped[int]
    placed_at: Mapped[datetime] = created_at()
    cancelled_at: Mapped[datetime | None]

    items: Mapped[list["OrderItem"]] = relationship(cascade="all, delete-orphan")


class OrderItem(Base):
    """Name and price are copied, so old orders stay correct if the menu changes."""

    __tablename__ = "order_items"
    __table_args__ = (CheckConstraint("quantity > 0", name="quantity"),)

    order_id: Mapped[str] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    name: Mapped[str]
    unit_price: Mapped[int]
    quantity: Mapped[int] = mapped_column(SmallInteger)
