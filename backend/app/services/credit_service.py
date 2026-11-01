import logging
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.cash import CashMovement
from app.models.idempotency import IdempotencyKey
from app.models.payment import Payment
from app.models.receivable import Receivable
from app.models.sale import Sale
from app.services.audit_service import record_audit_log

logger = logging.getLogger(__name__)


class CreditError(Exception):
    """Excepción base para operaciones de fiados y deudas."""
    pass


class DebtNotFoundError(CreditError):
    """Deuda no encontrada."""
    pass


class DebtAlreadyPaidError(CreditError):
    """La deuda ya se encuentra completamente pagada."""
    pass


class DebtCancelledError(CreditError):
    """La deuda se encuentra anulada."""
    pass


class PaymentExceedsBalanceError(CreditError):
    """El abono supera el saldo pendiente de la deuda."""
    pass


class InvalidPaymentAmountError(CreditError):
    """Monto de abono inválido."""
    pass


class InvalidPaymentMethodError(CreditError):
    """Medio de pago no soportado para el abono."""
    pass


class IdempotencyViolationError(CreditError):
    """Operación duplicada detectada."""
    pass


async def get_receivable_by_id(
    session: AsyncSession,
    store_id: int,
    receivable_id: int,
    lock: bool = False,
) -> Receivable | None:
    """Obtiene una deuda por ID con sus relaciones precargadas."""
    stmt = (
        select(Receivable)
        .where(Receivable.store_id == store_id, Receivable.id == receivable_id)
        .options(
            selectinload(Receivable.customer),
            selectinload(Receivable.sale).selectinload(Sale.items),
            selectinload(Receivable.payments),
        )
    )
    if lock:
        stmt = stmt.with_for_update()
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_store_pending_debts(
    session: AsyncSession,
    store_id: int,
    limit: int = 50,
) -> list[Receivable]:
    """Lista las deudas con saldo pendiente de cobro en la tienda."""
    stmt = (
        select(Receivable)
        .where(
            Receivable.store_id == store_id,
            Receivable.status == "pendiente",
        )
        .options(
            selectinload(Receivable.customer),
            selectinload(Receivable.sale),
            selectinload(Receivable.payments),
        )
        .order_by(Receivable.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_store_debt_summary(
    session: AsyncSession,
    store_id: int,
) -> dict:
    """
    Retorna el resumen consolidado de cartera de la tienda:
    - total_deuda_original: suma de montos iniciales de deudas no anuladas
    - total_recaudado: suma de todos los abonos registrados
    - saldo_total_pendiente: cartera activa por cobrar
    - deudas_pendientes_count: número de fiados activos
    """
    debts = await get_store_pending_debts(session, store_id, limit=500)
    saldo_total_pendiente = sum(d.pending_balance for d in debts)

    stmt_all_active = (
        select(Receivable)
        .where(Receivable.store_id == store_id, Receivable.status != "anulada")
        .options(selectinload(Receivable.payments))
    )
    all_debts = list((await session.execute(stmt_all_active)).scalars().all())

    total_deuda_original = sum(d.amount for d in all_debts)
    total_recaudado = sum(d.paid_amount for d in all_debts)

    return {
        "total_deuda_original": total_deuda_original,
        "total_recaudado": total_recaudado,
        "saldo_total_pendiente": saldo_total_pendiente,
        "deudas_pendientes_count": len(debts),
        "pending_debts": debts,
    }


async def get_customer_debts(
    session: AsyncSession,
    store_id: int,
    customer_id: int,
    status: str | None = None,
) -> list[Receivable]:
    """Obtiene todas las deudas de un cliente específico."""
    stmt = (
        select(Receivable)
        .where(
            Receivable.store_id == store_id,
            Receivable.customer_id == customer_id,
        )
        .options(
            selectinload(Receivable.customer),
            selectinload(Receivable.sale),
            selectinload(Receivable.payments),
        )
        .order_by(Receivable.created_at.desc())
    )
    if status:
        stmt = stmt.where(Receivable.status == status)
    else:
        stmt = stmt.where(Receivable.status != "anulada")

    result = await session.execute(stmt)
    return list(result.scalars().all())


async def register_payment(
    session: AsyncSession,
    store_id: int,
    user_id: int,
    receivable_id: int,
    amount: int,
    payment_method: str,
    notes: str | None = None,
    idempotency_key: str | None = None,
) -> tuple[Payment, Receivable, int]:
    """
    Registra un abono (parcial o total) sobre una deuda en UNA sola transacción atómica:
    1. Bloquea la fila de la deuda (SELECT FOR UPDATE) para prevenir pagos concurrentes.
    2. Suma los abonos ya consolidados y calcula el saldo pendiente exacto.
    3. Valida que el monto sea entero > 0 y no exceda el saldo pendiente.
    4. Inserta el registro en payments.
    5. Si el saldo restante llega a 0, cambia el estado de la deuda a 'pagada'.
    6. Registra el ingreso de dinero real en cash_movements (efectivo o transferencia).
    7. Guarda auditoría e idempotencia.
    8. Retorna (pago, deuda_actualizada, nuevo_saldo_pendiente).
    """
    if amount <= 0:
        raise InvalidPaymentAmountError("El valor del abono debe ser un número entero mayor a cero.")

    norm_pm = payment_method.strip().lower()
    if norm_pm not in ("efectivo", "transferencia"):
        raise InvalidPaymentMethodError("El medio de pago del abono debe ser 'efectivo' o 'transferencia'.")

    # 1. Comprobar idempotencia previa
    if idempotency_key:
        stmt_key = select(IdempotencyKey).where(IdempotencyKey.key == idempotency_key)
        existing_key = (await session.execute(stmt_key)).scalar_one_or_none()
        if existing_key:
            raise IdempotencyViolationError("Este abono ya fue procesado previamente.")

    # 2. Bloquear la deuda correspondiente (FOR UPDATE)
    stmt_rec = (
        select(Receivable)
        .where(Receivable.store_id == store_id, Receivable.id == receivable_id)
        .options(selectinload(Receivable.customer), selectinload(Receivable.sale))
        .with_for_update()
    )
    receivable = (await session.execute(stmt_rec)).scalar_one_or_none()
    if not receivable:
        raise DebtNotFoundError("Deuda no encontrada en su tienda.")

    if receivable.status == "pagada":
        raise DebtAlreadyPaidError(f"La deuda #{receivable.id} ya se encuentra completamente pagada.")

    if receivable.status == "anulada":
        raise DebtCancelledError(f"La deuda #{receivable.id} se encuentra anulada.")

    # 3. Calcular saldo pendiente real bloqueando o sumando los pagos existentes
    stmt_sum = select(func.coalesce(func.sum(Payment.amount), 0)).where(
        Payment.store_id == store_id,
        Payment.receivable_id == receivable_id,
    )
    current_paid = (await session.execute(stmt_sum)).scalar() or 0
    current_balance = receivable.amount - current_paid

    if amount > current_balance:
        raise PaymentExceedsBalanceError(
            f"El valor del abono (${amount:,}) supera el saldo pendiente actual (${current_balance:,}). "
            f"El monto máximo a pagar es ${current_balance:,} COP."
        )

    # 4. Crear el abono
    clean_notes = notes.strip() if notes and notes.strip() else None
    payment = Payment(
        store_id=store_id,
        receivable_id=receivable.id,
        customer_id=receivable.customer_id,
        user_id=user_id,
        amount=amount,
        payment_method=norm_pm,
        notes=clean_notes,
    )
    session.add(payment)

    new_balance = current_balance - amount
    if new_balance == 0:
        receivable.status = "pagada"

    # 5. Registrar entrada de dinero en caja
    sale_code = receivable.sale.invoice_code if receivable.sale else f"#{receivable.id}"
    cash_mov = CashMovement(
        store_id=store_id,
        user_id=user_id,
        movement_type="entrada",
        amount=amount,
        concept=f"Abono deuda {sale_code} ({receivable.customer.name})",
        payment_method=norm_pm,
    )
    session.add(cash_mov)

    # 6. Pista de auditoría
    await record_audit_log(
        session=session,
        store_id=store_id,
        user_id=user_id,
        operation="PAYMENT_RECEIVED",
        changes=(
            f"Abono de {amount} COP registrado en {norm_pm} para deuda #{receivable.id} "
            f"(Cliente: {receivable.customer.name}). Saldo restante: {new_balance} COP."
        ),
    )

    # 7. Clave de idempotencia
    if idempotency_key:
        session.add(
            IdempotencyKey(
                key=idempotency_key,
                user_id=user_id,
                store_id=store_id,
                operation="register_payment",
            )
        )

    await session.commit()
    await session.refresh(payment)
    await session.refresh(receivable)

    return payment, receivable, new_balance


async def get_debt_payments_history(
    session: AsyncSession,
    store_id: int,
    receivable_id: int,
) -> list[Payment]:
    """Retorna el historial cronológico de abonos de una deuda."""
    stmt = (
        select(Payment)
        .where(
            Payment.store_id == store_id,
            Payment.receivable_id == receivable_id,
        )
        .options(selectinload(Payment.user))
        .order_by(Payment.created_at.asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_customer_payments_history(
    session: AsyncSession,
    store_id: int,
    customer_id: int,
    limit: int = 50,
) -> list[Payment]:
    """Retorna el historial de abonos realizados por un cliente."""
    stmt = (
        select(Payment)
        .where(
            Payment.store_id == store_id,
            Payment.customer_id == customer_id,
        )
        .options(selectinload(Payment.receivable))
        .order_by(Payment.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())
