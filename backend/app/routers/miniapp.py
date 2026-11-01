"""Rutas de la API para la Telegram Mini App de BarrioMarket (Fase 5 - Solo Lectura)."""

from datetime import datetime, time, timedelta
import calendar
import pytz
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth_tma import get_current_tma_store_and_user
from app.database import get_db
from app.models.cash import CashMovement
from app.models.customer import Customer
from app.models.expense import Expense
from app.models.payment import Payment
from app.models.product import Product
from app.models.receivable import Receivable
from app.models.sale import Sale, SaleItem
from app.models.store import Store
from app.models.user import User
from app.services.credit_service import get_customer_debts, get_store_debt_summary, get_store_pending_debts
from app.services.customer_service import get_customer_by_id, search_customers
from app.services.expense_service import get_expenses_summary, get_store_expenses
from app.services.product_service import get_low_stock_products, get_product_by_id, search_products
from app.services.report_service import (
    get_expenses_report,
    get_financial_summary,
    get_period_bounds,
    get_sales_report,
)
from app.services.sales_service import get_sale_by_id
from app.utils.currency import format_cop

BOGOTA_TZ = pytz.timezone("America/Bogota")

SPANISH_DAYS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
SPANISH_MONTHS = [
    "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"
]

miniapp_router = APIRouter(prefix="/api/miniapp", tags=["Telegram Mini App"])


def get_spanish_long_date(dt: datetime) -> str:
    """Retorna fecha en formato largo colombiano ej. 'Martes 13 de octubre de 2026'."""
    bogota_dt = dt.astimezone(BOGOTA_TZ) if dt.tzinfo else BOGOTA_TZ.localize(dt)
    day_name = SPANISH_DAYS[bogota_dt.weekday()]
    month_name = SPANISH_MONTHS[bogota_dt.month]
    return f"{day_name} {bogota_dt.day} de {month_name} de {bogota_dt.year}"


# =====================================================================
# 1. Pantalla INICIO (Mockup 01)
# =====================================================================

@miniapp_router.get("/inicio")
async def get_inicio(
    auth_data: tuple[Store, User, dict] = Depends(get_current_tma_store_and_user),
    session: AsyncSession = Depends(get_db),
):
    """
    Datos para la pantalla principal de la Mini App:
    - Saludo personalizado con el nombre de Telegram.
    - 4 tarjetas: Ventas del día, Dinero recibido, Gastos pagados, Fiados pendientes (saldo actual).
    - Abonos del día para la nota explicativa.
    - Alerta de productos por reponer.
    """
    store, user, user_info = auth_data
    start_utc, end_utc, _ = get_period_bounds("hoy")

    # Finanzas de hoy
    fin = await get_financial_summary(session, store.id, start_utc, end_utc)

    # Deuda total actual de la tienda (NUNCA suma del día)
    debt_summary = await get_store_debt_summary(session, store.id)

    # Alerta de stock bajo o agotado
    alert_prods = await get_low_stock_products(session, store.id)
    out_of_stock = sum(1 for p in alert_prods if p.current_stock == 0)
    low_stock = sum(1 for p in alert_prods if 0 < p.current_stock <= p.min_stock)
    has_stock_alert = len(alert_prods) > 0

    stock_alert_message = ""
    if has_stock_alert:
        parts = []
        if low_stock > 0:
            parts.append(f"{low_stock} con stock bajo")
        if out_of_stock > 0:
            parts.append(f"{out_of_stock} agotado")
        stock_alert_message = f"Hay productos para reponer: {' - '.join(parts)}. Revise su inventario."

    now_bogota = datetime.now(BOGOTA_TZ)

    return {
        "greeting_name": user_info.get("first_name", "Tendero"),
        "date_formatted": get_spanish_long_date(now_bogota),
        "store_name": store.name,
        "ventas_del_dia": fin["ventas_totales"],
        "dinero_recibido": fin["total_ingresos_reales"],
        "gastos_pagados": fin["total_gastos"],
        "fiados_pendientes": debt_summary["saldo_total_pendiente"],  # Saldo actual
        "abonos_del_dia": fin["total_abonos"],
        "stock_alert": {
            "has_alert": has_stock_alert,
            "low_count": low_stock,
            "out_count": out_of_stock,
            "message": stock_alert_message,
        },
    }


