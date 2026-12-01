"""Servicio de interpretación de fotos de libretas y registros de ventas mediante Visión Multimodal.

Utiliza el modelo multimodal de Groq (Qwen 3.8-27b Vision) para analizar fotografías
de libretas o notas de ventas de tenderos, transcribiendo los renglones manuscritos
y estructurándolos en objetos listos para confirmar y registrar en BarrioMarket.
"""

import base64
import json
import logging
import re
from typing import Any, Dict, List

from app.utils.nlp_parser import _get_groq_client

logger = logging.getLogger(__name__)

VISION_MODEL = "qwen/qwen3.8-27b"

_VISION_PROMPT = """
Eres un asistente experto para tiendas de barrio en Colombia especializado en transcribir e interpretar libretas de ventas manuscritas.
Tu objetivo es analizar la imagen de la libreta, cuaderno o recibo enviado por el tendero y extraer TODAS las ventas anotadas.

REGLAS CRÍTICAS DE EXTRACCIÓN:
1. DISTINCIÓN ESTRICTA ENTRE MARCA Y CLIENTE:
   - "Diana", "Roa", "Florhuila", "Castellano", "Alpina", "Colanta", "Alquería", "San Jorge", "Doria", "Bary", "Zenú", "Ranchera", etc., son MARCAS comerciales colombianas muy comunes y forman parte integral del NOMBRE DEL PRODUCTO (ej. "Arroz Diana", "Arroz Roa", "Leche Alpina", "Aceite Premier", "Gaseosa Postobón").
   - NUNCA clasifiques una marca como nombre de un cliente ni como motivo para marcar una venta como fiado.
   - Solo clasifica una venta como "fiado" si explícitamente dice palabras como "fiado a", "fió a", "le fié a", "debe", "a crédito", o si se indica explícitamente una persona deudora (ej. "julian", "don jairo", "doña maría", "pedro").
   - En una venta al contado común (ej. "arroz diana - 2", "leche - 1"), el "payment_method" es "efectivo" y "customer_name" es null.
   - Es posible que el usuario envíe el texto con el producto en la presentación que está envasado, por ejemplo, bolsa de leche o paquete de arroz. En ese caso
   lo que debes hacer es interpretarlo correctamente y comparar con el inventario. En caso de que encuentres solo un tipo de ese producto, por ejemplo, solo haya
   un producto con leche en el nombre, entonces lo asignarás automáticamente. En caso de que haya varios productos con ese nombre, pregúntale al usuario a cuál se refiere.

2. CANTIDAD:
   - Si un renglón tiene la cantidad indicada explícitamente con número (ej. "- 2", "x 2", "2 unid", "2"), pon ese número entero en "quantity".
   - Si un renglón NO tiene la cantidad anotada (ejemplo: "leche fiado a don jairo.", "arroz diana fiado a pedro"), asigna "quantity": null. NUNCA asumas 1 automáticamente si el usuario o la nota no escribieron el número.

3. PRECIO:
   - Si en lugar de la cantidad el renglón tiene un precio con signo monetario (ej. "$8.000", "$ 8000", "€10.000", "$45.000"), NO lo pongas en "quantity".
   - Extrae ese valor numérico entero (sin puntos, comas ni signos) en el campo "total" (ej. 8000) y deja "quantity": null para que el sistema calcule la cantidad dividiendo por el precio unitario del inventario.

3. ESTRUCTURA DE VENTAS FIADAS:
   - En expresiones como "arroz roa fiado a julian - 1":
     - "product_name": "Arroz Roa"
     - "quantity": 1
     - "payment_method": "fiado"
     - "customer_name": "Julian"
   - En expresiones como "leche fiado a don jairo":
     - "product_name": "Leche"
     - "quantity": null
     - "payment_method": "fiado"
     - "customer_name": "Don Jairo"

Responde ÚNICAMENTE con un JSON con este formato exacto:
{
  "sales": [
    {
      "product_name": "Arroz Diana",
      "quantity": 2,
      "unit_price": null,
      "total": null,
      "payment_method": "efectivo",
      "customer_name": null
    },
    {
      "product_name": "Arroz Roa",
      "quantity": 1,
      "unit_price": null,
      "total": null,
      "payment_method": "fiado",
      "customer_name": "Julian"
    },
    {
      "product_name": "Leche",
      "quantity": null,
      "unit_price": null,
      "total": null,
      "payment_method": "fiado",
      "customer_name": "Don Jairo"
    }
  ],
  "notes": "Breve nota si hubo renglones tachados o ilegibles"
}

Si la imagen no contiene ningún registro de venta o está completamente en blanco/ilegible, responde:
{"sales": [], "notes": "No se encontraron registros de ventas en la imagen."}
"""


def extract_sales_from_image(image_bytes: bytes, mime_type: str = "image/jpeg") -> Dict[str, Any]:
    """Envía la imagen a Groq Vision y extrae la lista de ventas estructuradas."""
    client = _get_groq_client()
    if not client:
        return {"sales": [], "error": "GROQ_API_KEY no configurada"}

    b64_image = base64.b64encode(image_bytes).decode("utf-8")

    try:
        response = client.chat.completions.create(
            model=VISION_MODEL,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": _VISION_PROMPT},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{mime_type};base64,{b64_image}"
                            },
                        },
                    ],
                }
            ],
            temperature=0.1,
            max_completion_tokens=1500,
        )

        content = (response.choices[0].message.content or "").strip()

        # Limpiar bloques markdown si el modelo los incluye
        if content.startswith("```"):
            content = re.sub(r"^```[a-zA-Z]*\n?", "", content)
            content = re.sub(r"\n?```$", "", content).strip()

        match = re.search(r"\{.*\}", content, re.DOTALL)
        if match:
            content = match.group(0)

        data = json.loads(content)
        if isinstance(data, dict) and "sales" in data:
            return data

        return {"sales": [], "notes": "Formato de respuesta no reconocido"}

    except Exception as exc:
        logger.error("Error al procesar visión en Groq: %s", exc, exc_info=True)
        return {"sales": [], "error": str(exc)}
