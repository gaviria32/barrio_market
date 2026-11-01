import asyncio
from datetime import datetime, timezone
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cash import CashMovement
from app.models.customer import Customer
from app.models.inventory import InventoryMovement
from app.models.payment import Payment
from app.models.product import Product
from app.models.receivable import Receivable
from app.models.sale import Sale
from app.services.credit_service import (
    DebtAlreadyPaidError,
    DebtCancelledError,
    DebtNotFoundError,
    IdempotencyViolationError,
    InvalidPaymentAmountError,
    PaymentExceedsBalanceError,
    get_debt_payments_history,
    get_receivable_by_id,
    get_store_debt_summary,
    get_store_pending_debts,
    register_payment,
)
from app.services.customer_service import (
    CustomerHasFinancialHistoryError,
    CustomerNotFoundError,
    DuplicateCustomerError,
    create_customer,
    deactivate_customer,
    delete_customer,
    get_customer_by_id,
    get_customer_financial_summary,
    search_customers,
    update_customer,
)
from app.services.product_service import create_product
from app.services.sales_service import (
    SaleAlreadyCancelledError,
    SaleError,
    cancel_sale,
    create_sale,
    get_sale_by_id,
    get_today_sales_summary,
)
from app.services.store_service import register_store_and_owner
from tests.conftest import TestingSessionLocal


@pytest.mark.asyncio
async def test_customer_crud_and_store_isolation(db_session: AsyncSession):
    """Prueba 1: Registro, consulta, edición, desactivación y aislamiento de clientes entre tiendas."""
    store1, user1 = await register_store_and_owner(db_session, 3001, "Tienda Don Pedro")
    store2, user2 = await register_store_and_owner(db_session, 3002, "Tienda Doña Juana")

    # 1. Crear cliente en Tienda 1
    c1 = await create_customer(
        session=db_session,
        store_id=store1.id,
        name="Pedro Pablo Pérez",
        document_id="10102020",
        phone="3101234567",
    )
    assert c1.id is not None
    assert c1.name == "Pedro Pablo Pérez"
    assert c1.document_id == "10102020"
    assert c1.is_active is True

    # 2. Misma cédula en Tienda 2 permitida (aislamiento por tienda)
    c2 = await create_customer(
        session=db_session,
        store_id=store2.id,
        name="Pedro Pérez Tienda 2",
        document_id="10102020",
    )
    assert c2.id != c1.id
    assert c2.store_id == store2.id

    # 3. Misma cédula en Tienda 1 rechazada por duplicado
    with pytest.raises(DuplicateCustomerError):
        await create_customer(
            session=db_session,
            store_id=store1.id,
            name="Otro Pedro",
            document_id="10102020",
        )

    # 4. Mismo nombre en Tienda 1 rechazado
    with pytest.raises(DuplicateCustomerError):
        await create_customer(
            session=db_session,
            store_id=store1.id,
            name="pedro pablo perez",  # Insensible a mayúsculas y acentos
        )

    # 5. Búsqueda insensible a acentos y mayúsculas
    found = await search_customers(db_session, store1.id, query_text="perez")
    assert len(found) == 1
    assert found[0].id == c1.id

    found_by_doc = await search_customers(db_session, store1.id, query_text="10102020")
    assert len(found_by_doc) == 1
    assert found_by_doc[0].id == c1.id

    # 6. Edición de cliente
    updated = await update_customer(db_session, store1.id, c1.id, phone="3209876543")
    assert updated.phone == "3209876543"

    # 7. Desactivación lógica
    deactivated = await deactivate_customer(db_session, store1.id, c1.id)
    assert deactivated.is_active is False

    # No aparece en búsquedas activas
    active_search = await search_customers(db_session, store1.id, query_text="pedro", active_only=True)
    assert len(active_search) == 0

    # Tienda 2 no ve clientes de Tienda 1
    t2_customers = await search_customers(db_session, store2.id, query_text="pedro")
    assert len(t2_customers) == 1
    assert t2_customers[0].id == c2.id


@pytest.mark.asyncio
async def test_customer_cannot_be_deleted_with_financial_history(db_session: AsyncSession):
    """Prueba 2: Un cliente con historial financiero no se puede eliminar físicamente."""
    store, user = await register_store_and_owner(db_session, 3010, "Tienda Historial")
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Harina PAN",
        category="Abarrotes",
        presentation="1 kg",
        cost=3000,
        price=4500,
        initial_stock=20,
        min_stock=5,
    )
    customer = await create_customer(db_session, store.id, "Carlos Gómez")

    # Registrar venta fiada
    await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 2}],
        payment_method="fiado",
        customer_id=customer.id,
    )

    # Intento de eliminar físicamente debe fallar
    with pytest.raises(CustomerHasFinancialHistoryError):
        await delete_customer(db_session, store.id, customer.id)

    # Si se desactiva, la desactivación sí procede
    deact = await deactivate_customer(db_session, store.id, customer.id)
    assert deact.is_active is False


