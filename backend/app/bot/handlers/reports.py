"""Manejadores conversacionales para la generación y consulta de informes de la tienda."""

import logging
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.reports import (
    get_report_period_keyboard,
    get_report_result_keyboard,
    get_reports_main_menu_keyboard,
)
from app.models.store import Store
from app.services.report_service import (
    get_expenses_report,
    get_financial_summary,
    get_period_bounds,
    get_sales_report,
)
from app.utils.currency import format_cop

logger = logging.getLogger(__name__)

reports_router = Router(name="reports")


# =====================================================================
# 1. Menú Principal de Informes
# =====================================================================

@reports_router.callback_query(F.data == "rep:menu")
@reports_router.callback_query(F.data == "menu:report")
@reports_router.message(Command("informes"))
@reports_router.message(Command("reportes"))
async def handle_reports_main_menu(
    event: Message | CallbackQuery,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Muestra el panel de selección de informes del negocio."""
    if isinstance(event, CallbackQuery):
        await event.answer()
        message = event.message
    else:
        message = event

    if not current_store or not message:
        return

    await state.clear()

    text = (
        f"📊 **Informes y Reportes - {current_store.name}**\n\n"
        "Seleccione el tipo de informe que desea consultar:"
    )

    await message.answer(
        text,
        reply_markup=get_reports_main_menu_keyboard(),
        parse_mode="Markdown",
    )


# =====================================================================
# 2. Selección de Periodo
# =====================================================================

@reports_router.callback_query(F.data.startswith("rep:type:"))
async def handle_select_report_period(callback: CallbackQuery) -> None:
    """Pide al tendero seleccionar el periodo temporal para el informe."""
    await callback.answer()
    if not callback.message:
        return

    report_type = callback.data.split(":")[2]

    type_titles = {
        "financial": "📊 Resumen Financiero y Caja",
        "sales": "🛒 Informe de Ventas",
        "expenses": "💸 Informe de Gastos",
    }
    title = type_titles.get(report_type, "Informe")

    text = (
        f"**{title}**\n\n"
        "Seleccione el periodo que desea analizar:"
    )

    await callback.message.answer(
        text,
        reply_markup=get_report_period_keyboard(report_type),
        parse_mode="Markdown",
    )


# =====================================================================
# 3. Generación y Despliegue de Informes
# =====================================================================

@reports_router.callback_query(F.data.startswith("rep:run:"))
async def handle_run_report(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Calcula y despliega el informe según el tipo y periodo solicitados."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    parts = callback.data.split(":")
    report_type = parts[2]
    period_code = parts[3]

    start_utc, end_utc, label = get_period_bounds(period_code)

    if report_type == "financial":
        data = await get_financial_summary(session, current_store.id, start_utc, end_utc)
        text = _format_financial_summary_text(current_store.name, label, data)

    elif report_type == "sales":
        data = await get_sales_report(session, current_store.id, start_utc, end_utc)
        text = _format_sales_report_text(current_store.name, label, data)

    elif report_type == "expenses":
        data = await get_expenses_report(session, current_store.id, start_utc, end_utc)
        text = _format_expenses_report_text(current_store.name, label, data)

    else:
        await callback.message.answer("Tipo de informe no válido.")
        return

    await callback.message.answer(
        text,
        reply_markup=get_report_result_keyboard(report_type),
        parse_mode="Markdown",
    )


def _format_financial_summary_text(store_name: str, label: str, data: dict) -> str:
    """Construye el texto del balance financiero y arqueo de caja."""
    balance_icon = "🟢" if data["balance_neto"] >= 0 else "🔴"

    lines = [
        f"📊 **Resumen Financiero y Caja**",
        f"📅 Periodo: **{label}**",
        f"🏪 Tienda: **{store_name}**",
        "━━━━━━━━━━━━━━━━━━━━",
        "🛒 **VENTAS TOTALES DEL PERIODO**",
        f"• Total facturado: `{format_cop(data['ventas_totales'])}` ({data['cantidad_ventas']} ventas)",
        f"  - Contado efectivo: `{format_cop(data['ventas_contado_efectivo'])}`",
        f"  - Contado transferencia: `{format_cop(data['ventas_contado_transferencia'])}`",
        f"  - A crédito (Fiados): `{format_cop(data['ventas_fiadas'])}`",
        "",
        "💵 **DINERO REAL INGRESADO A CAJA**",
        f"• Ventas de contado: `{format_cop(data['ventas_contado_efectivo'] + data['ventas_contado_transferencia'])}`",
        f"• Abonos de fiados recibidos: `{format_cop(data['total_abonos'])}` ({data['cantidad_abonos']} abonos)",
        f"  - En efectivo: `{format_cop(data['abonos_efectivo'])}`",
        f"  - Por transferencia: `{format_cop(data['abonos_transferencia'])}`",
        f"👉 **Total ingresos reales:** `{format_cop(data['total_ingresos_reales'])}`",
        "",
        "💸 **GASTOS PAGADOS**",
        f"• En efectivo: `{format_cop(data['gastos_efectivo'])}`",
        f"• Por transferencia: `{format_cop(data['gastos_transferencia'])}`",
        f"👉 **Total gastos:** `{format_cop(data['total_gastos'])}` ({data['cantidad_gastos']} gastos)",
        "━━━━━━━━━━━━━━━━━━━━",
        f"{balance_icon} **FLUJO DE CAJA NETO:** `{format_cop(data['balance_neto'])}`",
        "━━━━━━━━━━━━━━━━━━━━",
        "🏦 **ARQUEO POR MEDIO DE PAGO**",
        f"• 💵 **Caja en efectivo:** `{format_cop(data['caja_efectivo_neta'])}`",
        f"• 📱 **Bancos / Transferencia:** `{format_cop(data['bancos_transferencia_neta'])}`",
    ]
    return "\n".join(lines)


def _format_sales_report_text(store_name: str, label: str, data: dict) -> str:
    """Construye el texto del informe de ventas."""
    lines = [
        f"🛒 **Informe de Ventas**",
        f"📅 Periodo: **{label}**",
        f"🏪 Tienda: **{store_name}**",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• **Total vendido:** `{format_cop(data['total_sales'])}`",
        f"• **Cantidad de ventas:** {data['sales_count']}",
        "━━━━━━━━━━━━━━━━━━━━",
        "💳 **Desglose por medio de pago:**",
        f"• 💵 Efectivo: `{format_cop(data['by_payment_method']['efectivo'])}` ({data['by_payment_method_count']['efectivo']} ventas)",
        f"• 📱 Transferencia: `{format_cop(data['by_payment_method']['transferencia'])}` ({data['by_payment_method_count']['transferencia']} ventas)",
        f"• 📒 Fiado (a crédito): `{format_cop(data['by_payment_method']['fiado'])}` ({data['by_payment_method_count']['fiado']} ventas)",
    ]

    if data["cancelled_count"] > 0:
        lines.append("━━━━━━━━━━━━━━━━━━━━")
        lines.append(
            f"🚫 **Ventas anuladas (excluidas):** {data['cancelled_count']} "
            f"(`{format_cop(data['cancelled_total'])}`)"
        )

    return "\n".join(lines)


def _format_expenses_report_text(store_name: str, label: str, data: dict) -> str:
    """Construye el texto del informe de gastos."""
    lines = [
        f"💸 **Informe de Gastos**",
        f"📅 Periodo: **{label}**",
        f"🏪 Tienda: **{store_name}**",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• **Total gastos pagados:** `{format_cop(data['total_expenses'])}`",
        f"• **Cantidad de registros:** {data['expenses_count']}",
        "━━━━━━━━━━━━━━━━━━━━",
    ]

    if data["categories_breakdown"]:
        lines.append("📂 **Desglose por categoría:**")
        for cat in data["categories_breakdown"]:
            lines.append(
                f"• {cat['category']}: `{format_cop(cat['total'])}` "
                f"({cat['percentage']}%, {cat['count']} reg.)"
            )
        lines.append("━━━━━━━━━━━━━━━━━━━━")
    else:
        lines.append("No se registraron gastos en este periodo.\n━━━━━━━━━━━━━━━━━━━━")

    lines.append("💳 **Desglose por medio de pago:**")
    lines.append(f"• 💵 Efectivo: `{format_cop(data['by_payment_method']['efectivo'])}`")
    lines.append(f"• 📱 Transferencia: `{format_cop(data['by_payment_method']['transferencia'])}`")

    return "\n".join(lines)
