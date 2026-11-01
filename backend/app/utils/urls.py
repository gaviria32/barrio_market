import ipaddress
from urllib.parse import urlparse


def is_valid_public_https_url(url: str | None) -> bool:
    """
    Verifica si una URL es HTTPS válida y pública (no vacía, no localhost ni redes privadas).
    Telegram exige que las URLs de Web App utilicen HTTPS y sean accesibles públicamente.
    """
    if not url:
        return False

    trimmed = url.strip()
    if not trimmed:
        return False

    try:
        parsed = urlparse(trimmed)
        if parsed.scheme.lower() != "https":
            return False

        hostname = parsed.hostname
        if not hostname:
            return False

        hostname = hostname.lower()

        # Descartar localhost y loopback
        if hostname in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
            return False

        # Comprobar si es una dirección IP privada o no enrutable
        try:
            ip = ipaddress.ip_address(hostname)
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_reserved
                or ip.is_link_local
                or ip.is_unspecified
            ):
                return False
        except ValueError:
            # Si no es IP, es un nombre de host. Asegurar que contenga dominio (ej. ejemplo.com)
            if "." not in hostname:
                return False

        return True
    except Exception:
        return False
