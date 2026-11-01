"""Script para crear la base de datos barrio_test en PostgreSQL si aún no existe."""

import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

import asyncpg
from app.config import get_settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("SetupTestDB")


async def main():
    settings = get_settings()
    # Conectarse a la base de datos principal o postgres default
    user = "barrio_user"
    password = "barrio_pass"
    host = "localhost"
    port = 5432

    logger.info("Conectando a PostgreSQL en %s:%s como %s...", host, port, user)
    try:
        conn = await asyncpg.connect(
            user=user,
            password=password,
            database="barrio_db",
            host=host,
            port=port,
        )
    except Exception as exc:
        logger.error("No se pudo conectar a PostgreSQL: %s", exc)
        logger.info(
            "Asegúrese de que el contenedor de Docker esté corriendo con: docker compose up -d postgres"
        )
        return

    try:
        # Verificar si la base de datos barrio_test ya existe
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = 'barrio_test'"
        )
        if not exists:
            logger.info("Creando base de datos 'barrio_test'...")
            await conn.execute("CREATE DATABASE barrio_test OWNER barrio_user")
            logger.info("✅ Base de datos 'barrio_test' creada exitosamente.")
        else:
            logger.info("ℹ️ La base de datos 'barrio_test' ya existe.")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
