import asyncio
from datetime import datetime, timezone
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cash import CashMovement
from app.models.inventory import InventoryMovement
from app.models.product import Product
from app.models.sale import Sale, SaleItem
from app.services.product_service import create_product, get_product_by_id, update_product
from app.services.sales_service import (
    IdempotencyViolationError,
    InsufficientStockSaleError,
    SaleAlreadyCancelledError,
    SaleNotFoundError,
    cancel_sale,
    create_sale,
    get_sale_by_id,
    get_today_sales_summary,
)
from app.services.store_service import register_store_and_owner
from conftest import TestingSessionLocal


@pytest.mark.asyncio
async def test_multi_product_sale_stock_and_movements(db_session: AsyncSession):
    """1. Venta con varios productos descuenta stock y crea un movimiento por producto."""
    store, user = await register_store_and_owner(db_session, 5001, "Tienda Ventas Multi")

    p1, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Arroz Diana",
        category="Abarrotes",
        presentation="1 kg",
        cost=3500,
        price=4500,
        initial_stock=20,
        min_stock=5,
    )
    p2, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Aceite Premier",
        category="Abarrotes",
        presentation="500 ml",
        cost=5000,
        price=6500,
        initial_stock=15,
        min_stock=3,
    )

    items_payload = [
        {"product_id": p1.id, "quantity": 5},
        {"product_id": p2.id, "quantity": 3},
    ]

    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=items_payload,
        payment_method="efectivo",
    )

    assert sale.id is not None
    assert sale.consecutive_number == 1
    assert sale.invoice_code == "#001"
    assert sale.total == (5 * 4500) + (3 * 6500)  # 22500 + 19500 = 42000
    assert sale.status == "confirmada"
    assert sale.payment_method == "efectivo"

    # Verificar stock descontado
    refreshed_p1 = await get_product_by_id(db_session, store.id, p1.id)
    refreshed_p2 = await get_product_by_id(db_session, store.id, p2.id)
    assert refreshed_p1.current_stock == 15
    assert refreshed_p2.current_stock == 12

    # Verificar movimientos de inventario por producto
    movs_stmt = select(InventoryMovement).where(InventoryMovement.reference == f"sale:{sale.id}")
    movs = (await db_session.execute(movs_stmt)).scalars().all()
    assert len(movs) == 2
    for m in movs:
        assert m.movement_type == "venta"
        assert m.quantity < 0

    # Verificar movimiento de caja
    cash_stmt = select(CashMovement).where(CashMovement.concept == f"Venta {sale.invoice_code}")
    cash_mov = (await db_session.execute(cash_stmt)).scalar_one_or_none()
    assert cash_mov is not None
    assert cash_mov.movement_type == "entrada"
    assert cash_mov.amount == 42000
    assert cash_mov.payment_method == "efectivo"


@pytest.mark.asyncio
async def test_sale_totals_and_subtotals_calculation(db_session: AsyncSession):
    """2. Total y subtotales correctos."""
    store, user = await register_store_and_owner(db_session, 5002, "Tienda Calculos")

    p1, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Leche Alquería",
        category="Lácteos",
        presentation="1 L",
        cost=3000,
        price=4000,
        initial_stock=10,
        min_stock=2,
    )
    p2, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Pan Tajado Bimbo",
        category="Abarrotes",
        presentation="Grande",
        cost=5000,
        price=6500,
        initial_stock=10,
        min_stock=2,
    )

    items = [
        {"product_id": p1.id, "quantity": 3},  # 3 x 4000 = 12000
        {"product_id": p2.id, "quantity": 2},  # 2 x 6500 = 13000
    ]

    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=items,
        payment_method="transferencia",
    )

    assert sale.total == 25000
    assert len(sale.items) == 2
    item1 = next(it for it in sale.items if it.product_id == p1.id)
    item2 = next(it for it in sale.items if it.product_id == p2.id)

    assert item1.unit_price == 4000
    assert item1.quantity == 3
    assert item1.subtotal == 12000

    assert item2.unit_price == 6500
    assert item2.quantity == 2
    assert item2.subtotal == 13000


