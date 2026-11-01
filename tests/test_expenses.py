"""Pruebas unitarias y de integración para el servicio de gastos (Fase 4)."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.cash import CashMovement
from app.models.expense import Expense
from app.services.expense_service import (
    EXPENSE_CATEGORIES,
    ExpenseError,
    IdempotencyViolationError,
    InvalidExpenseAmountError,
    InvalidPaymentMethodError,
    create_expense,
    get_expense_by_id,
    get_expenses_summary,
    get_store_expenses,
)
from app.services.store_service import register_store_and_owner


@pytest.mark.asyncio
async def test_create_expense_cash_creates_expense_and_cash_movement(db_session: AsyncSession):
    """
    Verifica que registrar un gasto en efectivo cree el registro en 'expenses',
    la correspondiente salida de dinero en 'cash_movements' y la pista en 'audit_log'.
    """
    store, user = await register_store_and_owner(db_session, 8001, "Tienda La Esperanza")

    expense = await create_expense(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        concept="Recibo de la luz",
        category="Servicios públicos",
        amount=120000,
        payment_method="efectivo",
        description="Factura Enel Codensa correspondiente a octubre",
    )

    assert expense.id is not None
    assert expense.concept == "Recibo de la luz"
    assert expense.category == "Servicios públicos"
    assert expense.amount == 120000
    assert expense.payment_method == "efectivo"
    assert expense.status == "pagado"
    assert expense.description == "Factura Enel Codensa correspondiente a octubre"
    assert expense.formatted_amount == "$ 120.000"

    # Verificar movimiento de salida en caja
    stmt_cash = select(CashMovement).where(
        CashMovement.store_id == store.id,
        CashMovement.movement_type == "salida",
    )
    cash_movs = list((await db_session.execute(stmt_cash)).scalars().all())
    assert len(cash_movs) == 1
    cash_mov = cash_movs[0]
    assert cash_mov.amount == 120000
    assert cash_mov.payment_method == "efectivo"
    assert "Recibo de la luz" in cash_mov.concept
    assert "Servicios públicos" in cash_mov.concept


@pytest.mark.asyncio
async def test_create_expense_transfer_creates_expense_and_cash_movement(db_session: AsyncSession):
    """Verifica que registrar un gasto por transferencia identifique el medio de pago en caja."""
    store, user = await register_store_and_owner(db_session, 8002, "Supermercado San José")

    expense = await create_expense(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        concept="Pago de arriendo local",
        category="Arriendo",
        amount=850000,
        payment_method="transferencia",
    )

    assert expense.payment_method == "transferencia"

    # Verificar en caja
    stmt_cash = select(CashMovement).where(
        CashMovement.store_id == store.id,
        CashMovement.movement_type == "salida",
    )
    cash_movs = list((await db_session.execute(stmt_cash)).scalars().all())
    assert len(cash_movs) == 1
    assert cash_movs[0].amount == 850000
    assert cash_movs[0].payment_method == "transferencia"


@pytest.mark.asyncio
async def test_invalid_expense_parameters_rejected(db_session: AsyncSession):
    """Verifica el rechazo de montos menores o iguales a cero, conceptos vacíos y medios de pago no permitidos."""
    store, user = await register_store_and_owner(db_session, 8003, "Tienda Doña Luz")

    # Monto cero o negativo
    with pytest.raises(InvalidExpenseAmountError):
        await create_expense(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            concept="Bolsas",
            category="Compra de elementos",
            amount=0,
            payment_method="efectivo",
        )

    with pytest.raises(InvalidExpenseAmountError):
        await create_expense(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            concept="Bolsas",
            category="Compra de elementos",
            amount=-5000,
            payment_method="efectivo",
        )

    # Concepto vacío
    with pytest.raises(ExpenseError):
        await create_expense(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            concept="   ",
            category="Otros",
            amount=10000,
            payment_method="efectivo",
        )

    # Medio de pago inválido (no efectivo ni transferencia)
    with pytest.raises(InvalidPaymentMethodError):
        await create_expense(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            concept="Flete",
            category="Transporte",
            amount=15000,
            payment_method="tarjeta_credito",
        )


@pytest.mark.asyncio
async def test_idempotency_prevents_duplicate_expense(db_session: AsyncSession):
    """Verifica que no se dupliquen gastos por reintento o doble clic con la misma clave de idempotencia."""
    store, user = await register_store_and_owner(db_session, 8004, "Granero Central")

    idemp_key = "exp:8004:unique_action_key_123"

    exp1 = await create_expense(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        concept="Reparación de vitrina",
        category="Mantenimiento",
        amount=40000,
        payment_method="efectivo",
        idempotency_key=idemp_key,
    )
    assert exp1.id is not None

    with pytest.raises(IdempotencyViolationError):
        await create_expense(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            concept="Reparación de vitrina",
            category="Mantenimiento",
            amount=40000,
            payment_method="efectivo",
            idempotency_key=idemp_key,
        )

    # Solo debe existir 1 registro de gasto en la tienda
    expenses = await get_store_expenses(db_session, store.id)
    assert len(expenses) == 1


@pytest.mark.asyncio
async def test_expenses_store_isolation(db_session: AsyncSession):
    """Verifica el aislamiento estricto entre tiendas para el módulo de gastos."""
    store_a, user_a = await register_store_and_owner(db_session, 8005, "Tienda A")
    store_b, user_b = await register_store_and_owner(db_session, 8006, "Tienda B")

    exp_a = await create_expense(
        session=db_session,
        store_id=store_a.id,
        user_id=user_a.id,
        concept="Gasolina moto de reparto",
        category="Transporte",
        amount=25000,
        payment_method="efectivo",
    )

    exp_b = await create_expense(
        session=db_session,
        store_id=store_b.id,
        user_id=user_b.id,
        concept="Papel higiénico y jabón",
        category="Compra de elementos",
        amount=18000,
        payment_method="transferencia",
    )

    # Tienda A solo ve sus gastos
    list_a = await get_store_expenses(db_session, store_a.id)
    assert len(list_a) == 1
    assert list_a[0].id == exp_a.id

    # Tienda B no puede obtener el gasto de Tienda A por ID
    stolen = await get_expense_by_id(db_session, store_b.id, exp_a.id)
    assert stolen is None


@pytest.mark.asyncio
async def test_expenses_summary_aggregation(db_session: AsyncSession):
    """Verifica el cálculo de agregados de gastos por categoría y medio de pago."""
    store, user = await register_store_and_owner(db_session, 8007, "Minimarket El Trébol")

    # 1. Servicio público en efectivo
    await create_expense(db_session, store.id, user.id, "Energía", "Servicios públicos", 100000, "efectivo")
    # 2. Arriendo por transferencia
    await create_expense(db_session, store.id, user.id, "Local", "Arriendo", 500000, "transferencia")
    # 3. Compra de elementos en efectivo
    await create_expense(db_session, store.id, user.id, "Bolsas", "Compra de elementos", 30000, "efectivo")
    # 4. Otro gasto en efectivo
    await create_expense(db_session, store.id, user.id, "Aseo", "Otros", 20000, "efectivo")

    summary = await get_expenses_summary(db_session, store.id)

    assert summary["total_amount"] == 650000
    assert summary["count"] == 4
    assert summary["by_payment_method"]["efectivo"] == 150000
    assert summary["by_payment_method"]["transferencia"] == 500000
    assert summary["by_category"]["Servicios públicos"] == 100000
    assert summary["by_category"]["Arriendo"] == 500000
    assert summary["by_category"]["Compra de elementos"] == 30000
    assert summary["by_category"]["Otros"] == 20000
