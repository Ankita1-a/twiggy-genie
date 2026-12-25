from datetime import datetime

import pytest

from app.db import get_sessionmaker
from app.models import User
from app.services.suggestions import INDIA, suggest


@pytest.mark.parametrize(
    ("hour", "greeting", "prompt"),
    [
        (8, "What would you like for breakfast?", "Idli or dosa for breakfast"),
        (13, "What would you like for lunch?", "Dal and rice for lunch"),
        (17, "Time for an evening snack?", "Chaat for an evening snack"),
        (20, "What would you like for dinner?", "Masala dosa for dinner"),
        (2, "In the mood for a late-night bite?", "Noodles, not too spicy"),
    ],
)
async def test_time_of_day_and_city(new_user, hour, greeting, prompt):
    me = (await (await new_user(city="Bengaluru")).get("/api/me")).json()
    async with get_sessionmaker()() as session:
        user = await session.get(User, me["id"])
        result = await suggest(session, user, datetime(2026, 12, 22, hour, tzinfo=INDIA))
    assert result.greeting == greeting and prompt in result.prompts
    assert not any("iryani" in p for p in result.prompts)  # Bengaluru has no biryani restaurant
    assert result.usuals == []