@pytest.mark.asyncio
async def test_insufficient_stock_rollback_nothing_saved(db_session: AsyncSession):
    """3. Stock insuficiente al confirmar: no se guarda nada (rollback completo)."""
    store, user = await register_store_and_owner(db_session, 5003, "Tienda Sin Stock")

    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Huevos AA",
        category="Abarrotes",
        presentation="Panal x 30",
        cost=15000,
        price=18000,
        initial_stock=3,
        min_stock=1,
    )

    # Solicitar 4 cuando solo hay 3
    items = [{"product_id": prod.id, "quantity": 4}]

    with pytest.raises(InsufficientStockSaleError) as exc_info:
        await create_sale(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            items=items,
            payment_method="efectivo",
        )

    assert exc_info.value.requested == 4
    assert exc_info.value.current_stock == 3

    # Verificar que NO se creó ninguna venta
    sales_stmt = select(Sale).where(Sale.store_id == store.id)
    assert len((await db_session.execute(sales_stmt)).scalars().all()) == 0

    # Verificar que el stock sigue intacto
    refreshed = await get_product_by_id(db_session, store.id, prod.id)
    assert refreshed.current_stock == 3


@pytest.mark.asyncio
async def test_concurrent_sales_stock_protection(db_session: AsyncSession):
    """
    4. CONCURRENCIA: Dos ventas simultáneas del mismo producto con stock para solo una.
    Con sesiones independientes, una se confirma, la otra falla y el stock jamás queda negativo.
    """
    store, user = await register_store_and_owner(db_session, 5004, "Tienda Concurrencia Ventas")

    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Queso Campesino",
        category="Lácteos",
        presentation="Libra",
        cost=8000,
        price=10000,
        initial_stock=5,
        min_stock=1,
    )
    product_id = prod.id

    async def attempt_sale(session_maker, user_id, qty):
        async with session_maker() as session:
            return await create_sale(
                session=session,
                store_id=store.id,
                user_id=user_id,
                items=[{"product_id": product_id, "quantity": qty}],
                payment_method="efectivo",
            )

    # Dos intentos simultáneos de vender 4 unidades cada uno (total pedido = 8 > 5 disp.)
    results = await asyncio.gather(
        attempt_sale(TestingSessionLocal, user.id, 4),
        attempt_sale(TestingSessionLocal, user.id, 4),
        return_exceptions=True,
    )

    successes = [r for r in results if isinstance(r, Sale)]
    errors = [r for r in results if isinstance(r, InsufficientStockSaleError)]

    # Exactamente una venta confirmada y una rechazada
    assert len(successes) == 1
    assert len(errors) == 1

    # Verificar stock final en base de datos con sesión limpia
    async with TestingSessionLocal() as check_session:
        final_prod = await get_product_by_id(check_session, store.id, product_id)
        assert final_prod.current_stock == 1  # 5 - 4 = 1


@pytest.mark.asyncio
async def test_idempotent_double_confirmation_prevented(db_session: AsyncSession):
    """5. Doble confirmación sin duplicar la venta."""
    store, user = await register_store_and_owner(db_session, 5005, "Tienda Idempotencia")

    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Gaseosa Colombiana",
        category="Bebidas",
        presentation="3 L",
        cost=6000,
        price=8000,
        initial_stock=10,
        min_stock=2,
    )

    token = "cart_unique_token_777"
    sale1 = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 2}],
        payment_method="efectivo",
        idempotency_key=token,
    )
    assert sale1.id is not None

    # Reintentar la confirmación con la misma clave
    with pytest.raises(IdempotencyViolationError):
        await create_sale(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            items=[{"product_id": prod.id, "quantity": 2}],
            payment_method="efectivo",
            idempotency_key=token,
        )

    # Solo existe 1 venta en base de datos
    sales = (await db_session.execute(select(Sale).where(Sale.store_id == store.id))).scalars().all()
    assert len(sales) == 1

    # El stock solo se descontó una vez
    refreshed = await get_product_by_id(db_session, store.id, prod.id)
    assert refreshed.current_stock == 8


