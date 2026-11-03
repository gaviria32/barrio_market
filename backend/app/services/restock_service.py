"""Servicio en memoria para la configuración de umbral de stock y pedidos de reabastecimiento."""

from typing import Dict, List, Optional
from pydantic import BaseModel

# Umbral por defecto: menos de 10 unidades
DEFAULT_LOW_STOCK_THRESHOLD = 10

# Almacenamiento en memoria por tienda (store_id -> int)
_store_thresholds: Dict[int, int] = {}

# Registro de última fecha de saludo matutino (store_id -> str YYYY-MM-DD)
_morning_greeting_sent: Dict[int, str] = {}


class RestockItem(BaseModel):
    product_id: int
    name: str
    presentation: str
    current_stock: int
    order_quantity: int
    unit_cost: int


class RestockOrder(BaseModel):
    store_id: int
    items: List[RestockItem]
    status: str = "borrador"  # borrador, confirmada, cancelada


# Pedido activo de reabastecimiento en edición por tienda
_active_orders: Dict[int, RestockOrder] = {}


def get_low_stock_threshold(store_id: int) -> int:
    """Obtiene el umbral configurado para la tienda, o 10 por defecto."""
    return _store_thresholds.get(store_id, DEFAULT_LOW_STOCK_THRESHOLD)


def set_low_stock_threshold(store_id: int, threshold: int) -> int:
    """Configura el nuevo umbral para la tienda."""
    _store_thresholds[store_id] = max(1, threshold)
    return _store_thresholds[store_id]


def should_send_morning_greeting(store_id: int, today_str: str) -> bool:
    """Verifica si en el día de hoy ya se envió el saludo matutino/primer mensaje."""
    if _morning_greeting_sent.get(store_id) != today_str:
        return True
    return False


def mark_morning_greeting_sent(store_id: int, today_str: str) -> None:
    """Marca como enviado el saludo matutino para hoy."""
    _morning_greeting_sent[store_id] = today_str


def create_or_update_restock_order(store_id: int, items: List[RestockItem]) -> RestockOrder:
    order = RestockOrder(store_id=store_id, items=items, status="borrador")
    _active_orders[store_id] = order
    return order


def get_active_restock_order(store_id: int) -> Optional[RestockOrder]:
    return _active_orders.get(store_id)


def update_restock_item_qty(store_id: int, product_id: int, new_qty: int) -> Optional[RestockOrder]:
    order = _active_orders.get(store_id)
    if not order:
        return None
    if new_qty <= 0:
        order.items = [it for it in order.items if it.product_id != product_id]
    else:
        for it in order.items:
            if it.product_id == product_id:
                it.order_quantity = new_qty
                break
    return order


def clear_restock_order(store_id: int) -> None:
    _active_orders.pop(store_id, None)

