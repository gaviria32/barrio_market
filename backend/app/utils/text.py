import re
import unicodedata


def strip_accents(text: str | None) -> str:
    """Remueve tildes y caracteres diacríticos manteniendo letras base (ej. 'café' -> 'cafe')."""
    if not text:
        return ""
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(c for c in normalized if not unicodedata.combining(c))


def normalize_for_search(text: str | None) -> str:
    """Convierte a minúsculas, remueve tildes y recorta espacios para búsquedas insensibles."""
    if not text:
        return ""
    return strip_accents(text.lower()).strip()


def extract_product_search_term(raw_text: str | None) -> str:
    """
    Limpia frases interrogativas comunes como '¿cuánto arroz me queda?' o 'stock de leche',
    extrayendo el término central de búsqueda ('arroz', 'leche').
    """
    if not raw_text:
        return ""

    text = raw_text.strip()
    # Quitar signos de interrogación iniciales y finales
    text = re.sub(r"^[¿?¡!]+|[¿?¡!]+$", "", text).strip()

    # Patrones comunes de preguntas o comandos en español colombiano
    prefixes_to_strip = [
        r"^cu[aá]nto\s+(?:me\s+queda\s+de\s+|hay\s+de\s+|tengo\s+de\s+|queda\s+de\s+)",
        r"^cu[aá]ntos\s+(?:me\s+quedan\s+de\s+|hay\s+de\s+|tengo\s+de\s+|quedan\s+de\s+)",
        r"^cu[aá]ntas\s+(?:me\s+quedan\s+de\s+|hay\s+de\s+|tengo\s+de\s+|quedan\s+de\s+)",
        r"^cu[aá]nto\s+",
        r"^cu[aá]ntos\s+",
        r"^cu[aá]ntas\s+",
        r"^stock\s+(?:de\s+)?",
        r"^existencias\s+(?:de\s+)?",
        r"^inventario\s+(?:de\s+)?",
        r"^buscar\s+(?:producto\s+)?",
        r"^ver\s+(?:producto\s+)?",
        r"^hay\s+(?:de\s+)?",
    ]

    for pat in prefixes_to_strip:
        text = re.sub(pat, "", text, flags=re.IGNORECASE).strip()

    suffixes_to_strip = [
        r"\s+me\s+queda\??$",
        r"\s+me\s+quedan\??$",
        r"\s+hay\??$",
        r"\s+tengo\??$",
        r"\s+queda\??$",
        r"\s+quedan\??$",
    ]

    for pat in suffixes_to_strip:
        text = re.sub(pat, "", text, flags=re.IGNORECASE).strip()

    return text.strip()
