"""Pruebas unitarias y de integración para la API de la Telegram Mini App (Fase 5)."""

from datetime import datetime, timezone
import hashlib
import hmac
import json
from urllib.parse import quote
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.main import app
from app.services.credit_service import register_payment
from app.services.customer_service import create_customer
from app.services.expense_service import create_expense
from app.services.product_service import create_product
from app.services.sales_service import cancel_sale, create_sale
from app.services.store_service import register_store_and_owner


def generate_tma_init_data(
    bot_token: str,
    telegram_id: int,
    first_name: str = "Luis",
    auth_date: int | None = None,
) -> str:
    """Genera una cadena 'initData' con firma HMAC-SHA256 criptográficamente válida."""
    if auth_date is None:
        auth_date = int(datetime.now(timezone.utc).timestamp())

    user_json = json.dumps({"id": telegram_id, "first_name": first_name}, separators=(",", ":"))
    params = {
        "auth_date": str(auth_date),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": user_json,
    }
    check_string = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    hash_signature = hmac.new(secret_key, check_string.encode("utf-8"), hashlib.sha256).hexdigest()

    # Retornar query string codificada
    return f"auth_date={auth_date}&query_id=AAHdF6IQAAAAAN0XohDhrOrc&user={quote(user_json)}&hash={hash_signature}"


@pytest.mark.asyncio
async def test_tma_auth_validation_and_rejections(db_session: AsyncSession, async_client: AsyncClient):
    """
    Verifica que la seguridad de TMA:
    1. Acepte initData con firma HMAC válida y reciente.
    2. Rechace peticiones sin encabezado Authorization (401).
    3. Rechace initData alterado con firma inválida (401).
    4. Rechace initData expirado (> 1 hora) (401).
    5. Rechace usuarios no registrados en la base de datos (401).
    """
    settings = get_settings()
    store, user = await register_store_and_owner(db_session, 9001, "Tienda Auth Test")

    valid_token = generate_tma_init_data(settings.BOT_TOKEN, 9001, "Don Luis")

    client = async_client
    # 1. Petición sin encabezado -> 401
    res_no_auth = await client.get("/api/miniapp/inicio")
    assert res_no_auth.status_code == 401

    # 2. Petición con firma alterada -> 401
    tampered = valid_token.replace("Don%20Luis", "Hacker")
    res_tampered = await client.get(
        "/api/miniapp/inicio",
        headers={"Authorization": f"tma {tampered}"},
    )
    assert res_tampered.status_code == 401

    # 3. Petición con auth_date expirada (2 horas atrás = 7200s) -> 401
    past_time = int(datetime.now(timezone.utc).timestamp()) - 7200
    expired_token = generate_tma_init_data(settings.BOT_TOKEN, 9001, "Don Luis", auth_date=past_time)
    res_expired = await client.get(
        "/api/miniapp/inicio",
        headers={"Authorization": f"tma {expired_token}"},
    )
    assert res_expired.status_code == 401

    # 4. Usuario no registrado en la base de datos -> 401
    unregistered_token = generate_tma_init_data(settings.BOT_TOKEN, 9999999, "Desconocido")
    res_unregistered = await client.get(
        "/api/miniapp/inicio",
        headers={"Authorization": f"tma {unregistered_token}"},
    )
    assert res_unregistered.status_code == 401

    # 5. Petición válida -> 200 OK
    res_valid = await client.get(
        "/api/miniapp/inicio",
        headers={"Authorization": f"tma {valid_token}"},
    )
    assert res_valid.status_code == 200
    data = res_valid.json()
    assert data["greeting_name"] == "Don Luis"
    assert data["store_name"] == "Tienda Auth Test"


