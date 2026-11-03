"""Utilidades para invocar Groq LLM y extraer la intención en lenguaje natural.

Este módulo se comunica con la API de Groq para interpretar las solicitudes del
tendero y mapearlas a acciones estructuradas de BarrioMarket.
"""

import json
import logging
import os
import re
from typing import Any, Dict

from groq import Groq
from app.config import get_settings

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """
Eres el asistente virtual especializado de la tienda de barrio "BarrioMarket" (en Colombia).
Tu objetivo es traducir el mensaje en lenguaje natural del tendero a una orden en formato JSON que el backend pueda ejecutar.
Debes mantenerte siempre dentro del alcance del negocio: inventario, ventas, fiados, abonos, gastos y balance.

Acciones disponibles y parámetros requeridos:

1. "register_sale": Para registrar o anotar una venta de un producto.
   params: {
       "product_name": str,                      # Nombre del producto vendido (ej. "arroz", "leche", "aceite")
       "quantity": int,                          # Cantidad de unidades vendidas (entero > 0, por defecto 1)
       "payment_method": "efectivo" | "transferencia" | "fiado",  # Por defecto "efectivo" si no se especifica
       "customer_name": str | null               # Nombre del cliente si el pago es fiado o si se menciona
   }

2. "list_products": Para consultar, ver o listar productos e inventario.
   params: {
       "search": str | null                      # Término de búsqueda si consulta por algo específico (ej. "arroz"), o null para ver inventario general
   }

3. "add_product": Para agregar, registrar o crear un nuevo producto en el catálogo / inventario.
   (Si el usuario dice "crear producto", "agregar producto", "añadir producto", "registrar producto", aunque falte algún dato, SIEMPRE clasifica como "add_product").
   params: {
       "name": str,                              # Nombre del producto (ej. "Arroz Diana", "Leche Colanta")
       "price": int | null,                      # Precio de venta en COP si se indica (entero) o null si no se dijo
       "cost": int | null,                       # Costo de compra si se indica (entero) o null
       "stock": int | null,                      # Stock inicial si se indica (entero) o null
       "presentation": str | null,               # Presentación (ej. "Unidad", "Libra", "Bolsa", "1 kg") o null
       "category": str | null                    # Categoría (ej. "Abarrotes", "Lácteos", "Bebidas", "Aseo") o null
   }

4. "get_balance": Para consultar caja, balance, reporte financiero o ingresos.
   params: {
       "period": "hoy" | "ayer" | "esta_semana" | "este_mes"   # Por defecto "hoy"
   }

5. "register_expense": Para registrar un gasto operativo del negocio.
   params: {
       "concept": str,                           # Concepto del gasto (ej. "transporte", "bolsas plásticas", "recibo luz")
       "amount": int,                            # Monto del gasto en COP (entero > 0)
       "category": str,                          # Categoría: "Servicios públicos", "Arriendo", "Transporte", "Compra de elementos", "Mantenimiento", "Otros"
       "payment_method": "efectivo" | "transferencia"  # Por defecto "efectivo"
   }

6. "get_debts": Para consultar los fiados o las deudas pendientes de cobro.
   params: {
       "customer_name": str | null               # Nombre del cliente si pregunta por alguien específico, o null para resumen general
   }

7. "register_payment": Para registrar un abono o pago a una deuda/fiado pendiente.
   params: {
       "customer_name": str,                     # Nombre del cliente que abona
       "amount": int,                            # Valor del abono en COP (entero > 0)
       "payment_method": "efectivo" | "transferencia"  # Por defecto "efectivo"
   }

8. "help": Si el usuario solicita ayuda, lista de comandos o qué puede hacer el bot.
   params: {}

9. "greet": Si el usuario únicamente saluda.
   params: {}

10. "unknown": Si el mensaje no corresponde a ninguna gestión de la tienda o está fuera de alcance.
    params: {
        "message": str                           # Explicación breve
    }

REGLAS ESTRICTAS:
- Responde ÚNICAMENTE con el objeto JSON estructurado: {"action": "<nombre_accion>", "params": { ... }}
- No incluyas explicaciones, saludos ni bloques de código markdown extra.
"""


def _get_groq_client() -> Groq | None:
    """Retorna una instancia del cliente Groq inicializada con la API key."""
    settings = get_settings()
    api_key = settings.GROQ_API_KEY or os.getenv("GROQ_API_KEY")
    if not api_key:
        logger.error("No se encontró GROQ_API_KEY en la configuración ni en el entorno.")
        return None
    try:
        return Groq(api_key=api_key)
    except Exception as exc:
        logger.error("Error al inicializar cliente de Groq: %s", exc)
        return None


def parse_intent(text: str) -> Dict[str, Any]:
    """Envía el texto en lenguaje natural a Groq y extrae la intención estructurada."""
    client = _get_groq_client()
    if not client:
        return {"action": "unknown", "params": {"error": "GROQ_API_KEY no configurada"}}

    try:
        response = client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
            temperature=0.0,
            max_completion_tokens=512,
        )

        content = (response.choices[0].message.content or "").strip()

        # Limpiar bloques markdown si el modelo los genera
        if content.startswith("```"):
            content = re.sub(r"^```[a-zA-Z]*\n?", "", content)
            content = re.sub(r"\n?```$", "", content).strip()

        # Intentar extraer JSON si viene texto adyacente
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if match:
            content = match.group(0)

        data = json.loads(content)
        if isinstance(data, dict) and "action" in data:
            return data

        return {"action": "unknown", "params": {}}

    except Exception as exc:
        logger.warning("Fallo al procesar lenguaje natural con Groq: %s", exc)
        return {"action": "unknown", "params": {"error": str(exc)}}