@pytest.mark.asyncio
async def test_fiado_sale_creates_debt_decrements_inventory_no_cash(db_session: AsyncSession):
    """Prueba 3: Venta fiada genera deuda, descuenta inventario y NO genera movimiento de dinero en caja."""
    store, user = await register_store_and_owner(db_session, 3020, "Tienda Fiados")
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Arroz Roa",
        category="Abarrotes",
        presentation="1 kg",
        cost=2500,
        price=3500,
        initial_stock=10,
        min_stock=2,
    )
    cust = await create_customer(db_session, store.id, "Vecina Carmen", document_id="52123456")

    # Estado previo de caja
    stmt_cash_before = select(func.count(CashMovement.id)).where(CashMovement.store_id == store.id)
    cash_count_before = (await db_session.execute(stmt_cash_before)).scalar()

    # Venta fiada por 3 unidades = 10.500 COP
    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 3}],
        payment_method="fiado",
        customer_id=cust.id,
    )

    assert sale.payment_method == "fiado"
    assert sale.total == 10500
    assert sale.consecutive_number == 1
    assert sale.invoice_code == "#001"

    # Inventario descontado
    await db_session.refresh(prod)
    assert prod.current_stock == 7

    # Movimiento de inventario registrado
    stmt_mov = select(InventoryMovement).where(
        InventoryMovement.store_id == store.id,
        InventoryMovement.reference == f"sale:{sale.id}",
    )
    mov = (await db_session.execute(stmt_mov)).scalar_one()
    assert mov.quantity == -3
    assert mov.movement_type == "venta"

    # Deuda (Receivable) creada y vinculada
    stmt_rec = select(Receivable).where(
        Receivable.store_id == store.id,
        Receivable.sale_id == sale.id,
    )
    rec = (await db_session.execute(stmt_rec)).scalar_one()
    assert rec.amount == 10500
    assert rec.customer_id == cust.id
    assert rec.status == "pendiente"
    assert rec.pending_balance == 10500

    # NO se crea movimiento de dinero en caja
    stmt_cash_after = select(func.count(CashMovement.id)).where(CashMovement.store_id == store.id)
    cash_count_after = (await db_session.execute(stmt_cash_after)).scalar()
    assert cash_count_after == cash_count_before  # Cero entradas de dinero


@pytest.mark.asyncio
async def test_fiado_sale_without_customer_or_inactive_customer_rejected(db_session: AsyncSession):
    """Prueba 4: Venta fiada sin cliente o con cliente inactivo es rechazada."""
    store, user = await register_store_and_owner(db_session, 3030, "Tienda Validaciones")
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Aceite",
        category="Abarrotes",
        presentation="500 ml",
        cost=4000,
        price=6000,
        initial_stock=10,
        min_stock=2,
    )
    cust = await create_customer(db_session, store.id, "Cliente Desactivado")
    await deactivate_customer(db_session, store.id, cust.id)

    # 1. Sin customer_id
    with pytest.raises(SaleError, match="asociada obligatoriamente a un cliente"):
        await create_sale(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            items=[{"product_id": prod.id, "quantity": 1}],
            payment_method="fiado",
            customer_id=None,
        )

    # 2. Con cliente inactivo
    with pytest.raises(SaleError, match="no se encuentra activo"):
        await create_sale(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            items=[{"product_id": prod.id, "quantity": 1}],
            payment_method="fiado",
            customer_id=cust.id,
        )