@pytest.mark.asyncio
async def test_miniapp_inicio_and_financial_rules(db_session: AsyncSession, async_client: AsyncClient):
    """
    Verifica los datos de la pantalla Inicio (Mockup 01):
    - Ventas del día: incluye fiados.
    - Dinero recibido: incluye abonos del día y excluye fiados.
    - Gastos pagados.
    - Fiados pendientes: refleja el saldo ACTUAL total de la tienda (no suma del día).
    - Alerta de reposición de stock.
    """
    settings = get_settings()
    store, user = await register_store_and_owner(db_session, 9002, "Tienda Inicio Test")

    # Crear productos: uno bajo y uno normal
    prod1, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Arroz 1 kg",
        category="Abarrotes",
        presentation="1 kg",
        cost=3800,
        price=5000,
        initial_stock=6,
        min_stock=10,  # Stock bajo (6 <= 10)
    )

    cust = await create_customer(db_session, store.id, "Ana Gómez")

    # Venta 1 de contado en efectivo: 2 unidades x $5.000 = $10.000
    await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod1.id, "quantity": 2}],
        payment_method="efectivo",
    )

    # Venta 2 a crédito (fiado): 1 unidad x $5.000 = $5.000
    fiado_sale = await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod1.id, "quantity": 1}],
        payment_method="fiado",
        customer_id=cust.id,
    )

    # Abono de $2.000 a la deuda
    await register_payment(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        receivable_id=fiado_sale.receivable.id,
        amount=2000,
        payment_method="efectivo",
    )

    # Gasto de $3.000 en efectivo
    await create_expense(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        concept="Bolsas",
        category="Compra de elementos",
        amount=3000,
        payment_method="efectivo",
    )

    init_data = generate_tma_init_data(settings.BOT_TOKEN, 9002, "Ana")

    client = async_client
    res = await client.get("/api/miniapp/inicio", headers={"Authorization": f"tma {init_data}"})
    assert res.status_code == 200
    data = res.json()

    assert data["greeting_name"] == "Ana"
    assert data["ventas_del_dia"] == 15000  # 10k contado + 5k fiado
    assert data["dinero_recibido"] == 12000  # 10k venta contado + 2k abono
    assert data["gastos_pagados"] == 3000
    assert data["fiados_pendientes"] == 3000  # 5k original - 2k abonado = 3k saldo actual
    assert data["abonos_del_dia"] == 2000
    assert data["stock_alert"]["has_alert"] is True
    assert data["stock_alert"]["low_count"] == 1


@pytest.mark.asyncio
async def test_miniapp_inventario_list_and_detail(db_session: AsyncSession, async_client: AsyncClient):
    """Verifica la lista con buscador/filtros y el detalle de producto en inventario (Mockup 02)."""
    settings = get_settings()
    store, user = await register_store_and_owner(db_session, 9003, "Tienda Inventario Test")

    p1, _ = await create_product(db_session, store.id, user.id, "Arroz Diana", "Abarrotes", "1 kg", 3000, 4500, 4, 10)
    p2, _ = await create_product(db_session, store.id, user.id, "Leche Alquería", "Lácteos", "1 L", 2500, 3800, 15, 5)

    init_data = generate_tma_init_data(settings.BOT_TOKEN, 9003, "Carlos")

    client = async_client
    # 1. Listar todos
    res = await client.get("/api/miniapp/inventario", headers={"Authorization": f"tma {init_data}"})
    assert res.status_code == 200
    data = res.json()
    assert data["total_count"] == 2
    assert "Abarrotes" in data["categories"]
    assert "Lácteos" in data["categories"]

    # 2. Buscar por texto
    res_search = await client.get("/api/miniapp/inventario?search=leche", headers={"Authorization": f"tma {init_data}"})
    data_search = res_search.json()
    assert data_search["total_count"] == 1
    assert data_search["products"][0]["name"] == "Leche Alquería"

    # 3. Filtrar por estado bajo
    res_status = await client.get("/api/miniapp/inventario?status=bajo", headers={"Authorization": f"tma {init_data}"})
    data_status = res_status.json()
    assert data_status["total_count"] == 1
    assert data_status["products"][0]["name"] == "Arroz Diana"
    assert data_status["products"][0]["units_below_min"] == 6

    # 4. Detalle individual
    res_det = await client.get(f"/api/miniapp/inventario/{p1.id}", headers={"Authorization": f"tma {init_data}"})
    assert res_det.status_code == 200
    det = res_det.json()
    assert det["name"] == "Arroz Diana"
    assert det["units_below_min"] == 6
    assert "Conviene reponer" in det["reponer_msg"]


