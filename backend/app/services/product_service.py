import logging
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLog
from app.models.idempotency import IdempotencyKey
from app.models.inventory import InventoryMovement
from app.models.product import Product
from app.services.audit_service import record_audit_log
from app.utils.text import normalize_for_search

logger = logging.getLogger(__name__)


class ProductError(Exception):
    """Excepción base para errores de inventario."""
    pass


class DuplicateProductError(ProductError):
    """Se lanza cuando ya existe un producto activo con el mismo nombre y presentación."""
    pass


class NegativeStockError(ProductError):
    """Se lanza cuando un movimiento dejaría el stock en negativo."""
    def __init__(self, current_stock: int, attempted_quantity: int):
        self.current_stock = current_stock
        self.attempted_quantity = attempted_quantity
        super().__init__(
            f"El movimiento dejaría el inventario en negativo. Stock actual: {current_stock}."
        )


class ProductNotFoundError(ProductError):
    """Se lanza cuando no se encuentra el producto en la tienda."""
    pass


class IdempotencyViolationError(ProductError):
    """Se lanza cuando una operación con la misma clave ya fue procesada."""
    pass


async def check_active_product_exists(
    session: AsyncSession,
    store_id: int,
    name: str,
    presentation: str,
    exclude_product_id: int | None = None,
) -> bool:
    """Verifica si ya existe un producto activo con el mismo nombre y presentación en la tienda."""
    stmt = (
        select(Product)
        .where(
            Product.store_id == store_id,
            Product.is_active == True,
            func.lower(Product.name) == name.strip().lower(),
            func.lower(Product.presentation) == presentation.strip().lower(),
        )
    )
    if exclude_product_id:
        stmt = stmt.where(Product.id != exclude_product_id)

    result = await session.execute(stmt)
    return result.scalar_one_or_none() is not None


