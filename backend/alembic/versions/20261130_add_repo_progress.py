"""add repository file-fetch progress

Revision ID: 20261130_add_repo_progress
Revises: 20261126_relabel_typescript
Create Date: 2026-11-30 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "20261130_add_repo_progress"
down_revision = "20261126_relabel_typescript"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("repository") as batch_op:
        batch_op.add_column(sa.Column("progress_done", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("progress_total", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("repository") as batch_op:
        batch_op.drop_column("progress_total")
        batch_op.drop_column("progress_done")
