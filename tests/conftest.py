import asyncio
import os
import sys
from collections.abc import AsyncGenerator
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

# Añadir backend y scripts al sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import Base, get_db
from app.main import app

# URL por defecto para PostgreSQL barrio_test
PG_TEST_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://barrio_user:barrio_pass@localhost:5432/barrio_test",
)
SQLITE_TEST_URL = "sqlite+aiosqlite:///:memory:"


def get_test_engine():
    """
    Intenta conectar a PostgreSQL (barrio_test). Si PostgreSQL no está corriendo
    en el host (por ejemplo, si Docker no ha sido iniciado localmente),
    utiliza SQLite en memoria para no bloquear la ejecución y notifica en log.
    """
    # Probar conexión síncrona o directa si es posible
    import socket
    pg_host = "localhost"
    pg_port = 5432
    pg_available = False

    try:
        with socket.create_connection((pg_host, pg_port), timeout=1):
            pg_available = True
    except (OSError, ConnectionRefusedError):
        pg_available = False

    if pg_available and not os.getenv("FORCE_SQLITE"):
        print(f"\n[TEST DB] Conectando a PostgreSQL: {PG_TEST_URL}")
        engine = create_async_engine(
            PG_TEST_URL,
            echo=False,
            future=True,
            poolclass=NullPool,
        )
    else:
        print(f"\n[TEST DB] PostgreSQL no detectado en localhost:5432. Usando fallback: {SQLITE_TEST_URL}")
        engine = create_async_engine(
            SQLITE_TEST_URL,
            echo=False,
            future=True,
            poolclass=NullPool,
        )

    return engine


test_engine = get_test_engine()

TestingSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


@pytest_asyncio.fixture(autouse=True)
async def setup_test_db() -> AsyncGenerator[None, None]:
    """Crea todas las tablas antes de cada prueba y las limpia al finalizar."""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Sesión de base de datos aislada para pruebas."""
    async with TestingSessionLocal() as session:
        yield session


@pytest_asyncio.fixture
async def async_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Cliente HTTP asíncrono configurado con la base de datos de prueba."""
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    app.dependency_overrides.clear()