# =====================================================================
# 2. Pantalla INVENTARIO (Mockup 02)
# =====================================================================

@miniapp_router.get("/inventario")
async def get_inventario(
    search: str | None = Query(None),
    category: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    auth_data: tuple[Store, User, dict] = Depends(get_current_tma_store_and_user),
    session: AsyncSession = Depends(get_db),
):
    """Listado de productos con buscador y filtros de categoría y estado."""
    store, _, _ = auth_data

    # Obtener categorías activas de la tienda
    stmt_cats = (
        select(Product.category)
        .where(Product.store_id == store.id, Product.is_active == True)
        .distinct()
    )
    cats_res = await session.execute(stmt_cats)
    categories = sorted([c for c in cats_res.scalars().all() if c])

    products = await search_products(
        session=session,
        store_id=store.id,
        query_text=search,
        category=category,
        limit=200,
    )
    # Filtrar por estado manualmente (search_products no tiene status_filter)
    if status_filter:
        products = [p for p in products if p.status == status_filter]

    items = []
    for p in products:
        diff_min = max(0, p.min_stock - p.current_stock)
        items.append({
            "id": p.id,
            "name": p.name,
            "category": p.category,
            "presentation": p.presentation,
            "cost": p.cost,
            "price": p.price,
            "formatted_price": format_cop(p.price),
            "current_stock": p.current_stock,
            "min_stock": p.min_stock,
            "status": p.status,  # 'normal', 'bajo', 'agotado'
            "display_status": p.display_status,
            "units_below_min": diff_min,
        })

    return {
        "total_count": len(items),
        "categories": categories,
        "products": items,
    }


@miniapp_router.get("/inventario/{product_id}")
async def get_inventario_detail(
    product_id: int,
    auth_data: tuple[Store, User, dict] = Depends(get_current_tma_store_and_user),
    session: AsyncSession = Depends(get_db),
):
    """Detalle completo de un producto en inventario."""
    store, _, _ = auth_data
    prod = await get_product_by_id(session, store.id, product_id)
    if not prod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Producto no encontrado.")

    diff_min = max(0, prod.min_stock - prod.current_stock)
    reponer_msg = ""
    if prod.status == "agotado":
        reponer_msg = f"Producto agotado. Conviene reponer: está {prod.min_stock} unidades por debajo del mínimo definido."
    elif prod.status == "bajo":
        reponer_msg = f"Conviene reponer {prod.name}: está {diff_min} unidades por debajo del mínimo que definió para la tienda."

    return {
        "id": prod.id,
        "name": prod.name,
        "category": prod.category,
        "presentation": prod.presentation,
        "cost": prod.cost,
        "formatted_cost": format_cop(prod.cost),
        "price": prod.price,
        "formatted_price": format_cop(prod.price),
        "current_stock": prod.current_stock,
        "min_stock": prod.min_stock,
        "status": prod.status,
        "display_status": prod.display_status,
        "units_below_min": diff_min,
        "reponer_msg": reponer_msg,
    }


# =====================================================================
# 3. Pantalla VENTAS (Mockup 03)
# =====================================================================

