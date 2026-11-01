"""Pruebas para el módulo de informes de ventas, gastos y resumen financiero (Fase 4)."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.credit_service import register_payment
from app.services.customer_service import create_customer
from app.services.expense_service import create_expense
from app.services.product_service import create_product
from app.services.report_service import (
    get_expenses_report,
    get_financial_summary,
    get_period_bounds,
    get_sales_report,
)
from app.services.sales_service import cancel_sale, create_sale
from app.services.store_service import register_store_and_owner


@pytest.mark.asyncio
async def test_sales_report_excludes_cancelled_sales(db_session: AsyncSession):
    """
    Verifica que el informe de ventas excluya de forma estricta las ventas anuladas
    en sus totales y desglose, pero contabilice la cantidad de anulaciones para auditoría.
    """
    store, user = await register_store_and_owner(db_session, 8101, "Tienda Reportes Ventas")

    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Arroz Florhuila",
        category="Abarrotes",
        presentation="1 kg",
        cost=3000,
        price=4500,
        initial_stock=50,
        min_stock=5,
    )

    # Venta 1: Efectivo ($9.000)
    await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 2}],
        payment_method="efectivo",
    )

    # Venta 2: Transferencia ($13.500)
    await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 3}],
        payment_method="transferencia",
    )

    # Venta 3: Efectivo ($4.500) que será anulada
    sale_to_cancel = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 1}],
        payment_method="efectivo",
    )
    await cancel_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        sale_id=sale_to_cancel.id,
        reason="Cliente devolvió el producto",
    )

    start_utc, end_utc, _ = get_period_bounds("hoy")
    report = await get_sales_report(db_session, store.id, start_utc, end_utc)

    # Totales activos (excluyen los 4.500 de la venta anulada)
    assert report["total_sales"] == 22500  # 9000 + 13500
    assert report["sales_count"] == 2
    assert report["by_payment_method"]["efectivo"] == 9000
    assert report["by_payment_method"]["transferencia"] == 13500
    assert report["by_payment_method"]["fiado"] == 0

    # Auditoría de anulaciones
    assert report["cancelled_count"] == 1
    assert report["cancelled_total"] == 4500


@pytest.mark.asyncio
async def test_expenses_report_categories_and_percentages(db_session: AsyncSession):
    """Verifica que el informe de gastos desglose por categorías con porcentajes y montos correctos."""
    store, user = await register_store_and_owner(db_session, 8102, "Tienda Reportes Gastos")

    await create_expense(db_session, store.id, user.id, "Luz", "Servicios públicos", 60000, "efectivo")
    await create_expense(db_session, store.id, user.id, "Arriendo", "Arriendo", 140000, "transferencia")

    start_utc, end_utc, _ = get_period_bounds("hoy")
    report = await get_expenses_report(db_session, store.id, start_utc, end_utc)

    assert report["total_expenses"] == 200000
    assert report["expenses_count"] == 2
    assert report["by_payment_method"]["efectivo"] == 60000
    assert report["by_payment_method"]["transferencia"] == 140000

    cats = report["categories_breakdown"]
    assert len(cats) == 2
    # El de mayor valor va de primero
    assert cats[0]["category"] == "Arriendo"
    assert cats[0]["total"] == 140000
    assert cats[0]["percentage"] == 70.0

    assert cats[1]["category"] == "Servicios públicos"
    assert cats[1]["total"] == 60000
    assert cats[1]["percentage"] == 30.0


@pytest.mark.asyncio
async def test_financial_summary_differentiates_fiados_and_abonos_without_double_counting(
    db_session: AsyncSession,
):
    """
    Prueba clave de cuadre financiero y arqueo de caja:
    1. Venta de contado en efectivo: $50.000 (entra dinero real a caja).
    2. Venta de contado por transferencia: $30.000 (entra dinero a bancos).
    3. Venta a crédito (fiado): $40.000 (genera deuda, NO ingresa dinero en caja).
    4. Abono de $15.000 sobre la deuda anterior en efectivo (aquí SÍ entra dinero a caja).
    5. Gasto en efectivo: $20.000.
    6. Gasto por transferencia: $10.000.

    Verificación esperada:
    - Ventas facturadas: $120.000
    - Ingresos reales recaudados: $95.000 (50k + 30k + 15k)
    - Gastos pagados: $30.000
    - Flujo neto de caja: $65.000 ($95.000 - $30.000)
    - Caja en efectivo: $45.000 ($50.000 + $15.000 - $20.000)
    - Bancos/Transferencias: $20.000 ($30.000 - $10.000)
    - Total de dinero nunca duplica la venta fiada de $40.000.
    """
    store, user = await register_store_and_owner(db_session, 8103, "Tienda Cuadre Financiero")

    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Aceite Vegetal",
        category="Abarrotes",
        presentation="1000 ml",
        cost=7000,
        price=10000,
        initial_stock=100,
        min_stock=10,
    )

    cust = await create_customer(db_session, store.id, "Vecino Don Luis")

    # 1. Venta en efectivo: 5 unidades x $10.000 = $50.000
    await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 5}],
        payment_method="efectivo",
    )

    # 2. Venta en transferencia: 3 unidades x $10.000 = $30.000
    await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 3}],
        payment_method="transferencia",
    )

    # 3. Venta fiada: 4 unidades x $10.000 = $40.000 (genera Receivable)
    fiado_sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 4}],
        payment_method="fiado",
        customer_id=cust.id,
    )
    rec_id = fiado_sale.receivable.id

    # 4. Abono de $15.000 en efectivo a la deuda fiada
    await register_payment(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        receivable_id=rec_id,
        amount=15000,
        payment_method="efectivo",
    )

    # 5. Gastos
    await create_expense(db_session, store.id, user.id, "Aseo", "Otros", 20000, "efectivo")
    await create_expense(db_session, store.id, user.id, "Internet", "Servicios públicos", 10000, "transferencia")

    # Generar resumen financiero del periodo
    start_utc, end_utc, _ = get_period_bounds("hoy")
    summary = await get_financial_summary(db_session, store.id, start_utc, end_utc)

    # 1. Ventas
    assert summary["ventas_totales"] == 120000
    assert summary["ventas_contado_efectivo"] == 50000
    assert summary["ventas_contado_transferencia"] == 30000
    assert summary["ventas_fiadas"] == 40000
    assert summary["cantidad_ventas"] == 3

    # 2. Abonos
    assert summary["abonos_efectivo"] == 15000
    assert summary["abonos_transferencia"] == 0
    assert summary["total_abonos"] == 15000

    # 3. Ingresos Reales
    assert summary["total_ingresos_reales"] == 95000
    assert summary["ingresos_reales_efectivo"] == 65000  # 50k ventas + 15k abono
    assert summary["ingresos_reales_transferencia"] == 30000

    # 4. Gastos
    assert summary["total_gastos"] == 30000
    assert summary["gastos_efectivo"] == 20000
    assert summary["gastos_transferencia"] == 10000

    # 5. Balance Neto y Arqueo
    assert summary["balance_neto"] == 65000  # 95k - 30k
    assert summary["caja_efectivo_neta"] == 45000  # 65k - 20k
    assert summary["bancos_transferencia_neta"] == 20000  # 30k - 10k

    # 6. Auditoría de movimientos de caja
    assert summary["cash_movements_entradas"] == 95000
    assert summary["cash_movements_salidas"] == 30000


@pytest.mark.asyncio
async def test_reports_multi_store_isolation(db_session: AsyncSession):
    """Verifica que los informes no mezclen transacciones de diferentes tiendas."""
    store1, user1 = await register_store_and_owner(db_session, 8104, "Tienda Uno")
    store2, user2 = await register_store_and_owner(db_session, 8105, "Tienda Dos")

    await create_expense(db_session, store1.id, user1.id, "Gasto 1", "Otros", 50000, "efectivo")
    await create_expense(db_session, store2.id, user2.id, "Gasto 2", "Otros", 70000, "efectivo")

    start_utc, end_utc, _ = get_period_bounds("hoy")

    rep1 = await get_expenses_report(db_session, store1.id, start_utc, end_utc)
    rep2 = await get_expenses_report(db_session, store2.id, start_utc, end_utc)

    assert rep1["total_expenses"] == 50000
    assert rep2["total_expenses"] == 70000


def test_period_bounds_calculation():
    """Verifica que los cálculos de periodos generen rangos válidos ordenados en UTC."""
    for period in ["hoy", "ayer", "esta_semana", "este_mes", "mes_anterior"]:
        start_utc, end_utc, label = get_period_bounds(period)
        assert start_utc < end_utc
        assert len(label) > 0
