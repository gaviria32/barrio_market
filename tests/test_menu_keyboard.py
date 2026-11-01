from app.bot.keyboards.menu import get_main_menu_keyboard
from app.utils.urls import is_valid_public_https_url


def test_is_valid_public_https_url():
    # Inválidas: vacías o nulas
    assert is_valid_public_https_url("") is False
    assert is_valid_public_https_url("   ") is False
    assert is_valid_public_https_url(None) is False

    # Inválidas: HTTP no seguro
    assert is_valid_public_https_url("http://ejemplo.com") is False
    assert is_valid_public_https_url("http://localhost:5173") is False

    # Inválidas: Localhost y loopback (rechazadas por Telegram)
    assert is_valid_public_https_url("https://localhost") is False
    assert is_valid_public_https_url("https://localhost:5173") is False
    assert is_valid_public_https_url("https://127.0.0.1") is False
    assert is_valid_public_https_url("https://127.0.0.1:8000") is False
    assert is_valid_public_https_url("https://[::1]") is False

    # Inválidas: IPs privadas o no enrutables
    assert is_valid_public_https_url("https://192.168.1.100") is False
    assert is_valid_public_https_url("https://10.0.0.1") is False
    assert is_valid_public_https_url("https://172.16.0.5") is False
    assert is_valid_public_https_url("https://169.254.1.1") is False
    assert is_valid_public_https_url("https://servidor_local") is False

    # Válidas: Dominios públicos HTTPS
    assert is_valid_public_https_url("https://barriomarket.co") is True
    assert is_valid_public_https_url("https://app.barriomarket.com/dashboard") is True
    assert is_valid_public_https_url("https://tienda-demo.ngrok-free.app") is True
    assert is_valid_public_https_url("https://barriomarket.vercel.app") is True


def test_menu_keyboard_without_miniapp_url():
    """Con URL vacía, solo debe mostrar los 5 botones transaccionales principales."""
    keyboard = get_main_menu_keyboard(miniapp_url="")
    all_buttons = [btn for row in keyboard.inline_keyboard for btn in row]

    assert len(all_buttons) == 5
    # Ningún botón debe ser de tipo web_app
    assert all(btn.web_app is None for btn in all_buttons)

    # Verificar que los 5 botones requeridos están presentes
    callback_data_list = [btn.callback_data for btn in all_buttons]
    assert "menu:sale" in callback_data_list
    assert "menu:inv" in callback_data_list
    assert "menu:credit" in callback_data_list
    assert "menu:expense" in callback_data_list
    assert "menu:report" in callback_data_list


def test_menu_keyboard_with_localhost():
    """Con URL en localhost, Telegram la rechaza, por lo que el teclado NO debe incluir el botón web_app."""
    keyboard = get_main_menu_keyboard(miniapp_url="https://localhost:5173")
    all_buttons = [btn for row in keyboard.inline_keyboard for btn in row]

    assert len(all_buttons) == 5
    assert all(btn.web_app is None for btn in all_buttons)


def test_menu_keyboard_with_valid_public_https_url():
    """Con una URL HTTPS pública válida, el teclado debe incluir el sexto botón de la Mini App."""
    public_url = "https://miniapp.barriomarket.co"
    keyboard = get_main_menu_keyboard(miniapp_url=public_url)
    all_buttons = [btn for row in keyboard.inline_keyboard for btn in row]

    assert len(all_buttons) == 6

    # El último botón debe ser el de la Web App
    web_app_btn = next((b for b in all_buttons if b.web_app is not None), None)
    assert web_app_btn is not None
    assert "Abrir panel visual" in web_app_btn.text
    assert web_app_btn.web_app.url == public_url