@miniapp_router.get("/ventas")
async def get_ventas(
    period: str = Query("hoy"),  # 'hoy', 'semana', 'mes'
    search: str | None = Query(None),
    auth_data: tuple[Store, User, dict] = Depends(get_current_tma_store_and_user),
    session: AsyncSession = Depends(get_db),
):
    """Listado y resumen de ventas con pestañas Hoy / Semana / Mes y buscador."""
    store, _, _ = auth_data

    # Mapeo de periodos
    period_code = "esta_semana" if period == "semana" else ("este_mes" if period == "mes" else "hoy")
    start_utc, end_utc, label = get_period_bounds(period_code)

    stmt = (
        select(Sale)
        .where(
            Sale.store_id == store.id,
            Sale.created_at >= start_utc,
            Sale.created_at <= end_utc,
        )
        .options(
            selectinload(Sale.items).selectinload(SaleItem.product),
            selectinload(Sale.receivable).selectinload(Receivable.customer),
        )
        .order_by(Sale.created_at.desc())
    )
    sales = list((await session.execute(stmt)).scalars().all())

    # Filtrar por texto si se suministra (búsqueda por número o cliente)
    if search and search.strip():
        term = search.strip().lower()
        filtered = []
        for s in sales:
            c_name = s.receivable.customer.name.lower() if s.receivable and s.receivable.customer else ""
            if term in s.invoice_code.lower() or term in str(s.consecutive_number) or term in c_name:
                filtered.append(s)
        sales = filtered

    active_sales = [s for s in sales if s.status == "confirmada"]
    total_sales = sum(s.total for s in active_sales)
    fiados_total = sum(s.total for s in active_sales if s.payment_method == "fiado")

    items = []
    for s in sales:
        cust_name = s.receivable.customer.name if s.receivable and s.receivable.customer else None

        # Resumen de productos
        prods_text = ""
        if s.items:
            prods_parts = [f"{it.product.name} x {it.quantity}" for it in s.items[:3] if it.product]
            prods_text = " · ".join(prods_parts)
            if len(s.items) > 3:
                prods_text += f" (+{len(s.items)-3} más)"

        # Etiqueta de estado
        if s.status == "anulada":
            badge_label = "Anulada"
            badge_color = "red"
        elif s.payment_method == "fiado":
            badge_label = f"Fiado {cust_name or ''} · Pendiente por cobrar".strip()
            badge_color = "blue"
        elif s.payment_method == "transferencia":
            badge_label = "Transferencia · Completada"
            badge_color = "green"
        else:
            badge_label = "Efectivo · Completada"
            badge_color = "green"

        items.append({
            "id": s.id,
            "consecutive_number": s.consecutive_number,
            "invoice_code": s.invoice_code,
            "formatted_datetime": s.formatted_datetime,
            "formatted_time": s.formatted_time,
            "total": s.total,
            "formatted_total": format_cop(s.total),
            "payment_method": s.payment_method,
            "status": s.status,
            "badge_label": badge_label,
            "badge_color": badge_color,
            "customer_name": cust_name,
            "products_summary": prods_text,
        })

    return {
        "period": period,
        "period_label": label,
        "sales_count": len(active_sales),
        "total_sales": total_sales,
        "formatted_total_sales": format_cop(total_sales),
        "fiados_total": fiados_total,
        "formatted_fiados_total": format_cop(fiados_total),
        "sales": items,
    }


@miniapp_router.get("/ventas/{sale_id}")
async def get_venta_detail(
    sale_id: int,
    auth_data: tuple[Store, User, dict] = Depends(get_current_tma_store_and_user),
    session: AsyncSession = Depends(get_db),
):
    """Detalle completo de una venta con productos, forma de pago y dinero recibido."""
    store, _, _ = auth_data
    sale = await get_sale_by_id(session, store.id, sale_id)
    if not sale:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venta no encontrada.")

    customer_name = sale.receivable.customer.name if sale.receivable and sale.receivable.customer else None

    # Cálculo de dinero recibido vs pendiente
    if sale.payment_method == "fiado":
        dinero_recibido = sale.receivable.paid_amount if sale.receivable else 0
        pendiente = sale.receivable.pending_balance if sale.receivable else sale.total
    elif sale.status == "anulada":
        dinero_recibido = 0
        pendiente = 0
    else:
        dinero_recibido = sale.total
        pendiente = 0

    items_list = []
    for it in sale.items:
        items_list.append({
            "product_name": it.product.name if it.product else "Producto",
            "presentation": it.product.presentation if it.product else "",
            "quantity": it.quantity,
            "unit_price": it.unit_price,
            "formatted_unit_price": format_cop(it.unit_price),
            "subtotal": it.subtotal,
            "formatted_subtotal": format_cop(it.subtotal),
        })

    return {
        "id": sale.id,
        "invoice_code": sale.invoice_code,
        "formatted_datetime": sale.formatted_datetime,
        "total": sale.total,
        "formatted_total": format_cop(sale.total),
        "payment_method": sale.payment_method,
        "status": sale.status,
        "customer_name": customer_name,
        "dinero_recibido": dinero_recibido,
        "formatted_dinero_recibido": format_cop(dinero_recibido),
        "pendiente_por_cobrar": pendiente,
        "formatted_pendiente_por_cobrar": format_cop(pendiente),
        "items": items_list,
    }


# =====================================================================
# 4. Pantalla REPORTES (Mockup 04)
# =====================================================================

