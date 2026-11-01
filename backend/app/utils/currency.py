import re


def parse_cop_amount(text: str | None) -> int | None:
    """
    Parsea una cantidad en pesos colombianos (COP).
    Acepta formatos como:
      - '5000'
      - '5.000'
      - '$5000'
      - '$ 5.000'
      - '5,000' (si se usa coma de miles)
    Rechaza:
      - Números negativos (-5000)
      - Decimales (5000.50 o 5000,50)
      - Texto no numérico o vacío
    Retorna el entero en COP o None si es inválido.
    """
    if not text:
        return None

    cleaned = text.strip()
    if not cleaned:
        return None

    # Rechazar negativos explícitos
    if cleaned.startswith("-"):
        return None

    # Quitar signo de pesos inicial
    if cleaned.startswith("$"):
        cleaned = cleaned[1:].strip()

    # Si contiene separadores decimales (ej. coma o punto seguido de exactamente 1 o 2 dígitos al final y sin más puntos)
    # Por ejemplo "5000.5" o "5000,50" -> es decimal, debe rechazarse
    if re.search(r"[.,]\d{1,2}$", cleaned) and not re.search(r"^\d{1,3}([.]\d{3})+$", cleaned):
        return None

    # Quitar puntos o comas usados como separadores de miles
    # En Colombia se usa el punto: 50.000 -> 50000
    cleaned_digits = cleaned.replace(".", "").replace(",", "").replace(" ", "")

    if not cleaned_digits.isdigit():
        return None

    try:
        val = int(cleaned_digits)
        return val if val >= 0 else None
    except ValueError:
        return None


def format_cop(amount: int | None) -> str:
    """Formatea un entero en pesos colombianos con separador de miles por punto (ej. $ 15.000)."""
    if amount is None:
        return "$ 0"
    # Formato con coma y reemplazar por punto para estándar colombiano
    formatted = f"{amount:,}".replace(",", ".")
    return f"$ {formatted}"
