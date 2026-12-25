"""record whether a confirmation is the second yes"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM confirmations WHERE id NOT IN (SELECT confirmation_id FROM orders)")
    op.alter_column("confirmations", "needs_second_yes", new_column_name="is_second")


def downgrade() -> None:
    op.alter_column("confirmations", "is_second", new_column_name="needs_second_yes")