@miniapp_router.get("/reportes")
async def get_reportes(
    period: str = Query("hoy"),  # 'hoy', 'semana', 'mes'
    auth_data: tuple[Store, User, dict] = Depends(get_current_tma_store_and_user),
    session: AsyncSession = Depends(get_db),
):
    """
    Datos para la vista de reportes:
    - Pestaña 'Hoy': 4 tarjetas, productos más vendidos hoy, alerta de stock.
    - Pestaña 'Semana' (Últimos 7 días): gráfico de barras diarias y totales del periodo.
    - Pestaña 'Mes': totales acumulados y productos más vendidos.
    """
    store, _, _ = auth_data
    now_bogota = datetime.now(BOGOTA_TZ)

    # Deuda total pendiente actual (siempre es saldo actual, nunca suma de periodo)
    debt_summary = await get_store_debt_summary(session, store.id)
    saldo_fiados_actual = debt_summary["saldo_total_pendiente"]

    if period == "semana":
        # Últimos 7 días exactos
        today_date = now_bogota.date()
        start_date = today_date - timedelta(days=6)
        start_utc = BOGOTA_TZ.localize(datetime.combine(start_date, time.min)).astimezone(pytz.utc)
        end_utc = BOGOTA_TZ.localize(datetime.combine(today_date, time.max)).astimezone(pytz.utc)

        fin = await get_financial_summary(session, store.id, start_utc, end_utc)

        # Generar las 7 barras diarias
        daily_bars = []
        for i in range(7):
            cur_date = start_date + timedelta(days=i)
            c_start = BOGOTA_TZ.localize(datetime.combine(cur_date, time.min)).astimezone(pytz.utc)
            c_end = BOGOTA_TZ.localize(datetime.combine(cur_date, time.max)).astimezone(pytz.utc)

            day_sales = await get_sales_report(session, store.id, c_start, c_end)
            daily_bars.append({
                "date_str": cur_date.strftime("%d/%m"),
                "day_number": cur_date.day,
                "day_name": SPANISH_DAYS[cur_date.weekday()][:3],
                "total": day_sales["total_sales"],
                "formatted_total": format_cop(day_sales["total_sales"]),
            })

        return {
            "period": "semana",
            "period_label": f"Últimos 7 días · {start_date.strftime('%d')}-{today_date.strftime('%d de %B de %Y')}",
            "daily_sales": daily_bars,
            "period_totals": {
                "vendido": fin["ventas_totales"],
                "dinero_recibido": fin["total_ingresos_reales"],
                "gastos_pagados": fin["total_gastos"],
                "fiados_pendientes_actual": saldo_fiados_actual,
            },
        }

    elif period == "mes":
        start_utc, end_utc, label = get_period_bounds("este_mes")
        fin = await get_financial_summary(session, store.id, start_utc, end_utc)

        return {
            "period": "mes",
            "period_label": label,
            "period_totals": {
                "vendido": fin["ventas_totales"],
                "dinero_recibido": fin["total_ingresos_reales"],
                "gastos_pagados": fin["total_gastos"],
                "fiados_pendientes_actual": saldo_fiados_actual,
            },
        }

    else:  # "hoy"
        start_utc, end_utc, label = get_period_bounds("hoy")
        fin = await get_financial_summary(session, store.id, start_utc, end_utc)

        # Productos más vendidos hoy (solo confirmadas)
        stmt_top = (
            select(
                Product.name,
                func.sum(SaleItem.quantity).label("total_qty"),
                func.sum(SaleItem.subtotal).label("total_amount"),
            )
            .join(Sale, Sale.id == SaleItem.sale_id)
            .join(Product, Product.id == SaleItem.product_id)
            .where(
                Sale.store_id == store.id,
                Sale.created_at >= start_utc,
                Sale.created_at <= end_utc,
                Sale.status == "confirmada",
            )
            .group_by(Product.name)
            .order_by(func.sum(SaleItem.subtotal).desc())
            .limit(5)
        )
        top_res = await session.execute(stmt_top)
        top_products = [
            {
                "name": r[0],
                "quantity": int(r[1]),
                "total": int(r[2]),
                "formatted_total": format_cop(int(r[2])),
            }
            for r in top_res.all()
        ]

        # Alerta de stock
        alert_prods = await get_low_stock_products(session, store.id)
        out_cnt = sum(1 for p in alert_prods if p.current_stock == 0)
        low_cnt = sum(1 for p in alert_prods if 0 < p.current_stock <= p.min_stock)

        return {
            "period": "hoy",
            "period_label": f"Hoy · {get_spanish_long_date(now_bogota)}",
            "cards": {
                "ventas_del_dia": fin["ventas_totales"],
                "dinero_recibido": fin["total_ingresos_reales"],
                "gastos_pagados": fin["total_gastos"],
                "fiados_pendientes": saldo_fiados_actual,
            },
            "top_products": top_products,
            "stock_alert": {
                "has_alert": len(alert_prods) > 0,
                "low_count": low_cnt,
                "out_count": out_cnt,
                "message": f"Stock: {low_cnt} bajos y {out_cnt} agotados. Ver inventario ->",
            },
        }