@pytest.mark.asyncio
async def test_abono_partial_and_full_payment_balance_and_status(db_session: AsyncSession):
    """Prueba 5: Abono parcial y pago completo actualizan saldos y estado de la deuda."""
    store, user = await register_store_and_owner(db_session, 3040, "Tienda Abonos")
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Queso Campesino",
        category="Lácteos",
        presentation="500 g",
        cost=6000,
        price=8000,
        initial_stock=10,
        min_stock=2,
    )
    cust = await create_customer(db_session, store.id, "Don Alfonso")

    # Venta fiada: 3 quesos x $8.000 = $24.000 COP
    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 3}],
        payment_method="fiado",
        customer_id=cust.id,
    )
    rec = sale.receivable
    assert rec.amount == 24000
    assert rec.status == "pendiente"

    # Abono 1: $10.000 en Efectivo
    pay1, rec_after1, bal1 = await register_payment(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        receivable_id=rec.id,
        amount=10000,
        payment_method="efectivo",
    )
    assert pay1.amount == 10000
    assert pay1.payment_method == "efectivo"
    assert bal1 == 14000
    assert rec_after1.status == "pendiente"

    # Verificar movimiento en caja
    stmt_cash1 = select(CashMovement).where(
        CashMovement.store_id == store.id,
        CashMovement.amount == 10000,
    )
    cm1 = (await db_session.execute(stmt_cash1)).scalar_one()
    assert cm1.movement_type == "entrada"
    assert cm1.payment_method == "efectivo"

    # Abono 2: Pago completo restante ($14.000) en Transferencia
    pay2, rec_after2, bal2 = await register_payment(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        receivable_id=rec.id,
        amount=14000,
        payment_method="transferencia",
    )
    assert pay2.amount == 14000
    assert pay2.payment_method == "transferencia"
    assert bal2 == 0
    assert rec_after2.status == "pagada"

    # Verificar movimiento en caja
    stmt_cash2 = select(CashMovement).where(
        CashMovement.store_id == store.id,
        CashMovement.amount == 14000,
    )
    cm2 = (await db_session.execute(stmt_cash2)).scalar_one()
    assert cm2.movement_type == "entrada"
    assert cm2.payment_method == "transferencia"


@pytest.mark.asyncio
async def test_invalid_abonos_rejected(db_session: AsyncSession):
    """Prueba 6: Abonos negativos, superiores al saldo o sobre deuda pagada son rechazados."""
    store, user = await register_store_and_owner(db_session, 3050, "Tienda Rechazos")
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Café Sello Rojo",
        category="Abarrotes",
        presentation="500 g",
        cost=7000,
        price=10000,
        initial_stock=10,
        min_stock=2,
    )
    cust = await create_customer(db_session, store.id, "Doña Florinda")

    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 1}],
        payment_method="fiado",
        customer_id=cust.id,
    )
    rec = sale.receivable  # Monto: $10.000

    # 1. Abono negativo o cero
    with pytest.raises(InvalidPaymentAmountError):
        await register_payment(db_session, store.id, user.id, rec.id, amount=0, payment_method="efectivo")

    with pytest.raises(InvalidPaymentAmountError):
        await register_payment(db_session, store.id, user.id, rec.id, amount=-5000, payment_method="efectivo")

    # 2. Abono superior al saldo pendiente ($15.000 cuando la deuda es $10.000)
    with pytest.raises(PaymentExceedsBalanceError):
        await register_payment(db_session, store.id, user.id, rec.id, amount=15000, payment_method="efectivo")

    # Pagar la deuda completa
    await register_payment(db_session, store.id, user.id, rec.id, amount=10000, payment_method="efectivo")

    # 3. Intentar abonar a deuda ya pagada
    with pytest.raises(DebtAlreadyPaidError):
        await register_payment(db_session, store.id, user.id, rec.id, amount=1000, payment_method="efectivo")


@pytest.mark.asyncio
async def test_abono_history_and_balance_audit(db_session: AsyncSession):
    """Prueba 7: Historial cronológico de abonos y cuadre exacto de saldo."""
    store, user = await register_store_and_owner(db_session, 3060, "Tienda Cuadre")
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Leche Alquería",
        category="Lácteos",
        presentation="1 L",
        cost=3500,
        price=5000,
        initial_stock=20,
        min_stock=2,
    )
    cust = await create_customer(db_session, store.id, "Profesor Jirafales")

    # Venta fiada: 10 leches x $5.000 = $50.000
    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 10}],
        payment_method="fiado",
        customer_id=cust.id,
    )
    rec = sale.receivable

    # 3 abonos sucesivos
    await register_payment(db_session, store.id, user.id, rec.id, 10000, "efectivo")
    await register_payment(db_session, store.id, user.id, rec.id, 15000, "transferencia")
    await register_payment(db_session, store.id, user.id, rec.id, 20000, "efectivo")

    history = await get_debt_payments_history(db_session, store.id, rec.id)
    assert len(history) == 3
    assert [p.amount for p in history] == [10000, 15000, 20000]

    # Cuadre contable estricto: valor_deuda == sum(abonos) + saldo_pendiente
    reloaded_rec = await get_receivable_by_id(db_session, store.id, rec.id)
    assert reloaded_rec is not None
    total_abonos = sum(p.amount for p in history)
    assert total_abonos == 45000
    assert reloaded_rec.pending_balance == 5000
    assert reloaded_rec.amount == total_abonos + reloaded_rec.pending_balance


