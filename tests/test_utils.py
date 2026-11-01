from app.utils.currency import format_cop, parse_cop_amount
from app.utils.text import extract_product_search_term, normalize_for_search, strip_accents


def test_parse_cop_amount():
    # Entradas válidas comunes
    assert parse_cop_amount("5000") == 5000
    assert parse_cop_amount("5.000") == 5000
    assert parse_cop_amount("$5000") == 5000
    assert parse_cop_amount("$ 5.000") == 5000
    assert parse_cop_amount("150.000") == 150000
    assert parse_cop_amount("  $ 20.000  ") == 20000
    assert parse_cop_amount("0") == 0

    # Entradas inválidas: negativas, decimales, texto
    assert parse_cop_amount("-5000") is None
    assert parse_cop_amount("5000.50") is None
    assert parse_cop_amount("5000,50") is None
    assert parse_cop_amount("gratis") is None
    assert parse_cop_amount("") is None
    assert parse_cop_amount(None) is None


def test_format_cop():
    assert format_cop(5000) == "$ 5.000"
    assert format_cop(150000) == "$ 150.000"
    assert format_cop(0) == "$ 0"
    assert format_cop(None) == "$ 0"


def test_text_normalization_and_nl_cleaner():
    assert strip_accents("Café con Azúcar") == "Cafe con Azucar"
    assert normalize_for_search("  Águila ROJA  ") == "aguila roja"

    assert extract_product_search_term("¿cuánto arroz me queda?") == "arroz"
    assert extract_product_search_term("cuanto aceite hay?") == "aceite"
    assert extract_product_search_term("stock de leche") == "leche"
    assert extract_product_search_term("panela") == "panela"
