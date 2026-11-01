"""Servicio de generación de informes financieros, de ventas y de gastos para BarrioMarket."""

from datetime import date, datetime, time, timedelta, timezone
import calendar
import pytz
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cash import CashMovement
from app.models.expense import Expense
from app.models.payment import Payment
from app.models.sale import Sale

BOGOTA_TZ = pytz.timezone("America/Bogota")


def get_period_bounds(period_code: str) -> tuple[datetime, datetime, str]:
    """
    Calcula los límites exactos de inicio y fin en UTC para un periodo dado,
    referenciado en la zona horaria de Colombia (America/Bogota).

    Retorna:
        (start_utc, end_utc, etiqueta_periodo)
    """
    now_bogota = datetime.now(BOGOTA_TZ)
    today_bogota = now_bogota.date()

    norm_code = (period_code or "hoy").strip().lower()

    if norm_code == "ayer":
        target_date = today_bogota - timedelta(days=1)
        start_local = BOGOTA_TZ.localize(datetime.combine(target_date, time.min))
        end_local = BOGOTA_TZ.localize(datetime.combine(target_date, time.max))
        label = f"Ayer ({target_date.strftime('%d/%m/%Y')})"

    elif norm_code == "esta_semana":
        # Lunes de la semana actual
        start_date = today_bogota - timedelta(days=today_bogota.weekday())
        # Domingo de la semana actual
        end_date = start_date + timedelta(days=6)
        start_local = BOGOTA_TZ.localize(datetime.combine(start_date, time.min))
        end_local = BOGOTA_TZ.localize(datetime.combine(end_date, time.max))
        label = f"Esta semana ({start_date.strftime('%d/%m')} - {end_date.strftime('%d/%m/%Y')})"

    elif norm_code == "este_mes":
        start_date = today_bogota.replace(day=1)
        _, last_day = calendar.monthrange(today_bogota.year, today_bogota.month)
        end_date = today_bogota.replace(day=last_day)
        start_local = BOGOTA_TZ.localize(datetime.combine(start_date, time.min))
        end_local = BOGOTA_TZ.localize(datetime.combine(end_date, time.max))
        month_names = [
            "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
            "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"
        ]
        label = f"Este mes ({month_names[today_bogota.month]} {today_bogota.year})"

    elif norm_code == "mes_anterior":
        first_current = today_bogota.replace(day=1)
        last_prev = first_current - timedelta(days=1)
        start_date = last_prev.replace(day=1)
        end_date = last_prev
        start_local = BOGOTA_TZ.localize(datetime.combine(start_date, time.min))
        end_local = BOGOTA_TZ.localize(datetime.combine(end_date, time.max))
        month_names = [
            "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
            "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"
        ]
        label = f"Mes anterior ({month_names[start_date.month]} {start_date.year})"

    else:  # "hoy" por defecto
        start_local = BOGOTA_TZ.localize(datetime.combine(today_bogota, time.min))
        end_local = BOGOTA_TZ.localize(datetime.combine(today_bogota, time.max))
        label = f"Hoy ({today_bogota.strftime('%d/%m/%Y')})"

    # Convertir a UTC con zona horaria para coincidir con la base de datos
    start_utc = start_local.astimezone(pytz.utc)
    end_utc = end_local.astimezone(pytz.utc)

    return start_utc, end_utc, label


