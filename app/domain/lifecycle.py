"""The order simulator. Status is worked out from the clock, so a sleeping or restarted server
never leaves an order stuck."""

from datetime import datetime, timedelta
from typing import Literal

Status = Literal[
    "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
]  # fmt: skip

# When each stage starts, as a share of the whole delivery.
STAGES: tuple[tuple[Status, float], ...] = (
    ("PLACED", 0.0),
    ("ACCEPTED", 0.08),
    ("PREPARING", 0.2),
    ("OUT_FOR_DELIVERY", 0.55),
    ("DELIVERED", 1.0),
)
CANCELLABLE: frozenset[Status] = frozenset({"PLACED", "ACCEPTED", "PREPARING"})


def timeline(
    placed_at: datetime, cancelled_at: datetime | None, now: datetime, total_seconds: int
) -> list[tuple[Status, datetime]]:
    """Every stage reached so far, oldest first."""
    until = min(now, cancelled_at) if cancelled_at else now
    reached = [
        (status, placed_at + timedelta(seconds=share * total_seconds)) for status, share in STAGES
    ]
    # PLACED always counts, even if the app's clock is a moment behind the database's.
    reached = [reached[0], *((s, at) for s, at in reached[1:] if at <= until)]
    if cancelled_at:
        reached.append(("CANCELLED", cancelled_at))
    return reached
