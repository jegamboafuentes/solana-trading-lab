"""store the selected Gemini model

Revision ID: b7e1c0a4d2f1
Revises: 44c6eaf2c5e9
Create Date: 2026-12-04 08:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7e1c0a4d2f1"
down_revision: Union[str, None] = "44c6eaf2c5e9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "application_settings",
        sa.Column("gemini_model", sa.String(length=64), nullable=False, server_default="gemini-3.5-flash-lite"),
    )


def downgrade() -> None:
    op.drop_column("application_settings", "gemini_model")