@pytest.mark.asyncio
async def test_miniapp_ventas_periods_and_detail(db_session: AsyncSession, async_client: AsyncClient):
    """Verifica listado de ventas por periodos y detalle excluyendo anuladas de totales (Mockup 03)."""
    settings = get_settings()
    store, user = await register_store_and_owner(db_session, 9004, "Tienda Ventas Test")

    prod, _ = await create_product(db_session, store.id, user.id, "Panela", "Abarrotes", "500 g", 1500, 2500, 20, 5)

    # Venta activa ($5.000)
    sale1 = await create_sale(db_session, store.id, user.id, [{"product_id": prod.id, "quantity": 2}], "efectivo")

    # Venta anulada ($2.500)
    sale2 = await create_sale(db_session, store.id, user.id, [{"product_id": prod.id, "quantity": 1}], "efectivo")
    await cancel_sale(db_session, store.id, user.id, sale2.id, "Devolución")

    init_data = generate_tma_init_data(settings.BOT_TOKEN, 9004, "Marta")

    client = async_client
    res = await client.get("/api/miniapp/ventas?period=hoy", headers={"Authorization": f"tma {init_data}"})
    assert res.status_code == 200
    data = res.json()

    # Solo suma venta activa ($5.000)
    assert data["total_sales"] == 5000
    assert data["sales_count"] == 1
    # La lista contiene ambas (activa y anulada marcada)
    assert len(data["sales"]) == 2

    # Detalle de la venta activa
    res_det = await client.get(f"/api/miniapp/ventas/{sale1.id}", headers={"Authorization": f"tma {init_data}"})
    assert res_det.status_code == 200
    det = res_det.json()
    assert det["total"] == 5000
    assert det["dinero_recibido"] == 5000
    assert det["pendiente_por_cobrar"] == 0
    assert len(det["items"]) == 1


@pytest.mark.asyncio
async def test_miniapp_reportes_and_fiados_and_gastos(db_session: AsyncSession, async_client: AsyncClient):
    """Verifica las pantallas de Reportes (Mockup 04), Fiados (Mockup 05) y Gastos y Caja (Mockup 06)."""
    settings = get_settings()
    store, user = await register_store_and_owner(db_session, 9005, "Tienda Completa Test")

    prod, _ = await create_product(db_session, store.id, user.id, "Huevos", "Abarrotes", "Panal 30", 12000, 16000, 10, 2)
    cust = await create_customer(db_session, store.id, "Carlos Ruiz")

    # Venta fiada
    sale = await create_sale(db_session, store.id, user.id, [{"product_id": prod.id, "quantity": 1}], "fiado", customer_id=cust.id)

    # Gasto
    await create_expense(db_session, store.id, user.id, "Luz", "Servicios públicos", 15000, "efectivo")

    init_data = generate_tma_init_data(settings.BOT_TOKEN, 9005, "Dueño")

    client = async_client
    # 1. Reportes hoy
    res_rep_hoy = await client.get("/api/miniapp/reportes?period=hoy", headers={"Authorization": f"tma {init_data}"})
    assert res_rep_hoy.status_code == 200
    data_rep = res_rep_hoy.json()
    assert data_rep["cards"]["ventas_del_dia"] == 16000
    assert len(data_rep["top_products"]) == 1

    # 2. Reportes semana (con 7 barras diarias)
    res_rep_sem = await client.get("/api/miniapp/reportes?period=semana", headers={"Authorization": f"tma {init_data}"})
    assert res_rep_sem.status_code == 200
    data_sem = res_rep_sem.json()
    assert len(data_sem["daily_sales"]) == 7
    assert data_sem["period_totals"]["fiados_pendientes_actual"] == 16000

    # 3. Fiados (lista de clientes con deuda)
    res_fiados = await client.get("/api/miniapp/fiados", headers={"Authorization": f"tma {init_data}"})
    assert res_fiados.status_code == 200
    data_fiados = res_fiados.json()
    assert data_fiados["total_pendiente"] == 16000
    assert len(data_fiados["customers"]) == 1
    assert data_fiados["customers"][0]["name"] == "Carlos Ruiz"

    # 4. Detalle de fiado del cliente con movimientos
    res_cust_fiado = await client.get(f"/api/miniapp/fiados/{cust.id}", headers={"Authorization": f"tma {init_data}"})
    assert res_cust_fiado.status_code == 200
    data_cust = res_cust_fiado.json()
    assert data_cust["customer"]["pending_balance"] == 16000
    assert len(data_cust["movements"]) == 1
    assert data_cust["movements"][0]["type"] == "fiado"

    # 5. Gastos y Caja
    res_gc = await client.get("/api/miniapp/gastos-caja", headers={"Authorization": f"tma {init_data}"})
    assert res_gc.status_code == 200
    data_gc = res_gc.json()
    assert data_gc["gastos_pagados"]["total_gastos"] == 15000
    assert len(data_gc["gastos_pagados"]["items"]) == 1

    # 6. Entradas de dinero a caja
    res_ent = await client.get("/api/miniapp/entradas-caja", headers={"Authorization": f"tma {init_data}"})
    assert res_ent.status_code == 200

