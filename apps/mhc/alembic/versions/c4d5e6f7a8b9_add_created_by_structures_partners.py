"""Traçabilité des structures partenaires : created_by_id sur
reassureurs, assureurs et courtiers (qui a créé la structure).

Revision ID: c4d5e6f7a8b9
Revises: a2b3c4d5e6f7
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4d5e6f7a8b9"
down_revision: Union[str, Sequence[str], None] = "a2b3c4d5e6f7"
branch_labels = None
depends_on = None

_TABLES = ("reassureurs", "assureurs", "courtiers")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column(
                "created_by_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        op.create_index(f"ix_{table}_created_by_id", table, ["created_by_id"])


def downgrade() -> None:
    for table in _TABLES:
        op.drop_index(f"ix_{table}_created_by_id", table_name=table)
        op.drop_column(table, "created_by_id")