@pytest.mark.asyncio
async def test_sale_item_price_immutable_after_product_price_change(db_session: AsyncSession):
    """6. El precio del detalle se mantiene tras cambiar el precio del producto."""
    store, user = await register_store_and_owner(db_session, 5006, "Tienda Precios Inmutables")

    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Café Sello Rojo",
        category="Bebidas",
        presentation="500 g",
        cost=8000,
        price=10000,
        initial_stock=15,
        min_stock=3,
    )

    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 2}],
        payment_method="efectivo",
    )
    assert sale.total == 20000

    # El tendero sube el precio del producto a $ 13.000
    await update_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        product_id=prod.id,
        price=13000,
    )

    # Verificar que el detalle de la venta pasada NO cambió
    sale_in_db = await get_sale_by_id(db_session, store.id, sale.id)
    assert sale_in_db.total == 20000
    assert sale_in_db.items[0].unit_price == 10000
    assert sale_in_db.items[0].subtotal == 20000


@pytest.mark.asyncio
async def test_sale_cancellation_restores_stock_and_reverts_money(db_session: AsyncSession):
    """7. Anulación: repone el stock, revierte el dinero y mantiene el historial."""
    store, user = await register_store_and_owner(db_session, 5007, "Tienda Anulacion")

    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Papel Familia",
        category="Aseo",
        presentation="Paquete x 4",
        cost=4000,
        price=6000,
        initial_stock=10,
        min_stock=2,
    )

    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 4}],
        payment_method="efectivo",
    )
    assert (await get_product_by_id(db_session, store.id, prod.id)).current_stock == 6

    # Anular la venta
    cancelled_sale = await cancel_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        sale_id=sale.id,
        reason="Cliente devolvió el producto intacto",
    )

    assert cancelled_sale.status == "anulada"
    assert cancelled_sale.cancelled_reason == "Cliente devolvió el producto intacto"
    assert cancelled_sale.cancelled_at is not None

    # Stock repuesto
    refreshed_prod = await get_product_by_id(db_session, store.id, prod.id)
    assert refreshed_prod.current_stock == 10

    # Movimiento inverso de inventario (tipo anulación, positivo)
    reverse_mov = (await db_session.execute(
        select(InventoryMovement).where(
            InventoryMovement.product_id == prod.id,
            InventoryMovement.movement_type == "anulación",
        )
    )).scalar_one_or_none()
    assert reverse_mov is not None
    assert reverse_mov.quantity == 4

    # Movimiento inverso de dinero en caja (tipo salida)
    cash_out = (await db_session.execute(
        select(CashMovement).where(
            CashMovement.movement_type == "salida",
            CashMovement.amount == 24000,
        )
    )).scalar_one_or_none()
    assert cash_out is not None


@pytest.mark.asyncio
async def test_double_cancellation_rejected(db_session: AsyncSession):
    """8. Doble anulación rechazada."""
    store, user = await register_store_and_owner(db_session, 5008, "Tienda Doble Anulacion")

    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Jabón Rey",
        category="Aseo",
        presentation="Barra 300 g",
        cost=2000,
        price=3000,
        initial_stock=10,
        min_stock=2,
    )

    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 2}],
        payment_method="efectivo",
    )

    await cancel_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        sale_id=sale.id,
        reason="Primer reclamo",
    )

    # Segundo intento de anulación debe ser rechazado
    with pytest.raises(SaleAlreadyCancelledError):
        await cancel_sale(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            sale_id=sale.id,
            reason="Segundo reclamo repetido",
        )


@pytest.mark.asyncio
async def test_consecutive_numbering_without_duplicates(db_session: AsyncSession):
    """9. Numeración consecutiva sin duplicados."""
    store, user = await register_store_and_owner(db_session, 5009, "Tienda Consecutivos")

    p, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Galletas Festival",
        category="Pasabocas",
        presentation="Paquete",
        cost=1000,
        price=1500,
        initial_stock=100,
        min_stock=5,
    )

    s1 = await create_sale(db_session, store.id, user.id, [{"product_id": p.id, "quantity": 1}], "efectivo")
    s2 = await create_sale(db_session, store.id, user.id, [{"product_id": p.id, "quantity": 1}], "transferencia")
    s3 = await create_sale(db_session, store.id, user.id, [{"product_id": p.id, "quantity": 1}], "efectivo")

    assert s1.consecutive_number == 1
    assert s1.invoice_code == "#001"

    assert s2.consecutive_number == 2
    assert s2.invoice_code == "#002"

    assert s3.consecutive_number == 3
    assert s3.invoice_code == "#003"


