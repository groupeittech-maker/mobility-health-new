"""Mode de sortie du séjour : le bulletin de sortie (114) n'est émis qu'à la
validation du rapport par le médecin-conseil (référentiel « ! », A9) — le choix
est donc conservé sur le séjour entre la transmission et la validation.

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d5e6f7a8b9c0"
down_revision: Union[str, Sequence[str], None] = "c4d5e6f7a8b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "hospital_stays",
        sa.Column("exit_mode", sa.String(length=30), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("hospital_stays", "exit_mode")
