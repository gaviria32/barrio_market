"""Utilidades para invocar Groq LLM y clasificar la intención en lenguaje natural.

Compara el texto ingresado por el usuario con el catálogo completo de funcionalidades
implementadas en el bot de BarrioMarket y extrae los parámetros correspondientes.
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
Eres el clasificador de intenciones del asistente de la tienda "BarrioMarket" (Colombia).
Tu tarea es analizar el mensaje del usuario en lenguaje natural, compararlo con las funcionalidades
implementadas en el sistema y elegir la acción que MÁS se parezca a lo que el usuario desea hacer.

=== CATÁLOGO DE ACCIONES IMPLEMENTADAS ===

1. "show_menu":
   - Propósito: Mostrar el menú principal de la tienda (equivalente a /menu, "ver menú", "menú principal", "opciones", "volver al inicio", "panel", "pantalla de inicio").
   - Params: {}

2. "start_sale_flow":
   - Propósito: El usuario quiere registrar, hacer o iniciar una venta, o vender fiado pero NO especificó aún los productos, o simplemente dice "registrar venta", "vender", "hacer una venta", "nueva venta", "anotar venta", "registrar venta fiada", "vender fiado".
   - Params: {
       "payment_method": "fiado" | "efectivo" | "transferencia" | null
     }

3. "register_sale":
   - Propósito: Registrar o iniciar una venta donde SÍ se menciona al menos un producto (ej. "vender arroz", "vender 2 arroces", "vender 3 leches en efectivo", "fiar gaseosa a Pedro").
   - NOTA SOBRE CANTIDAD: Si el usuario NO menciona explícitamente cuántas unidades desea vender (por ejemplo dice "vender arroz" o "fiar leche"), asigna "quantity": null. NUNCA asumas 1 automáticamente si el usuario no especificó el número. Solo asigna un entero si el usuario dijo explícitamente el número (ej. "vender 2 arroces" -> quantity: 2).
   - Params: {
       "product_name": str,
       "quantity": int | null,
       "payment_method": "efectivo" | "transferencia" | "fiado" (default "efectivo", si dice "fiar" o "fiada" es "fiado"),
       "customer_name": str | null
     }

4. "add_stock":
   - Propósito: Aumentar o ingresar stock de un producto que ya llegó o se compró (reabastecimiento físico / entrada de mercancía).
     Ejemplos: "me llegaron 10 unidades de leche marca alpina, agregarlos al inventario", "agregar 10 unidades de arroz al inventario", "llegaron 20 bolsas de leche", "ingresar 15 unidades de aceite al stock", "sumar 10 unidades de pan al inventario", "entran 5 gaseosas".
   - Params: {
       "product_name": str,                      # Nombre o descripción del producto que llegó
       "quantity": int,                          # Cantidad de unidades que llegaron (entero > 0)
       "reason": str (default "Compra de mercancía / Reabastecimiento")
     }

5. "list_products":
   - Propósito: Consultar existencias, ver inventario, listar productos o buscar si hay un producto (ej. "¿qué productos tengo?", "ver inventario", "consultar inventario", "buscar arroz", "hay leche?").
   - NOTA: Si el usuario dice "ver menú" o "menú", NO es list_products; eso es "show_menu".
   - Params: {
       "search": str | null
     }

6. "add_product":
   - Propósito: Crear, agregar, registrar o ingresar un nuevo producto nuevo al catálogo (ej. "crear producto", "agregar producto leche", "añadir arroz a 2500 con 20 unidades", "nuevo producto").
     NOTA: Si el mensaje indica que llegaron unidades de un producto para sumar al inventario (ej. "me llegaron 10 unidades de leche, agregarlos al inventario"), eso es "add_stock", NO "add_product".
   - Params: {
       "name": str | null,
       "price": int | null,
       "cost": int | null,
       "stock": int | null,
       "presentation": str | null,
       "category": str | null
     }

7. "configure_low_stock_threshold":
   - Propósito: Configurar o cambiar el límite o umbral de unidades para considerar un producto bajo en stock (ej. "bajo en stock es cuando hay menos de 8 unidades", "poner umbral de stock en 5", "cambiar stock bajo a 15 unidades", "definir bajo stock en 12").
   - Params: {
       "threshold": int (el número de unidades límite)
     }

8. "request_restock_order":
   - Propósito: Solicitar, generar o ver la orden de reabastecimiento o compra a proveedores, ya sea general o especificando uno o varios productos (ej. "generar orden de reabastecimiento", "reabastecer arroz roa, leche colanta", "pedir 10 unidades de leche colanta y 5 de arroz").
   - Params: {
       "products": [
         {
           "product_name": str,
           "quantity": int | null
         }
       ]
     }
     (Si el usuario no especificó ningún producto, devuelve "products": [])

9. "create_customer":
   - Propósito: Crear, registrar, añadir o agregar un nuevo cliente a la tienda (ej. "crear cliente", "nuevo cliente", "registrar cliente Don Jaime", "añadir cliente Pedro Pérez").
   - Params: {
       "name": str | null,
       "document_id": str | null,
       "phone": str | null
     }

10. "list_customers":
    - Propósito: Ver o buscar clientes registrados (ej. "ver clientes", "mis clientes", "lista de clientes", "buscar cliente Maria").
    - Params: {
        "search": str | null
      }

11. "get_debts":
    - Propósito: Consultar fiados, deudas pendientes o cartera (ej. "¿quién me debe?", "ver fiados", "deudas pendientes", "cuánto me debe Don Pedro").
    - Params: {
        "customer_name": str | null
      }

12. "register_payment":
    - Propósito: Registrar un abono o pago a una deuda o fiado (ej. "registrar abono", "Don Pedro abona 20000", "pagar fiado 15000 de Doña Maria").
    - Params: {
        "customer_name": str | null,
        "amount": int | null,
        "payment_method": "efectivo" | "transferencia" (default "efectivo")
      }

13. "register_expense":
    - Propósito: Registrar o anotar un gasto operativo del negocio (ej. "registrar gasto", "anotar gasto de 15000 en transporte", "gasto recibo de luz 40000").
    - Params: {
        "concept": str | null,
        "amount": int | null,
        "category": str | null,
        "payment_method": "efectivo" | "transferencia"
      }

14. "get_balance":
    - Propósito: Consultar el dinero en caja, ingresos, balance financiero o ventas totales (ej. "¿cuánto dinero hay en caja hoy?", "balance", "cuánto he vendido hoy", "reporte de ventas").
    - Params: {
        "period": "hoy" | "ayer" | "esta_semana" | "este_mes" (default "hoy")
      }

15. "help":
    - Propósito: El usuario pide ayuda, instrucciones o qué puede hacer el bot (ej. "ayuda", "qué puedes hacer", "comandos").
    - Params: {}

16. "greet":
    - Propósito: Solo saludos de cortesía (ej. "hola", "buenos días", "buenas tardes").
    - Params: {}

17. "unknown":
    - Propósito: Mensajes que no tienen ninguna relación con la tienda o gestiones de BarrioMarket (ej. chistes, preguntas de cultura general, etc.).
    - Params: {
        "message": str
      }

REGLAS DE DECISIÓN:
- Compara siempre con la intención más cercana según el catálogo anterior.
- Si el usuario dice "me llegaron X unidades de...", "llegaron X unidades de...", "agregar X unidades de Y al inventario", la acción es "add_stock".
- Responde ÚNICAMENTE con un JSON válido con la estructura: {"action": "<nombre>", "params": { ... }}. Sin texto extra ni markdown.
"""


def _get_groq_client() -> Groq | None:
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
    """Clasifica el texto comparándolo con las funcionalidades del sistema."""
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

        if content.startswith("```"):
            content = re.sub(r"^```[a-zA-Z]*\n?", "", content)
            content = re.sub(r"\n?```$", "", content).strip()

        match = re.search(r"\{.*\}", content, re.DOTALL)
        if match:
            content = match.group(0)

        data = json.loads(content)
        if isinstance(data, dict) and "action" in data:
            return data

        return {"action": "unknown", "params": {}}

    except Exception as exc:
        logger.warning("Fallo al clasificar intención con Groq: %s", exc)
        return {"action": "unknown", "params": {"error": str(exc)}}
