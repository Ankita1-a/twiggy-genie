from alembic import context
from sqlalchemy import create_engine, pool

from app.config import get_settings
from app.db import CONNECT_ARGS
from app.models import Base

engine = create_engine(
    get_settings().sqlalchemy_url, connect_args=CONNECT_ARGS, poolclass=pool.NullPool
)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
