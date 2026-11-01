from datetime import datetime, timedelta, timezone
import logging
import pytz
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.audit import AuditLog
from app.models.cash import CashMovement
from app.models.customer import Customer
from app.models.idempotency import IdempotencyKey
from app.models.inventory import InventoryMovement
from app.models.payment import Payment
from app.models.product import Product
from app.models.receivable import Receivable
from app.models.sale import Sale, SaleItem
from app.models.store import Store
from app.services.audit_service import record_audit_log

logger = logging.getLogger(__name__)
BOGOTA_TZ = pytz.timezone("America/Bogota")


class SaleError(Exception):
    """Excepción base para operaciones de venta."""
    pass


class SaleNotFoundError(SaleError):
    """Venta no encontrada en la tienda."""
    pass


class SaleAlreadyCancelledError(SaleError):
    """La venta ya se encuentra anulada."""
    pass


class InsufficientStockSaleError(SaleError):
    """Stock insuficiente para concretar la venta."""
    def __init__(self, product_name: str, requested: int, current_stock: int):
        self.product_name = product_name
        self.requested = requested
        self.current_stock = current_stock
        super().__init__(
            f"Stock insuficiente para '{product_name}'. Solicitó: {requested}, disponibles: {current_stock}."
        )


class EmptyCartError(SaleError):
    pass


class InvalidPaymentMethodError(SaleError):
    pass


class IdempotencyViolationError(SaleError):
    pass


async def get_next_sale_consecutive(session: AsyncSession, store_id: int) -> int:
    """
    Obtiene el siguiente número consecutivo (#001, #002...) de forma segura.
    Bloquea la fila de la tienda (SELECT ... FOR UPDATE) para serializar la asignación
    y evitar números duplicados o huecos bajo ventas simultáneas.
    """
    stmt_lock = select(Store).where(Store.id == store_id).with_for_update()
    await session.execute(stmt_lock)

    stmt_max = select(func.coalesce(func.max(Sale.consecutive_number), 0)).where(
        Sale.store_id == store_id
    )
    max_num = (await session.execute(stmt_max)).scalar_one()
    return max_num + 1


