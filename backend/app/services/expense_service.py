"""Servicio de lógica de negocio para la gestión de gastos de la tienda."""

import logging
from datetime import datetime
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLog
from app.models.cash import CashMovement
from app.models.expense import Expense
from app.models.idempotency import IdempotencyKey
from app.services.audit_service import record_audit_log

logger = logging.getLogger(__name__)

EXPENSE_CATEGORIES: list[str] = [
    "Servicios públicos",
    "Arriendo",
    "Transporte",
    "Compra de elementos",
    "Mantenimiento",
    "Otros",
]


class ExpenseError(Exception):
    """Excepción base para errores del módulo de gastos."""
    pass


class InvalidExpenseAmountError(ExpenseError):
    """El valor del gasto es inválido (menor o igual a cero o no entero)."""
    pass


class InvalidExpenseCategoryError(ExpenseError):
    """La categoría del gasto no es válida."""
    pass


class InvalidPaymentMethodError(ExpenseError):
    """El medio de pago del gasto debe ser efectivo o transferencia."""
    pass


class IdempotencyViolationError(ExpenseError):
    """Operación de gasto duplicada por doble clic o reenvío."""
    pass


class ExpenseNotFoundError(ExpenseError):
    """Gasto no encontrado en la tienda."""
    pass


async def create_expense(
    session: AsyncSession,
    store_id: int,
    user_id: int,
    concept: str,
    category: str,
    amount: int,
    payment_method: str = "efectivo",
    description: str | None = None,
    idempotency_key: str | None = None,
) -> Expense:
    """
    Registra un gasto del negocio de forma atómica:
    1. Valida que el monto sea un entero positivo COP.
    2. Valida que el concepto y categoría no estén vacíos.
    3. Valida medio de pago ('efectivo' o 'transferencia').
    4. Protege contra doble clic mediante IdempotencyKey.
    5. Guarda el registro en la tabla 'expenses'.
    6. Genera la salida de dinero en 'cash_movements' reflejando el medio de pago.
    7. Guarda la pista de auditoría en 'audit_log'.
    8. Confirma la transacción con commit().
    """
    clean_concept = (concept or "").strip()
    if not clean_concept:
        raise ExpenseError("El concepto del gasto no puede estar vacío.")

    if not isinstance(amount, int) or amount <= 0:
        raise InvalidExpenseAmountError("El valor del gasto debe ser un número entero mayor a cero.")

    clean_category = (category or "").strip()
    if not clean_category:
        raise InvalidExpenseCategoryError("Debe seleccionar una categoría válida para el gasto.")

    norm_pm = (payment_method or "").strip().lower()
    if norm_pm not in ("efectivo", "transferencia"):
        raise InvalidPaymentMethodError("El medio de pago debe ser 'efectivo' o 'transferencia'.")

    clean_desc = description.strip() if description and description.strip() else None

    # 1. Comprobación de idempotencia
    if idempotency_key:
        stmt_key = select(IdempotencyKey).where(IdempotencyKey.key == idempotency_key)
        existing_key = (await session.execute(stmt_key)).scalar_one_or_none()
        if existing_key:
            raise IdempotencyViolationError("Este gasto ya fue registrado previamente.")

    # 2. Crear registro de Gasto
    expense = Expense(
        store_id=store_id,
        user_id=user_id,
        concept=clean_concept,
        category=clean_category,
        amount=amount,
        payment_method=norm_pm,
        status="pagado",
        description=clean_desc,
    )
    session.add(expense)
    await session.flush()  # Obtener ID de gasto

    # 3. Generar movimiento de salida de caja
    cash_mov = CashMovement(
        store_id=store_id,
        user_id=user_id,
        movement_type="salida",
        amount=amount,
        concept=f"Gasto [{clean_category}]: {clean_concept}",
        payment_method=norm_pm,
    )
    session.add(cash_mov)

    # 4. Pista de auditoría
    await record_audit_log(
        session=session,
        store_id=store_id,
        user_id=user_id,
        operation="EXPENSE_CREATED",
        changes=(
            f"Gasto #{expense.id} registrado: {clean_concept} ({clean_category}) por {amount} COP "
            f"pagado con {norm_pm}."
        ),
    )

    # 5. Registrar clave de idempotencia
    if idempotency_key:
        idemp = IdempotencyKey(
            key=idempotency_key,
            user_id=user_id,
            store_id=store_id,
            operation="EXPENSE_CREATE",
        )
        session.add(idemp)

    # 6. Commit de la transacción
    await session.commit()
    await session.refresh(expense)

    logger.info(
        "Gasto #%s creado con éxito en tienda #%s por %s COP (%s).",
        expense.id,
        store_id,
        amount,
        norm_pm,
    )
    return expense


async def get_store_expenses(
    session: AsyncSession,
    store_id: int,
    limit: int = 50,
    offset: int = 0,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    category: str | None = None,
) -> list[Expense]:
    """Obtiene los gastos de la tienda con filtros opcionales de fecha y categoría."""
    stmt = select(Expense).where(Expense.store_id == store_id)

    if start_date:
        stmt = stmt.where(Expense.created_at >= start_date)
    if end_date:
        stmt = stmt.where(Expense.created_at <= end_date)
    if category and category.strip():
        stmt = stmt.where(Expense.category == category.strip())

    stmt = stmt.order_by(Expense.created_at.desc()).offset(offset).limit(limit)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_expense_by_id(
    session: AsyncSession,
    store_id: int,
    expense_id: int,
) -> Expense | None:
    """Obtiene un gasto por su ID verificando aislamiento de tienda."""
    stmt = select(Expense).where(Expense.store_id == store_id, Expense.id == expense_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_expenses_summary(
    session: AsyncSession,
    store_id: int,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    category: str | None = None,
) -> dict:
    """
    Calcula agregados de gastos: total pagado, cantidad de registros,
    desglose por categoría y desglose por medio de pago.
    """
    stmt = select(Expense).where(Expense.store_id == store_id)

    if start_date:
        stmt = stmt.where(Expense.created_at >= start_date)
    if end_date:
        stmt = stmt.where(Expense.created_at <= end_date)
    if category and category.strip():
        stmt = stmt.where(Expense.category == category.strip())

    result = await session.execute(stmt)
    expenses = list(result.scalars().all())

    total_amount = sum(e.amount for e in expenses)
    count = len(expenses)

    by_category: dict[str, int] = {}
    by_method: dict[str, int] = {"efectivo": 0, "transferencia": 0}

    for e in expenses:
        by_category[e.category] = by_category.get(e.category, 0) + e.amount
        pm = e.payment_method.lower()
        by_method[pm] = by_method.get(pm, 0) + e.amount

    return {
        "total_amount": total_amount,
        "count": count,
        "by_category": by_category,
        "by_payment_method": by_method,
        "expenses": expenses,
    }