@pytest.mark.asyncio
async def test_sales_multi_store_isolation(db_session: AsyncSession):
    """10. Aislamiento estricto de ventas entre tiendas."""
    store_a, user_a = await register_store_and_owner(db_session, 5010, "Tienda A Ventas")
    store_b, user_b = await register_store_and_owner(db_session, 5011, "Tienda B Ventas")

    pa, _ = await create_product(db_session, store_a.id, user_a.id, "Prod A", "Abarrotes", "Unidad", 1000, 2000, 10, 2)
    pb, _ = await create_product(db_session, store_b.id, user_b.id, "Prod B", "Abarrotes", "Unidad", 1000, 2000, 10, 2)

    sale_a = await create_sale(db_session, store_a.id, user_a.id, [{"product_id": pa.id, "quantity": 2}], "efectivo")
    sale_b = await create_sale(db_session, store_b.id, user_b.id, [{"product_id": pb.id, "quantity": 2}], "efectivo")

    # Ambas tiendas inician su numeración independiente en #001
    assert sale_a.consecutive_number == 1
    assert sale_b.consecutive_number == 1

    # Tienda B no puede consultar la venta de Tienda A
    assert await get_sale_by_id(db_session, store_b.id, sale_a.id) is None

    # Tienda B no puede anular la venta de Tienda A
    with pytest.raises(SaleNotFoundError):
        await cancel_sale(db_session, store_b.id, user_b.id, sale_a.id, "Intrusión")


@pytest.mark.asyncio
async def test_cancelled_sales_excluded_from_totals(db_session: AsyncSession):
    """11. Las ventas anuladas no suman en los totales de reportes."""
    store, user = await register_store_and_owner(db_session, 5012, "Tienda Totales")

    p, _ = await create_product(db_session, store.id, user.id, "Papas Margarita", "Pasabocas", "Paquete", 2000, 3000, 50, 5)

    s1 = await create_sale(db_session, store.id, user.id, [{"product_id": p.id, "quantity": 10}], "efectivo")       # 30.000
    s2 = await create_sale(db_session, store.id, user.id, [{"product_id": p.id, "quantity": 5}], "transferencia")  # 15.000
    s3 = await create_sale(db_session, store.id, user.id, [{"product_id": p.id, "quantity": 20}], "efectivo")      # 60.000 (anularemos esta)

    await cancel_sale(db_session, store.id, user.id, s3.id, "Cliente canceló")

    summary = await get_today_sales_summary(db_session, store.id)
    assert summary["confirmed_count"] == 2
    assert summary["cancelled_count"] == 1
    # 30000 + 15000 = 45000 (excluye los 60000 de la venta anulada)
    assert summary["total_amount"] == 45000
    assert summary["total_efectivo"] == 30000
    assert summary["total_transferencia"] == 15000


@pytest.mark.asyncio
async def test_inventory_balance_consistency_audit(db_session: AsyncSession):
    """12. Cuadre perfecto: Para cada producto, stock actual = suma de todos sus movimientos."""
    store, user = await register_store_and_owner(db_session, 5013, "Tienda Cuadre Perfecto")

    # 1. Crear con stock inicial 50 (movimiento +50)
    p, _ = await create_product(db_session, store.id, user.id, "Detergente Fab", "Aseo", "1 kg", 6000, 8000, 50, 5)

    # 2. Venta 1: 10 unidades (movimiento -10)
    s1 = await create_sale(db_session, store.id, user.id, [{"product_id": p.id, "quantity": 10}], "efectivo")

    # 3. Venta 2: 15 unidades (movimiento -15)
    s2 = await create_sale(db_session, store.id, user.id, [{"product_id": p.id, "quantity": 15}], "transferencia")

    # 4. Anular Venta 1: repone 10 unidades (movimiento +10)
    await cancel_sale(db_session, store.id, user.id, s1.id, "Devolución")

    # Suma esperada: 50 - 10 - 15 + 10 = 35
    movs_sum_stmt = select(func.sum(InventoryMovement.quantity)).where(InventoryMovement.product_id == p.id)
    total_movs = (await db_session.execute(movs_sum_stmt)).scalar_one()

    refreshed_p = await get_product_by_id(db_session, store.id, p.id)
    assert refreshed_p.current_stock == 35
    assert total_movs == 35
    assert refreshed_p.current_stock == total_movs
