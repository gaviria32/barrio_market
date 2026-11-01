import pytest
from httpx import AsyncClient
from app.config import get_settings

settings = get_settings()


@pytest.mark.asyncio
async def test_health_endpoint(async_client: AsyncClient):
    response = await async_client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "barrio_market_backend"
    assert data["timezone"] == "America/Bogota"
    assert "timestamp_utc" in data


@pytest.mark.asyncio
async def test_telegram_webhook_forbidden_without_secret(async_client: AsyncClient):
    # Sin cabecera o con cabecera incorrecta debe devolver 403
    response = await async_client.post(
        "/telegram/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": "token_falso"},
        json={"update_id": 12345},
    )
    assert response.status_code == 403
    assert "inválido" in response.json()["detail"].lower()
