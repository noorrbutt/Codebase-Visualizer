"""add repository featured flag

Revision ID: 20261214_add_repo_featured
Revises: 20261211_add_repo_refresh_status
Create Date: 2026-12-14 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "20261214_add_repo_featured"
down_revision = "20261211_add_repo_refresh_status"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("repository") as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_featured",
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("repository") as batch_op:
        batch_op.drop_column("is_featured")