async def create_sale(
    session: AsyncSession,
    store_id: int,
    user_id: int,
    items: list[dict],
    payment_method: str,
    customer_id: int | None = None,
    idempotency_key: str | None = None,
) -> Sale:
    """
    Registra una venta de uno o varios productos en UNA SOLA transacción atómica:
    1. Revalida y bloquea las filas de los productos en orden consistente (SELECT FOR UPDATE).
    2. Si el stock no alcanza, revierte todo (rollback) y levanta InsufficientStockSaleError.
    3. Genera el número consecutivo por tienda sin duplicados.
    4. Congela el precio aplicado en el detalle de la venta (inmutable).
    5. Descuenta inventario y crea un inventory_movement de tipo 'venta' por cada producto.
    6. Si es efectivo o transferencia: registra la entrada de dinero en cash_movements.
       Si es fiado: crea la deuda asociada al cliente en receivables (NO registra dinero en caja).
    7. Guarda auditoría e idempotencia.
    """
    if not items:
        raise EmptyCartError("El carrito de compras no contiene productos.")

    norm_pm = payment_method.strip().lower()
    if norm_pm not in ("efectivo", "transferencia", "fiado"):
        raise InvalidPaymentMethodError("El medio de pago debe ser 'efectivo', 'transferencia' o 'fiado'.")

    customer = None
    if norm_pm == "fiado":
        if not customer_id:
            raise SaleError("Una venta fiada debe estar asociada obligatoriamente a un cliente.")
        stmt_cust = select(Customer).where(
            Customer.store_id == store_id,
            Customer.id == customer_id,
            Customer.is_active == True,
        )
        customer = (await session.execute(stmt_cust)).scalar_one_or_none()
        if not customer:
            raise SaleError("El cliente seleccionado no existe o no se encuentra activo.")

    # 1. Comprobar idempotencia previa
    if idempotency_key:
        stmt_key = select(IdempotencyKey).where(IdempotencyKey.key == idempotency_key)
        existing_key = (await session.execute(stmt_key)).scalar_one_or_none()
        if existing_key:
            raise IdempotencyViolationError("Esta venta ya fue confirmada y procesada previamente.")

    # 2. Consolidar cantidades por producto por si se repite en el carrito
    items_dict: dict[int, int] = {}
    for item in items:
        p_id = item["product_id"]
        qty = item["quantity"]
        if qty <= 0:
            raise SaleError("Las cantidades deben ser enteros mayores a cero.")
        items_dict[p_id] = items_dict.get(p_id, 0) + qty

    # 3. Bloqueo de filas en orden ascendente por ID para prevenir interbloqueos (deadlocks)
    sorted_product_ids = sorted(list(items_dict.keys()))
    stmt_products = (
        select(Product)
        .where(
            Product.store_id == store_id,
            Product.id.in_(sorted_product_ids),
            Product.is_active == True,
        )
        .order_by(Product.id.asc())
        .with_for_update()
    )
    products_result = await session.execute(stmt_products)
    locked_products = {p.id: p for p in products_result.scalars().all()}

    # Verificar existencia y stock de todos los productos
    for p_id, requested_qty in items_dict.items():
        product = locked_products.get(p_id)
        if not product:
            raise SaleError(f"El producto con ID {p_id} no existe o no está activo en su tienda.")

        if product.current_stock < requested_qty:
            raise InsufficientStockSaleError(
                product_name=f"{product.name} ({product.presentation})",
                requested=requested_qty,
                current_stock=product.current_stock,
            )

    # 4. Asignación consecutiva por tienda
    consecutive = await get_next_sale_consecutive(session, store_id)

    # 5. Calcular subtotales y total general
    total_sale_amount = 0
    sale_items_to_create = []

    for p_id in sorted_product_ids:
        product = locked_products[p_id]
        requested_qty = items_dict[p_id]
        unit_price = product.price  # Precio congelado al momento de vender
        subtotal = unit_price * requested_qty
        total_sale_amount += subtotal

        # Descontar stock directamente dentro de la transacción
        product.current_stock -= requested_qty

        sale_item = SaleItem(
            product_id=product.id,
            quantity=requested_qty,
            unit_price=unit_price,
            subtotal=subtotal,
        )
        sale_items_to_create.append((product, requested_qty, sale_item))

    # 6. Crear registro principal de la venta
    sale = Sale(
        store_id=store_id,
        user_id=user_id,
        consecutive_number=consecutive,
        total=total_sale_amount,
        status="confirmada",
        payment_method=norm_pm,
    )
    session.add(sale)
    await session.flush()  # Obtener sale.id

    # 7. Asociar detalles y movimientos de inventario por producto
    for product, qty, sale_item in sale_items_to_create:
        sale_item.sale_id = sale.id
        session.add(sale_item)

        movement = InventoryMovement(
            store_id=store_id,
            product_id=product.id,
            user_id=user_id,
            quantity=-qty,  # Negativo por ser venta
            movement_type="venta",
            reason=f"Venta {sale.invoice_code}",
            reference=f"sale:{sale.id}",
        )
        session.add(movement)

    # 8. Si es fiado, crear Receivable. Si es contado (efectivo/transferencia), registrar entrada en caja
    if norm_pm == "fiado":
        receivable = Receivable(
            store_id=store_id,
            sale_id=sale.id,
            customer_id=customer.id,  # type: ignore[union-attr]
            amount=total_sale_amount,
            status="pendiente",
        )
        session.add(receivable)
    else:
        cash_mov = CashMovement(
            store_id=store_id,
            user_id=user_id,
            movement_type="entrada",
            amount=total_sale_amount,
            concept=f"Venta {sale.invoice_code}",
            payment_method=norm_pm,
        )
        session.add(cash_mov)

    # 9. Pista de auditoría
    cust_info = f" (Fiado a: {customer.name})" if customer else ""  # type: ignore[union-attr]
    await record_audit_log(
        session=session,
        store_id=store_id,
        user_id=user_id,
        operation="SALE_CONFIRMED",
        changes=(
            f"Venta {sale.invoice_code} confirmada. Total: {total_sale_amount} COP. "
            f"Medio: {norm_pm}{cust_info}. Productos: {len(sale_items_to_create)}."
        ),
    )

    # 10. Clave de idempotencia
    if idempotency_key:
        session.add(
            IdempotencyKey(
                key=idempotency_key,
                user_id=user_id,
                store_id=store_id,
                operation="create_sale",
            )
        )

    await session.commit()

    # Recargar con relaciones
    stmt_reload = (
        select(Sale)
        .where(Sale.id == sale.id)
        .options(
            selectinload(Sale.items).selectinload(SaleItem.product),
            selectinload(Sale.receivable).selectinload(Receivable.customer),
        )
    )
    reloaded_sale = (await session.execute(stmt_reload)).scalar_one()
    return reloaded_sale


