"""Pièce de voyage sur la souscription : déclarée à la souscription et
vérifiée par eKYC (comparaison des deux).

Revision ID: a2b3c4d5e6f7
Revises: f7a8b9c0d1e2
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a2b3c4d5e6f7"
down_revision: Union[str, Sequence[str], None] = "f7a8b9c0d1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Pièce saisie à la souscription (déclaration du voyageur)
    op.add_column(
        "souscriptions",
        sa.Column("piece_declaree_type", sa.String(length=30), nullable=True),
    )
    op.add_column(
        "souscriptions",
        sa.Column("piece_declaree_numero", sa.String(length=60), nullable=True),
    )
    op.add_column(
        "souscriptions",
        sa.Column("piece_declaree_expiration", sa.Date(), nullable=True),
    )
    # Pièce lue par la vérification eKYC (comparée à la déclarée)
    op.add_column(
        "souscriptions",
        sa.Column("piece_voyage_type", sa.String(length=30), nullable=True),
    )
    op.add_column(
        "souscriptions",
        sa.Column("piece_voyage_numero", sa.String(length=60), nullable=True),
    )
    op.add_column(
        "souscriptions",
        sa.Column("piece_voyage_expiration", sa.Date(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("souscriptions", "piece_voyage_expiration")
    op.drop_column("souscriptions", "piece_voyage_numero")
    op.drop_column("souscriptions", "piece_voyage_type")
    op.drop_column("souscriptions", "piece_declaree_expiration")
    op.drop_column("souscriptions", "piece_declaree_numero")
    op.drop_column("souscriptions", "piece_declaree_type")