# =====================================================================
# 5. Pantalla FIADOS (Mockup 05)
# =====================================================================

@miniapp_router.get("/fiados")
async def get_fiados(
    search: str | None = Query(None),
    auth_data: tuple[Store, User, dict] = Depends(get_current_tma_store_and_user),
    session: AsyncSession = Depends(get_db),
):
    """Lista de clientes con saldo pendiente y total por cobrar."""
    store, _, _ = auth_data

    debt_summary = await get_store_debt_summary(session, store.id)
    customers = await search_customers(session, store.id, query_text=search, active_only=True, limit=100)

    # Filtrar solo clientes con saldo pendiente > 0
    customers_with_debt = []
    for c in customers:
        # Calcular saldo pendiente desde receivables o resumen financiero
        debts = await get_customer_debts(session, store.id, c.id)
        cust_balance = sum(d.pending_balance for d in debts)
        if cust_balance > 0:
            customers_with_debt.append({
                "id": c.id,
                "name": c.name,
                "document_id": c.document_id,
                "phone": c.phone,
                "pending_balance": cust_balance,
                "formatted_pending_balance": format_cop(cust_balance),
                "last_movement_text": "Pendiente por cobrar",
            })

    return {
        "total_pendiente": debt_summary["saldo_total_pendiente"],
        "formatted_total_pendiente": format_cop(debt_summary["saldo_total_pendiente"]),
        "customers_count": len(customers_with_debt),
        "customers": customers_with_debt,
    }


@miniapp_router.get("/fiados/{customer_id}")
async def get_fiado_customer_detail(
    customer_id: int,
    auth_data: tuple[Store, User, dict] = Depends(get_current_tma_store_and_user),
    session: AsyncSession = Depends(get_db),
):
    """Detalle del cliente, saldo pendiente e historial de movimientos."""
    store, _, _ = auth_data
    customer = await get_customer_by_id(session, store.id, customer_id)
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cliente no encontrado.")

    debts = await get_customer_debts(session, store.id, customer_id)

    # Movimientos ordenados cronológicamente
    movements = []
    for d in debts:
        # Registro de la venta fiada
        sale_code = d.sale.invoice_code if d.sale else f"#{d.id}"
        movements.append({
            "date": d.created_at,
            "formatted_date": d.formatted_datetime,
            "type": "fiado",
            "title": f"Venta fiada {sale_code}",
            "amount": d.amount,
            "formatted_amount": f"+ {format_cop(d.amount)}",
            "is_addition": True,
            "subtext": "Aumenta la deuda · no entra dinero",
        })
        # Pagos o abonos realizados
        for p in d.payments:
            pm_txt = "efectivo" if p.payment_method == "efectivo" else "transferencia"
            movements.append({
                "date": p.created_at,
                "formatted_date": p.formatted_datetime,
                "type": "abono",
                "title": f"Abono en {pm_txt}",
                "amount": p.amount,
                "formatted_amount": f"- {format_cop(p.amount)}",
                "is_addition": False,
                "subtext": f"Entraron {format_cop(p.amount)} · disminuye la deuda",
            })

    movements.sort(key=lambda m: m["date"], reverse=True)
    cust_balance = sum(d.pending_balance for d in debts)

    return {
        "customer": {
            "id": customer.id,
            "name": customer.name,
            "document_id": customer.document_id,
            "phone": customer.phone,
            "pending_balance": cust_balance,
            "formatted_pending_balance": format_cop(cust_balance),
        },
        "movements": movements,
    }