async def cancel_sale(
    session: AsyncSession,
    store_id: int,
    user_id: int,
    sale_id: int,
    reason: str,
    idempotency_key: str | None = None,
) -> Sale:
    """
    Anula una venta confirmada:
    1. Valida que la venta exista y esté en estado 'confirmada'.
    2. Repone el inventario con movimientos de tipo 'anulación' (cantidad positiva).
    3. Registra salida de dinero en cash_movements.
    4. Cambia estado a 'anulada' con motivo y fecha.
    5. Nunca borra registros de la base de datos.
    6. Imposible anular dos veces la misma venta.
    """
    clean_reason = reason.strip()
    if not clean_reason:
        raise SaleError("El motivo de anulación es obligatorio.")

    if idempotency_key:
        stmt_key = select(IdempotencyKey).where(IdempotencyKey.key == idempotency_key)
        existing_key = (await session.execute(stmt_key)).scalar_one_or_none()
        if existing_key:
            raise IdempotencyViolationError("Esta anulación ya fue procesada.")

    # 1. Bloquear fila de la venta
    stmt_sale = (
        select(Sale)
        .where(Sale.id == sale_id, Sale.store_id == store_id)
        .options(
            selectinload(Sale.items).selectinload(SaleItem.product),
            selectinload(Sale.receivable).selectinload(Receivable.payments),
        )
        .with_for_update()
    )
    sale = (await session.execute(stmt_sale)).scalar_one_or_none()
    if not sale:
        raise SaleNotFoundError("Venta no encontrada.")

    if sale.status == "anulada":
        raise SaleAlreadyCancelledError(f"La venta {sale.invoice_code} ya se encuentra anulada.")

    # 1.1 Si es venta fiada, verificar si tiene abonos antes de permitir la anulación
    if sale.payment_method == "fiado":
        if sale.receivable and sale.receivable.payments and len(sale.receivable.payments) > 0:
            raise SaleError(
                f"No se puede anular la venta fiada {sale.invoice_code} porque ya tiene abonos registrados. "
                "Para conservar la integridad financiera, los abonos recibidos no pueden ser borrados."
            )
        if sale.receivable:
            sale.receivable.status = "anulada"

    # 2. Bloquear productos en orden ascendente para reponer stock
    product_ids = sorted([item.product_id for item in sale.items])
    stmt_prods = (
        select(Product)
        .where(Product.store_id == store_id, Product.id.in_(product_ids))
        .order_by(Product.id.asc())
        .with_for_update()
    )
    prods_map = {p.id: p for p in (await session.execute(stmt_prods)).scalars().all()}

    # 3. Reponer stock y crear movimientos inversos
    for item in sale.items:
        product = prods_map.get(item.product_id)
        if product:
            product.current_stock += item.quantity

            reverse_mov = InventoryMovement(
                store_id=store_id,
                product_id=product.id,
                user_id=user_id,
                quantity=item.quantity,  # Positivo: regresa al inventario
                movement_type="anulación",
                reason=f"Anulación {sale.invoice_code}: {clean_reason}",
                reference=f"sale:{sale.id}",
            )
            session.add(reverse_mov)

    # 4. Registrar salida de dinero de caja únicamente si fue de contado (efectivo o transferencia)
    if sale.payment_method in ("efectivo", "transferencia"):
        cash_refund = CashMovement(
            store_id=store_id,
            user_id=user_id,
            movement_type="salida",
            amount=sale.total,
            concept=f"Anulación {sale.invoice_code}: {clean_reason}",
            payment_method=sale.payment_method,
        )
        session.add(cash_refund)

    # 5. Actualizar estado de la venta
    sale.status = "anulada"
    sale.cancelled_at = datetime.now(timezone.utc)
    sale.cancelled_reason = clean_reason

    # 6. Auditoría
    await record_audit_log(
        session=session,
        store_id=store_id,
        user_id=user_id,
        operation="SALE_CANCELLED",
        changes=f"Venta {sale.invoice_code} anulada. Motivo: {clean_reason}. Total revertido: {sale.total} COP.",
    )

    if idempotency_key:
        session.add(
            IdempotencyKey(
                key=idempotency_key,
                user_id=user_id,
                store_id=store_id,
                operation="cancel_sale",
            )
        )

    await session.commit()
    await session.refresh(sale)
    return sale


