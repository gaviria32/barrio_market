from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.store import Store
from app.models.user import User
from app.services.audit_service import record_audit_log


async def get_user_by_telegram_id(session: AsyncSession, telegram_id: int) -> User | None:
    """Busca un usuario por su telegram_id, incluyendo su tienda asociada."""
    stmt = (
        select(User)
        .where(User.telegram_id == telegram_id)
        .options(selectinload(User.store))
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_store_by_id(session: AsyncSession, store_id: int) -> Store | None:
    """Busca una tienda por su id."""
    stmt = select(Store).where(Store.id == store_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def register_store_and_owner(
    session: AsyncSession,
    telegram_id: int,
    store_name: str,
) -> tuple[Store, User]:
    """
    Crea una tienda y vincula al usuario de Telegram como propietario.
    Garantiza que una cuenta de Telegram solo pueda tener UNA tienda.
    Si ya existe, retorna la tienda y usuario existentes sin crear duplicados.
    """
    existing_user = await get_user_by_telegram_id(session, telegram_id)
    if existing_user:
        return existing_user.store, existing_user

    # Crear tienda
    clean_name = store_name.strip()
    if not clean_name:
        clean_name = "Mi Tienda"

    store = Store(name=clean_name)
    session.add(store)
    await session.flush()  # Obtener store.id

    # Crear usuario propietario (sin campo role en MVP)
    user = User(
        telegram_id=telegram_id,
        store_id=store.id,
    )
    session.add(user)
    await session.flush()

    # Registrar en auditoría
    await record_audit_log(
        session=session,
        store_id=store.id,
        user_id=user.id,
        operation="STORE_CREATED",
        changes=f"Tienda '{store.name}' creada por telegram_id {telegram_id}",
    )

    await session.commit()
    await session.refresh(store)
    await session.refresh(user)

    return store, user