async def get_sales_report(
    session: AsyncSession,
    store_id: int,
    start_date: datetime,
    end_date: datetime,
) -> dict:
    """
    Genera el informe de ventas para el periodo:
    - Excluye estrictamente las ventas anuladas de los totales.
    - Discrimina ventas por medio de pago: efectivo, transferencia y fiado.
    - Reporta cantidad de ventas activas y cantidad de anulaciones para auditoría.
    """
    stmt = (
        select(Sale)
        .where(
            Sale.store_id == store_id,
            Sale.created_at >= start_date,
            Sale.created_at <= end_date,
        )
        .order_by(Sale.created_at.desc())
    )
    result = await session.execute(stmt)
    all_sales = list(result.scalars().all())

    active_sales = [s for s in all_sales if s.status == "confirmada"]
    cancelled_sales = [s for s in all_sales if s.status == "anulada"]

    total_sales = sum(s.total for s in active_sales)
    sales_count = len(active_sales)

    by_pm: dict[str, int] = {
        "efectivo": sum(s.total for s in active_sales if s.payment_method == "efectivo"),
        "transferencia": sum(s.total for s in active_sales if s.payment_method == "transferencia"),
        "fiado": sum(s.total for s in active_sales if s.payment_method == "fiado"),
    }

    by_pm_count: dict[str, int] = {
        "efectivo": sum(1 for s in active_sales if s.payment_method == "efectivo"),
        "transferencia": sum(1 for s in active_sales if s.payment_method == "transferencia"),
        "fiado": sum(1 for s in active_sales if s.payment_method == "fiado"),
    }

    cancelled_total = sum(s.total for s in cancelled_sales)
    cancelled_count = len(cancelled_sales)

    return {
        "total_sales": total_sales,
        "sales_count": sales_count,
        "by_payment_method": by_pm,
        "by_payment_method_count": by_pm_count,
        "cancelled_count": cancelled_count,
        "cancelled_total": cancelled_total,
        "recent_sales": active_sales[:10],
    }


async def get_expenses_report(
    session: AsyncSession,
    store_id: int,
    start_date: datetime,
    end_date: datetime,
) -> dict:
    """
    Genera el informe de gastos para el periodo:
    - Total de gastos y cantidad de transacciones.
    - Desglose por categoría (valor y porcentaje).
    - Desglose por medio de pago (efectivo vs transferencia).
    - Lista de gastos recientes.
    """
    stmt = (
        select(Expense)
        .where(
            Expense.store_id == store_id,
            Expense.created_at >= start_date,
            Expense.created_at <= end_date,
        )
        .order_by(Expense.created_at.desc())
    )
    result = await session.execute(stmt)
    expenses = list(result.scalars().all())

    total_expenses = sum(e.amount for e in expenses)
    expenses_count = len(expenses)

    by_cat_totals: dict[str, int] = {}
    by_cat_counts: dict[str, int] = {}
    by_pm: dict[str, int] = {"efectivo": 0, "transferencia": 0}

    for e in expenses:
        cat = e.category
        by_cat_totals[cat] = by_cat_totals.get(cat, 0) + e.amount
        by_cat_counts[cat] = by_cat_counts.get(cat, 0) + 1

        pm = e.payment_method.lower()
        by_pm[pm] = by_pm.get(pm, 0) + e.amount

    # Lista estructurada ordenada de mayor a menor valor
    categories_breakdown = []
    for cat, val in sorted(by_cat_totals.items(), key=lambda x: x[1], reverse=True):
        pct = (val / total_expenses * 100) if total_expenses > 0 else 0
        categories_breakdown.append({
            "category": cat,
            "total": val,
            "count": by_cat_counts[cat],
            "percentage": round(pct, 1),
        })

    return {
        "total_expenses": total_expenses,
        "expenses_count": expenses_count,
        "categories_breakdown": categories_breakdown,
        "by_payment_method": by_pm,
        "recent_expenses": expenses[:10],
    }