# =====================================================================
# 6. Pantalla GASTOS Y CAJA (Mockup 06)
# =====================================================================

@miniapp_router.get("/gastos-caja")
async def get_gastos_caja(
    auth_data: tuple[Store, User, dict] = Depends(get_current_tma_store_and_user),
    session: AsyncSession = Depends(get_db),
):
    """Dinero recibido hoy (desglosado) y lista de gastos pagados hoy."""
    store, _, _ = auth_data
    start_utc, end_utc, _ = get_period_bounds("hoy")

    fin = await get_financial_summary(session, store.id, start_utc, end_utc)
    expenses = await get_store_expenses(session, store.id, start_date=start_utc, end_date=end_utc, limit=50)

    exp_items = []
    for e in expenses:
        exp_items.append({
            "id": e.id,
            "concept": e.concept,
            "category": e.category,
            "amount": e.amount,
            "formatted_amount": format_cop(e.amount),
            "payment_method": e.payment_method,
            "formatted_time": e.formatted_time,
            "formatted_date": e.formatted_date,
            "description": e.description,
        })

    now_bogota = datetime.now(BOGOTA_TZ)

    return {
        "date_formatted": get_spanish_long_date(now_bogota),
        "dinero_recibido": {
            "total_recibido": fin["total_ingresos_reales"],
            "formatted_total_recibido": format_cop(fin["total_ingresos_reales"]),
            "entradas_ventas": fin["ventas_contado_efectivo"] + fin["ventas_contado_transferencia"],
            "formatted_entradas_ventas": format_cop(fin["ventas_contado_efectivo"] + fin["ventas_contado_transferencia"]),
            "entradas_abonos": fin["total_abonos"],
            "formatted_entradas_abonos": format_cop(fin["total_abonos"]),
            "ventas_efectivo": fin["ventas_contado_efectivo"],
            "ventas_transferencia": fin["ventas_contado_transferencia"],
        },
        "gastos_pagados": {
            "total_gastos": fin["total_gastos"],
            "formatted_total_gastos": format_cop(fin["total_gastos"]),
            "gastos_efectivo": fin["gastos_efectivo"],
            "gastos_transferencia": fin["gastos_transferencia"],
            "items": exp_items,
        },
    }


@miniapp_router.get("/entradas-caja")
async def get_entradas_caja(
    auth_data: tuple[Store, User, dict] = Depends(get_current_tma_store_and_user),
    session: AsyncSession = Depends(get_db),
):
    """Lista detallada de entradas reales de dinero a caja del día de hoy."""
    store, _, _ = auth_data
    start_utc, end_utc, _ = get_period_bounds("hoy")

    fin = await get_financial_summary(session, store.id, start_utc, end_utc)

    stmt = (
        select(CashMovement)
        .where(
            CashMovement.store_id == store.id,
            CashMovement.created_at >= start_utc,
            CashMovement.created_at <= end_utc,
            CashMovement.movement_type == "entrada",
        )
        .order_by(CashMovement.created_at.desc())
    )
    movs = list((await session.execute(stmt)).scalars().all())

    items = []
    for m in movs:
        is_abono = "abono" in m.concept.lower()
        tag = "Entrada por abono" if is_abono else "Entrada por venta"
        items.append({
            "id": m.id,
            "concept": m.concept,
            "amount": m.amount,
            "formatted_amount": format_cop(m.amount),
            "payment_method": m.payment_method,
            "formatted_time": m.created_at_bogota.strftime("%I:%M %p"),
            "tag": tag,
        })

    now_bogota = datetime.now(BOGOTA_TZ)

    return {
        "date_formatted": get_spanish_long_date(now_bogota),
        "total_recibido": fin["total_ingresos_reales"],
        "formatted_total_recibido": format_cop(fin["total_ingresos_reales"]),
        "por_ventas": fin["ventas_contado_efectivo"] + fin["ventas_contado_transferencia"],
        "formatted_por_ventas": format_cop(fin["ventas_contado_efectivo"] + fin["ventas_contado_transferencia"]),
        "por_abonos": fin["total_abonos"],
        "formatted_por_abonos": format_cop(fin["total_abonos"]),
        "items": items,
    }
