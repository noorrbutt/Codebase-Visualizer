"""add repository refresh status

Revision ID: 20261211_add_repo_refresh_status
Revises: 20261130_add_repo_progress
Create Date: 2026-12-11 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "20261211_add_repo_refresh_status"
down_revision = "20261130_add_repo_progress"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("repository") as batch_op:
        batch_op.add_column(sa.Column("refresh_status", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("refresh_error", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("repository") as batch_op:
        batch_op.drop_column("refresh_error")
        batch_op.drop_column("refresh_status")
