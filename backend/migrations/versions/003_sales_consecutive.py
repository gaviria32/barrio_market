"""Add consecutive number and cancellation fields to sales

Revision ID: 003_sales_consecutive_cancellation
Revises: 002_product_unique_active_index
Create Date: 2026-11-01 01:15:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = '003_sales_consecutive'
down_revision: Union[str, None] = '002_product_unique_active_index'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Agregar columnas a la tabla sales
    op.add_column(
        'sales',
        sa.Column('consecutive_number', sa.Integer(), nullable=False, server_default='1')
    )
    op.add_column(
        'sales',
        sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        'sales',
        sa.Column('cancelled_reason', sa.Text(), nullable=True)
    )

    # 2. Índice único por tienda y número consecutivo
    op.create_unique_constraint(
        'uq_sales_store_consecutive',
        'sales',
        ['store_id', 'consecutive_number']
    )


def downgrade() -> None:
    op.drop_constraint('uq_sales_store_consecutive', 'sales', type_='unique')
    op.drop_column('sales', 'cancelled_reason')
    op.drop_column('sales', 'cancelled_at')
    op.drop_column('sales', 'consecutive_number')
