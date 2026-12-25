"""add tpa (reseau hopitaux, agents lecture seule)

Revision ID: h8a9b0c1d2e3
Revises: g7a8b9c0d1e2
Create Date: 2025-12-15
"""
from alembic import op
import sqlalchemy as sa


revision = "h8a9b0c1d2e3"
down_revision = "g7a8b9c0d1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tpas",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("nom", sa.String(length=200), nullable=False),
        sa.Column("pays", sa.String(length=100), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("telephone", sa.String(length=50), nullable=True),
        sa.Column("adresse", sa.String(length=500), nullable=True),
        sa.Column("contact_nom", sa.String(length=200), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("est_actif", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_tpas_nom", "tpas", ["nom"])
    op.create_index("ix_tpas_pays", "tpas", ["pays"])

    op.add_column("hospitals", sa.Column("tpa_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_hospitals_tpa_id", "hospitals", "tpas", ["tpa_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_hospitals_tpa_id", "hospitals", ["tpa_id"])

    op.add_column("users", sa.Column("tpa_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_users_tpa_id", "users", "tpas", ["tpa_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_users_tpa_id", "users", ["tpa_id"])


def downgrade() -> None:
    op.drop_index("ix_users_tpa_id", table_name="users")
    op.drop_constraint("fk_users_tpa_id", "users", type_="foreignkey")
    op.drop_column("users", "tpa_id")
    op.drop_index("ix_hospitals_tpa_id", table_name="hospitals")
    op.drop_constraint("fk_hospitals_tpa_id", "hospitals", type_="foreignkey")
    op.drop_column("hospitals", "tpa_id")
    op.drop_index("ix_tpas_pays", table_name="tpas")
    op.drop_index("ix_tpas_nom", table_name="tpas")
    op.drop_table("tpas")
