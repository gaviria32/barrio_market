"""Add expense concept and indexes for financial reporting

Revision ID: 005_expenses_and_reports
Revises: 004_credit_management
Create Date: 2026-11-01 08:45:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '005_expenses_and_reports'
down_revision = '004_credit_management'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Agregar columna concept a expenses con valor por defecto
    op.add_column(
        'expenses',
        sa.Column('concept', sa.String(length=200), nullable=False, server_default='Gasto general')
    )

    # 2. Índices para acelerar consultas e informes por fecha y tienda
    op.create_index(
        'ix_expenses_store_created',
        'expenses',
        ['store_id', 'created_at'],
        unique=False,
    )
    op.create_index(
        'ix_cash_movements_store_created',
        'cash_movements',
        ['store_id', 'created_at'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_cash_movements_store_created', table_name='cash_movements')
    op.drop_index('ix_expenses_store_created', table_name='expenses')
    op.drop_column('expenses', 'concept')
