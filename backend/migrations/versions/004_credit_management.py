"""Add credit management: customer document_id, is_active, and payment receivable_id

Revision ID: 004_credit_management
Revises: 003_sales_consecutive
Create Date: 2026-11-01 00:50:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '004_credit_management'
down_revision = '003_sales_consecutive'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Extender tabla customers con identificación (C.C.) y estado activo
    op.add_column('customers', sa.Column('document_id', sa.String(length=50), nullable=True))
    op.add_column('customers', sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')))
    
    # Índice único parcial para cédula activa por tienda (si el cliente suministra documento)
    op.create_index(
        'uq_customers_active_store_doc',
        'customers',
        ['store_id', 'document_id'],
        unique=True,
        postgresql_where=sa.text('is_active = true AND document_id IS NOT NULL'),
    )
    op.create_index('ix_customers_active', 'customers', ['store_id', 'is_active'], unique=False)

    # 2. Extender tabla payments con la referencia a la deuda (receivable_id) y notas
    op.add_column('payments', sa.Column('receivable_id', sa.Integer(), nullable=False))
    op.add_column('payments', sa.Column('notes', sa.String(length=255), nullable=True))
    
    op.create_foreign_key(
        'fk_payments_receivable_id_receivables',
        'payments',
        'receivables',
        ['receivable_id'],
        ['id'],
        ondelete='CASCADE',
    )
    op.create_index(op.f('ix_payments_receivable_id'), 'payments', ['receivable_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_payments_receivable_id'), table_name='payments')
    op.drop_constraint('fk_payments_receivable_id_receivables', 'payments', type_='foreignkey')
    op.drop_column('payments', 'notes')
    op.drop_column('payments', 'receivable_id')

    op.drop_index('ix_customers_active', table_name='customers')
    op.drop_index('uq_customers_active_store_doc', table_name='customers')
    op.drop_column('customers', 'is_active')
    op.drop_column('customers', 'document_id')