async def get_product_by_id(
    session: AsyncSession,
    store_id: int,
    product_id: int,
) -> Product | None:
    """Obtiene un producto activo o inactivo garantizando el filtro por store_id."""
    stmt = select(Product).where(
        Product.id == product_id,
        Product.store_id == store_id,
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_product_by_name(
    session: AsyncSession,
    store_id: int,
    name: str,
) -> Product | None:
    """Return a product (active) matching the given name (case‑insensitive)."""
    stmt = select(Product).where(
        Product.store_id == store_id,
        Product.is_active.is_(True),
        func.lower(Product.name) == name.strip().lower(),
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def create_product(
    session: AsyncSession,
    store_id: int,
    user_id: int,
    name: str,
    category: str,
    presentation: str,
    cost: int,
    price: int,
    initial_stock: int,
    min_stock: int,
    idempotency_key: str | None = None,
) -> tuple[Product, InventoryMovement | None]:
    """
    Crea un producto nuevo.
    - Valida que no exista otro producto activo con el mismo nombre y presentación.
    - Si initial_stock > 0, crea el movimiento de entrada con motivo 'Inventario inicial'.
    - Todo en la MISMA transacción de base de datos.
    - Soporta control de idempotencia si se provee idempotency_key.
    """
    clean_name = name.strip()
    clean_cat = category.strip()
    clean_pres = presentation.strip()

    # 1. Comprobar idempotencia si viene clave
    if idempotency_key:
        stmt_key = select(IdempotencyKey).where(IdempotencyKey.key == idempotency_key)
        existing_key = (await session.execute(stmt_key)).scalar_one_or_none()
        if existing_key:
            raise IdempotencyViolationError("Esta operación ya fue ejecutada previamente.")

    # 2. Validar no duplicado activo
    if await check_active_product_exists(session, store_id, clean_name, clean_pres):
        raise DuplicateProductError(
            f"Ya tiene registrado un producto activo llamado '{clean_name}' con presentación '{clean_pres}'."
        )

    # 3. Validar montos y existencias no negativas
    if cost < 0 or price < 0 or initial_stock < 0 or min_stock < 0:
        raise ProductError("Los precios y cantidades no pueden ser negativos.")

    # 4. Crear instancia del producto
    product = Product(
        store_id=store_id,
        name=clean_name,
        category=clean_cat,
        presentation=clean_pres,
        cost=cost,
        price=price,
        current_stock=initial_stock,
        min_stock=min_stock,
        is_active=True,
    )
    session.add(product)
    await session.flush()  # Para obtener product.id

    movement = None
    # 5. Si hay stock inicial, generar movimiento de entrada
    if initial_stock > 0:
        movement = InventoryMovement(
            store_id=store_id,
            product_id=product.id,
            user_id=user_id,
            quantity=initial_stock,
            movement_type="entrada",
            reason="Inventario inicial",
            reference="creation",
        )
        session.add(movement)

    # 6. Registrar en auditoría
    await record_audit_log(
        session=session,
        store_id=store_id,
        user_id=user_id,
        operation="PRODUCT_CREATED",
        changes=f"Producto '{product.name}' ({product.presentation}) creado con stock inicial {initial_stock}.",
    )

    # 7. Registrar idempotencia si aplica
    if idempotency_key:
        idemp_record = IdempotencyKey(
            key=idempotency_key,
            user_id=user_id,
            store_id=store_id,
            operation="create_product",
        )
        session.add(idemp_record)

    await session.commit()
    await session.refresh(product)
    if movement:
        await session.refresh(movement)

    return product, movement


async def update_product(
    session: AsyncSession,
    store_id: int,
    user_id: int,
    product_id: int,
    name: str | None = None,
    category: str | None = None,
    presentation: str | None = None,
    cost: int | None = None,
    price: int | None = None,
    min_stock: int | None = None,
    idempotency_key: str | None = None,
) -> Product:
    """
    Edita los datos de un producto (nombre, categoría, presentación, precios, stock mínimo).
    REGLA: La cantidad en stock NO se edita aquí.
    """
    if idempotency_key:
        stmt_key = select(IdempotencyKey).where(IdempotencyKey.key == idempotency_key)
        existing_key = (await session.execute(stmt_key)).scalar_one_or_none()
        if existing_key:
            raise IdempotencyViolationError("Esta modificación ya fue procesada.")

    product = await get_product_by_id(session, store_id, product_id)
    if not product or not product.is_active:
        raise ProductNotFoundError("El producto no existe o está inactivo.")

    target_name = name.strip() if name is not None else product.name
    target_pres = presentation.strip() if presentation is not None else product.presentation

    # Validar si el nuevo nombre o presentación colisiona con otro producto activo
    if (name is not None or presentation is not None) and await check_active_product_exists(
        session, store_id, target_name, target_pres, exclude_product_id=product.id
    ):
        raise DuplicateProductError(
            f"Ya existe otro producto activo con el nombre '{target_name}' y presentación '{target_pres}'."
        )

    changes_log = []
    if name is not None and name.strip() != product.name:
        changes_log.append(f"nombre: '{product.name}' -> '{name.strip()}'")
        product.name = name.strip()

    if category is not None and category.strip() != product.category:
        changes_log.append(f"categoría: '{product.category}' -> '{category.strip()}'")
        product.category = category.strip()

    if presentation is not None and presentation.strip() != product.presentation:
        changes_log.append(f"presentación: '{product.presentation}' -> '{presentation.strip()}'")
        product.presentation = presentation.strip()

    if cost is not None and cost != product.cost:
        if cost < 0:
            raise ProductError("El costo no puede ser negativo.")
        changes_log.append(f"costo: {product.cost} -> {cost}")
        product.cost = cost

    if price is not None and price != product.price:
        if price < 0:
            raise ProductError("El precio de venta no puede ser negativo.")
        changes_log.append(f"precio: {product.price} -> {price}")
        product.price = price

    if min_stock is not None and min_stock != product.min_stock:
        if min_stock < 0:
            raise ProductError("El stock mínimo no puede ser negativo.")
        changes_log.append(f"mínimo: {product.min_stock} -> {min_stock}")
        product.min_stock = min_stock

    if changes_log:
        await record_audit_log(
            session=session,
            store_id=store_id,
            user_id=user_id,
            operation="PRODUCT_UPDATED",
            changes=f"Producto {product.id} editado: {', '.join(changes_log)}",
        )

    if idempotency_key:
        session.add(
            IdempotencyKey(
                key=idempotency_key,
                user_id=user_id,
                store_id=store_id,
                operation="update_product",
            )
        )

    await session.commit()
    await session.refresh(product)
    return product


async def deactivate_product(
    session: AsyncSession,
    store_id: int,
    user_id: int,
    product_id: int,
    idempotency_key: str | None = None,
) -> Product:
    """Desactiva un producto (borrado lógico). Nunca se elimina de la base de datos."""
    if idempotency_key:
        stmt_key = select(IdempotencyKey).where(IdempotencyKey.key == idempotency_key)
        existing_key = (await session.execute(stmt_key)).scalar_one_or_none()
        if existing_key:
            raise IdempotencyViolationError("Esta desactivación ya fue procesada.")

    product = await get_product_by_id(session, store_id, product_id)
    if not product:
        raise ProductNotFoundError("Producto no encontrado.")

    if not product.is_active:
        return product

    product.is_active = False

    await record_audit_log(
        session=session,
        store_id=store_id,
        user_id=user_id,
        operation="PRODUCT_DEACTIVATED",
        changes=f"Producto '{product.name}' ({product.presentation}, ID {product.id}) desactivado.",
    )

    if idempotency_key:
        session.add(
            IdempotencyKey(
                key=idempotency_key,
                user_id=user_id,
                store_id=store_id,
                operation="deactivate_product",
            )
        )

    await session.commit()
    await session.refresh(product)
    return product


async def register_inventory_movement(
    session: AsyncSession,
    store_id: int,
    user_id: int,
    product_id: int,
    movement_type: str,
    quantity: int,
    reason: str,
    reference: str | None = None,
    idempotency_key: str | None = None,
) -> tuple[Product, InventoryMovement]:
    """
    Registra un movimiento de inventario y actualiza el stock en la MISMA transacción.
    - Bloquea la fila del producto (SELECT FOR UPDATE) para prevenir condiciones de carrera.
    - Valida que el stock nunca quede en negativo. Si ocurre, revierte y lanza NegativeStockError.
    """
    clean_reason = reason.strip()
    if not clean_reason:
        raise ProductError("El motivo del movimiento es obligatorio.")

    if idempotency_key:
        stmt_key = select(IdempotencyKey).where(IdempotencyKey.key == idempotency_key)
        existing_key = (await session.execute(stmt_key)).scalar_one_or_none()
        if existing_key:
            raise IdempotencyViolationError("Este movimiento ya fue registrado.")

    valid_types = {"entrada", "ajuste", "pérdida", "perdida", "daño", "dano", "venta", "devolución", "devolucion"}
    norm_type = movement_type.strip().lower()
    if norm_type not in valid_types:
        raise ProductError(f"Tipo de movimiento '{movement_type}' no válido.")

    # Calcular cantidad con signo
    if norm_type in ("entrada", "devolución", "devolucion"):
        signed_qty = abs(quantity)
    elif norm_type in ("pérdida", "perdida", "daño", "dano", "venta"):
        signed_qty = -abs(quantity)
    elif norm_type == "ajuste":
        signed_qty = quantity  # Puede ser positivo o negativo
    else:
        signed_qty = quantity

    # 1. Bloquear fila del producto para actualizar stock de forma segura
    stmt = (
        select(Product)
        .where(Product.id == product_id, Product.store_id == store_id)
        .with_for_update()
    )
    result = await session.execute(stmt)
    product = result.scalar_one_or_none()

    if not product or not product.is_active:
        raise ProductNotFoundError("El producto no existe o se encuentra inactivo.")

    new_stock = product.current_stock + signed_qty

    # 2. Regla de oro: No permitir stock negativo
    if new_stock < 0:
        raise NegativeStockError(
            current_stock=product.current_stock,
            attempted_quantity=signed_qty,
        )

    # 3. Aplicar nuevo stock
    product.current_stock = new_stock

    # 4. Crear movimiento de inventario en la misma transacción
    movement = InventoryMovement(
        store_id=store_id,
        product_id=product.id,
        user_id=user_id,
        quantity=signed_qty,
        movement_type=norm_type,
        reason=clean_reason,
        reference=reference,
    )
    session.add(movement)

    # 5. Auditoría
    await record_audit_log(
        session=session,
        store_id=store_id,
        user_id=user_id,
        operation="INVENTORY_MOVEMENT",
        changes=f"Movimiento {norm_type} de {signed_qty} unidades en '{product.name}'. Stock anterior: {product.current_stock - signed_qty}, nuevo: {new_stock}. Motivo: {clean_reason}",
    )

    if idempotency_key:
        session.add(
            IdempotencyKey(
                key=idempotency_key,
                user_id=user_id,
                store_id=store_id,
                operation="inventory_movement",
            )
        )

    await session.commit()
    await session.refresh(product)
    await session.refresh(movement)

    return product, movement


async def search_products(
    session: AsyncSession,
    store_id: int,
    query_text: str | None = None,
    category: str | None = None,
    low_stock_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[Product]:
    """
    Busca productos activos en una tienda.
    - Ignora mayúsculas, minúsculas y tildes.
    - Admite coincidencias parciales de palabras.
    - Filtra estrictamente por store_id y is_active = True.
    """
    stmt = (
        select(Product)
        .where(Product.store_id == store_id, Product.is_active == True)
        .order_by(Product.name.asc(), Product.presentation.asc())
    )

    if low_stock_only:
        stmt = stmt.where(Product.current_stock <= Product.min_stock)

    if category:
        stmt = stmt.where(func.lower(Product.category) == category.strip().lower())

    result = await session.execute(stmt)
    products = list(result.scalars().all())

    if not query_text or not query_text.strip():
        return products[offset : offset + limit]

    # Filtrado normalizado en memoria sin tildes para garantizar compatibilidad con PostgreSQL y SQLite
    normalized_query = normalize_for_search(query_text)
    query_tokens = [tok for tok in normalized_query.split() if tok]

    if not query_tokens:
        return products[offset : offset + limit]

    matched_products = []
    for prod in products:
        norm_name = normalize_for_search(prod.name)
        norm_pres = normalize_for_search(prod.presentation)
        norm_cat = normalize_for_search(prod.category)
        haystack = f"{norm_name} {norm_pres} {norm_cat}"

        # Coincidencia si todos los tokens de búsqueda están contenidos en algún lugar del producto
        if all(token in haystack for token in query_tokens):
            matched_products.append(prod)

    return matched_products[offset : offset + limit]


async def get_low_stock_products(
    session: AsyncSession,
    store_id: int,
    limit: int = 50,
    offset: int = 0,
) -> list[Product]:
    """Retorna productos agotados o con stock bajo (stock <= min_stock)."""
    return await search_products(
        session=session,
        store_id=store_id,
        low_stock_only=True,
        limit=limit,
        offset=offset,
    )