@pytest.mark.asyncio
async def test_idempotency_prevents_duplicate_fiado_sale_and_abono(db_session: AsyncSession):
    """Prueba 8: Idempotencia en venta fiada y abono previene registros duplicados."""
    store, user = await register_store_and_owner(db_session, 3070, "Tienda Idempotencia")
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Huevos AA",
        category="Abarrotes",
        presentation="Panal x30",
        cost=14000,
        price=18000,
        initial_stock=10,
        min_stock=2,
    )
    cust = await create_customer(db_session, store.id, "Don Ramón")

    token_sale = "token_sale_fiado_123"
    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 1}],
        payment_method="fiado",
        customer_id=cust.id,
        idempotency_key=token_sale,
    )
    rec_id = sale.receivable.id

    # Reintento con la misma clave debe ser rechazado
    from app.services.sales_service import IdempotencyViolationError as SaleIdempotencyError
    from app.services.credit_service import IdempotencyViolationError as PaymentIdempotencyError

    with pytest.raises(SaleIdempotencyError):
        await create_sale(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            items=[{"product_id": prod.id, "quantity": 1}],
            payment_method="fiado",
            customer_id=cust.id,
            idempotency_key=token_sale,
        )

    # Abono con idempotencia
    token_abono = "token_abono_456"
    await register_payment(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        receivable_id=rec_id,
        amount=5000,
        payment_method="efectivo",
        idempotency_key=token_abono,
    )

    with pytest.raises(PaymentIdempotencyError):
        await register_payment(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            receivable_id=rec_id,
            amount=5000,
            payment_method="efectivo",
            idempotency_key=token_abono,
        )


@pytest.mark.asyncio
async def test_concurrent_abonos_real_concurrency_independent_sessions(db_session: AsyncSession):
    """
    Prueba 9: Concurrencia real con dos sesiones independientes sobre la misma deuda.
    Una deuda con saldo de 20.000 recibe dos abonos simultáneos de 15.000.
    Uno de los dos debe tener éxito y el otro debe fallar por saldo insuficiente;
    el saldo nunca queda negativo.
    """
    store, user = await register_store_and_owner(db_session, 3080, "Tienda Concurrencia Abonos")
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Lentejas",
        category="Abarrotes",
        presentation="500 g",
        cost=1500,
        price=2000,
        initial_stock=20,
        min_stock=2,
    )
    cust = await create_customer(db_session, store.id, "Ñoño")

    # Venta fiada: 10 lentejas x $2.000 = $20.000
    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 10}],
        payment_method="fiado",
        customer_id=cust.id,
    )
    rec_id = sale.receivable.id

    async def execute_abono(session_factory, abono_amount: int):
        async with session_factory() as local_session:
            return await register_payment(
                session=local_session,
                store_id=store.id,
                user_id=user.id,
                receivable_id=rec_id,
                amount=abono_amount,
                payment_method="efectivo",
            )

    # Ejecutar 2 abonos de $15.000 simultáneos compitiendo por un saldo de $20.000
    results = await asyncio.gather(
        execute_abono(TestingSessionLocal, 15000),
        execute_abono(TestingSessionLocal, 15000),
        return_exceptions=True,
    )

    successes = [r for r in results if not isinstance(r, Exception)]
    failures = [r for r in results if isinstance(r, Exception)]

    # Exactamente uno tiene éxito y el otro es rechazado por exceder el saldo
    assert len(successes) == 1
    assert len(failures) == 1
    assert isinstance(failures[0], PaymentExceedsBalanceError)

    # Verificar saldo final en una sesión fresca
    async with TestingSessionLocal() as check_session:
        rec_final = await get_receivable_by_id(check_session, store.id, rec_id)
        assert rec_final is not None
        assert rec_final.paid_amount == 15000
        assert rec_final.pending_balance == 5000
        assert rec_final.status == "pendiente"