async def get_sale_by_id(session: AsyncSession, store_id: int, sale_id: int) -> Sale | None:
    """Obtiene una venta con sus productos y fiado asociados garantizando el aislamiento por tienda."""
    stmt = (
        select(Sale)
        .where(Sale.id == sale_id, Sale.store_id == store_id)
        .options(
            selectinload(Sale.items).selectinload(SaleItem.product),
            selectinload(Sale.receivable).selectinload(Receivable.customer),
            selectinload(Sale.receivable).selectinload(Receivable.payments),
        )
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_today_sales(
    session: AsyncSession,
    store_id: int,
    timezone_str: str = "America/Bogota",
) -> list[Sale]:
    """Obtiene el historial de ventas registradas hoy en el horario local de Colombia."""
    tz = pytz.timezone(timezone_str)
    now_local = datetime.now(tz)
    start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    end_local = start_local + timedelta(days=1)

    start_utc = start_local.astimezone(timezone.utc)
    end_utc = end_local.astimezone(timezone.utc)

    stmt = (
        select(Sale)
        .where(
            Sale.store_id == store_id,
            Sale.created_at >= start_utc,
            Sale.created_at < end_utc,
        )
        .options(
            selectinload(Sale.items).selectinload(SaleItem.product),
            selectinload(Sale.receivable).selectinload(Receivable.customer),
        )
        .order_by(Sale.created_at.desc(), Sale.consecutive_number.desc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_today_sales_summary(
    session: AsyncSession,
    store_id: int,
    timezone_str: str = "America/Bogota",
) -> dict:
    """
    Calcula el resumen de ventas de hoy excluyendo ventas anuladas:
    - total_ventas_confirmadas: suma total de dinero
    - cantidad_ventas: número de transacciones confirmadas
    - total_efectivo: suma pagada en efectivo
    - total_transferencia: suma pagada por transferencia
    - total_fiado: suma en fiados por cobrar
    """
    today_sales = await get_today_sales(session, store_id, timezone_str)

    # Excluir ventas anuladas del total económico
    confirmed_sales = [s for s in today_sales if s.status == "confirmada"]
    cancelled_sales = [s for s in today_sales if s.status == "anulada"]

    total_amount = sum(s.total for s in confirmed_sales)
    total_efectivo = sum(s.total for s in confirmed_sales if s.payment_method == "efectivo")
    total_transferencia = sum(s.total for s in confirmed_sales if s.payment_method == "transferencia")
    total_fiado = sum(s.total for s in confirmed_sales if s.payment_method == "fiado")

    return {
        "total_amount": total_amount,
        "confirmed_count": len(confirmed_sales),
        "cancelled_count": len(cancelled_sales),
        "total_efectivo": total_efectivo,
        "total_transferencia": total_transferencia,
        "total_fiado": total_fiado,
        "sales": today_sales,
    }
