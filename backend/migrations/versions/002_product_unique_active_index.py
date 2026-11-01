"""Add unique partial index for active products per store

Revision ID: 002_product_unique_active_index
Revises: 001_initial_schema
Create Date: 2026-11-01 01:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = '002_product_unique_active_index'
down_revision: Union[str, None] = '001_initial_schema'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Índice único funcional y parcial en PostgreSQL:
    # Garantiza que en una misma tienda no existan dos productos activos con el mismo nombre y presentación
    op.execute(
        """
        CREATE UNIQUE INDEX uq_products_active_store_name_pres
        ON products (store_id, LOWER(name), LOWER(presentation))
        WHERE is_active = true;
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_products_active_store_name_pres;")