@pytest.mark.asyncio
async def test_cancel_fiado_sale_without_abonos_restores_stock_cancels_debt_no_cash(db_session: AsyncSession):
    """Prueba 10: Anulación de venta fiada sin abonos repone stock, anula deuda y NO genera salida de caja."""
    store, user = await register_store_and_owner(db_session, 3090, "Tienda Anulación Fiado")
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Atún Van Camps",
        category="Abarrotes",
        presentation="160 g",
        cost=5000,
        price=7000,
        initial_stock=10,
        min_stock=2,
    )
    cust = await create_customer(db_session, store.id, "Doña Clotilde")

    # Venta fiada: 4 atunes = $28.000 (Stock baja a 6)
    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 4}],
        payment_method="fiado",
        customer_id=cust.id,
    )
    rec_id = sale.receivable.id
    await db_session.refresh(prod)
    assert prod.current_stock == 6

    # Anular la venta fiada
    cancelled_sale = await cancel_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        sale_id=sale.id,
        reason="Cliente canceló el pedido",
    )
    assert cancelled_sale.status == "anulada"

    # 1. Stock repuesto a 10
    await db_session.refresh(prod)
    assert prod.current_stock == 10

    # 2. Deuda marcada como anulada
    rec = await get_receivable_by_id(db_session, store.id, rec_id)
    assert rec is not None
    assert rec.status == "anulada"

    # 3. NO hay movimiento de dinero de salida en caja (porque no hubo dinero de entrada)
    stmt_cash = select(CashMovement).where(
        CashMovement.store_id == store.id,
        CashMovement.movement_type == "salida",
    )
    cash_out = (await db_session.execute(stmt_cash)).scalars().all()
    assert len(cash_out) == 0


@pytest.mark.asyncio
async def test_cancel_fiado_sale_with_abonos_rejected(db_session: AsyncSession):
    """Prueba 11: Anular una venta fiada que ya tiene abonos es rechazado para evitar descuadres."""
    store, user = await register_store_and_owner(db_session, 3100, "Tienda Bloqueo Anulación")
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Chocolate Corona",
        category="Abarrotes",
        presentation="500 g",
        cost=4000,
        price=6000,
        initial_stock=10,
        min_stock=2,
    )
    cust = await create_customer(db_session, store.id, "Jaimito el Cartero")

    # Venta fiada de $18.000 (3 unidades)
    sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 3}],
        payment_method="fiado",
        customer_id=cust.id,
    )

    # Cliente hace un abono de $5.000
    await register_payment(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        receivable_id=sale.receivable.id,
        amount=5000,
        payment_method="efectivo",
    )

    # Intentar anular la venta fiada con abonos debe fallar
    with pytest.raises(SaleError, match="ya tiene abonos registrados"):
        await cancel_sale(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            sale_id=sale.id,
            reason="Error en pedido",
        )

    # Venta y deuda siguen confirmadas
    await db_session.refresh(sale)
    assert sale.status == "confirmada"


@pytest.mark.asyncio
async def test_credit_multi_store_isolation(db_session: AsyncSession):
    """Prueba 12: Aislamiento estricto de clientes, deudas y abonos entre tiendas."""
    storeA, userA = await register_store_and_owner(db_session, 3110, "Tienda A")
    storeB, userB = await register_store_and_owner(db_session, 3120, "Tienda B")

    prodA, _ = await create_product(db_session, storeA.id, userA.id, "Prod A", "Abarrotes", "1 u", 1000, 2000, 10, 2)
    prodB, _ = await create_product(db_session, storeB.id, userB.id, "Prod B", "Abarrotes", "1 u", 1000, 2000, 10, 2)

    custA = await create_customer(db_session, storeA.id, "Cliente Tienda A")
    custB = await create_customer(db_session, storeB.id, "Cliente Tienda B")

    saleA = await create_sale(db_session, storeA.id, userA.id, [{"product_id": prodA.id, "quantity": 1}], "fiado", custA.id)
    saleB = await create_sale(db_session, storeB.id, userB.id, [{"product_id": prodB.id, "quantity": 1}], "fiado", custB.id)

    # Tienda A no puede ver deuda de Tienda B
    debt_b_from_a = await get_receivable_by_id(db_session, storeA.id, saleB.receivable.id)
    assert debt_b_from_a is None

    # Tienda A no puede abonar a deuda de Tienda B
    with pytest.raises(DebtNotFoundError):
        await register_payment(db_session, storeA.id, userA.id, saleB.receivable.id, 1000, "efectivo")

    # Resumen de cartera independiente
    sumA = await get_store_debt_summary(db_session, storeA.id)
    sumB = await get_store_debt_summary(db_session, storeB.id)

    assert sumA["saldo_total_pendiente"] == 2000
    assert sumB["saldo_total_pendiente"] == 2000
    assert sumA["deudas_pendientes_count"] == 1
    assert sumB["deudas_pendientes_count"] == 1