async def get_financial_summary(
    session: AsyncSession,
    store_id: int,
    start_date: datetime,
    end_date: datetime,
) -> dict:
    """
    Genera el resumen financiero y balance de caja del periodo:
    1. Ventas activas del periodo (contado + fiado).
    2. Ingresos reales de dinero:
       - Ventas contado (efectivo y transferencia).
       - Abonos de deudas recaudados en el periodo (efectivo y transferencia).
    3. Cartera generada: Ventas fiadas en el periodo.
    4. Gastos operativos pagados (efectivo y transferencia).
    5. Balance neto de caja: Ingresos reales - Gastos pagados.
    6. Arqueo separado: Caja en efectivo y Bancos/Transferencias.
    7. Pista de auditoría de movimientos de caja (CashMovements).
    """
    # 1. Ventas del periodo
    stmt_sales = (
        select(Sale)
        .where(
            Sale.store_id == store_id,
            Sale.created_at >= start_date,
            Sale.created_at <= end_date,
        )
    )
    sales = list((await session.execute(stmt_sales)).scalars().all())
    active_sales = [s for s in sales if s.status == "confirmada"]

    ventas_totales = sum(s.total for s in active_sales)
    ventas_contado_efectivo = sum(s.total for s in active_sales if s.payment_method == "efectivo")
    ventas_contado_transferencia = sum(s.total for s in active_sales if s.payment_method == "transferencia")
    ventas_fiadas = sum(s.total for s in active_sales if s.payment_method == "fiado")
    cantidad_ventas = len(active_sales)

    # 2. Abonos recibidos en el periodo
    stmt_payments = (
        select(Payment)
        .where(
            Payment.store_id == store_id,
            Payment.created_at >= start_date,
            Payment.created_at <= end_date,
        )
    )
    payments = list((await session.execute(stmt_payments)).scalars().all())

    abonos_efectivo = sum(p.amount for p in payments if p.payment_method == "efectivo")
    abonos_transferencia = sum(p.amount for p in payments if p.payment_method == "transferencia")
    total_abonos = abonos_efectivo + abonos_transferencia
    cantidad_abonos = len(payments)

    # 3. Total ingresos reales en caja
    ingresos_reales_efectivo = ventas_contado_efectivo + abonos_efectivo
    ingresos_reales_transferencia = ventas_contado_transferencia + abonos_transferencia
    total_ingresos_reales = ingresos_reales_efectivo + ingresos_reales_transferencia

    # 4. Gastos pagados en el periodo
    stmt_expenses = (
        select(Expense)
        .where(
            Expense.store_id == store_id,
            Expense.created_at >= start_date,
            Expense.created_at <= end_date,
        )
    )
    expenses = list((await session.execute(stmt_expenses)).scalars().all())

    gastos_efectivo = sum(e.amount for e in expenses if e.payment_method == "efectivo")
    gastos_transferencia = sum(e.amount for e in expenses if e.payment_method == "transferencia")
    total_gastos = gastos_efectivo + gastos_transferencia
    cantidad_gastos = len(expenses)

    # 5. Balance operativo y arqueo de caja
    balance_neto = total_ingresos_reales - total_gastos
    caja_efectivo_neta = ingresos_reales_efectivo - gastos_efectivo
    bancos_transferencia_neta = ingresos_reales_transferencia - gastos_transferencia

    # 6. Auditoría de movimientos de caja (CashMovements)
    stmt_cash = (
        select(CashMovement)
        .where(
            CashMovement.store_id == store_id,
            CashMovement.created_at >= start_date,
            CashMovement.created_at <= end_date,
        )
    )
    cash_movs = list((await session.execute(stmt_cash)).scalars().all())
    cash_entradas = sum(c.amount for c in cash_movs if c.movement_type == "entrada")
    cash_salidas = sum(c.amount for c in cash_movs if c.movement_type == "salida")

    return {
        "ventas_totales": ventas_totales,
        "cantidad_ventas": cantidad_ventas,
        "ventas_contado_efectivo": ventas_contado_efectivo,
        "ventas_contado_transferencia": ventas_contado_transferencia,
        "ventas_fiadas": ventas_fiadas,
        "abonos_efectivo": abonos_efectivo,
        "abonos_transferencia": abonos_transferencia,
        "total_abonos": total_abonos,
        "cantidad_abonos": cantidad_abonos,
        "total_ingresos_reales": total_ingresos_reales,
        "ingresos_reales_efectivo": ingresos_reales_efectivo,
        "ingresos_reales_transferencia": ingresos_reales_transferencia,
        "gastos_efectivo": gastos_efectivo,
        "gastos_transferencia": gastos_transferencia,
        "total_gastos": total_gastos,
        "cantidad_gastos": cantidad_gastos,
        "balance_neto": balance_neto,
        "caja_efectivo_neta": caja_efectivo_neta,
        "bancos_transferencia_neta": bancos_transferencia_neta,
        "cash_movements_entradas": cash_entradas,
        "cash_movements_salidas": cash_salidas,
    }
