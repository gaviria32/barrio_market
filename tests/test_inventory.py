import asyncio
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inventory import InventoryMovement
from app.models.product import Product
from app.services.product_service import (
    DuplicateProductError,
    IdempotencyViolationError,
    NegativeStockError,
    ProductNotFoundError,
    create_product,
    deactivate_product,
    get_low_stock_products,
    get_product_by_id,
    register_inventory_movement,
    search_products,
    update_product,
)
from app.services.store_service import register_store_and_owner
from app.utils.text import extract_product_search_term


@pytest.mark.asyncio
async def test_negative_stock_movement_rejected(db_session: AsyncSession):
    """1. Movimiento que deja stock negativo debe ser rechazado y no alterar el stock actual."""
    store, user = await register_store_and_owner(db_session, 1001, "Tienda La 10")

    product, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Panela El Trébol",
        category="Abarrotes",
        presentation="500 g",
        cost=2000,
        price=2500,
        initial_stock=5,
        min_stock=2,
    )
    assert product.current_stock == 5

    # Intentar restar 6 unidades cuando solo hay 5
    with pytest.raises(NegativeStockError) as exc_info:
        await register_inventory_movement(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            product_id=product.id,
            movement_type="perdida",
            quantity=6,
            reason="Se partieron todas",
        )

    assert exc_info.value.current_stock == 5
    assert exc_info.value.attempted_quantity == -6

    # Re-consultar desde la base de datos para verificar que el stock sigue intacto
    refreshed = await get_product_by_id(db_session, store.id, product.id)
    assert refreshed.current_stock == 5

    # Verificar que no se creó ningún movimiento de inventario por la falla
    mov_stmt = select(InventoryMovement).where(
        InventoryMovement.product_id == product.id,
        InventoryMovement.movement_type == "perdida",
    )
    assert (await db_session.execute(mov_stmt)).scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_stock_and_movement_consistent_in_same_transaction(db_session: AsyncSession):
    """2. Stock y movimiento de inventario deben registrarse de forma consistente y atómica."""
    store, user = await register_store_and_owner(db_session, 1002, "Supermercado San José")

    # Creación con stock inicial 10 genera movimiento de entrada
    product, init_mov = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Aceite Girasol",
        category="Abarrotes",
        presentation="1 L",
        cost=8000,
        price=10500,
        initial_stock=10,
        min_stock=3,
    )
    assert product.current_stock == 10
    assert init_mov is not None
    assert init_mov.quantity == 10
    assert init_mov.movement_type == "entrada"
    assert init_mov.reason == "Inventario inicial"

    # Registrar entrada adicional de 15 unidades
    updated_prod, entry_mov = await register_inventory_movement(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        product_id=product.id,
        movement_type="entrada",
        quantity=15,
        reason="Llegó distribuidora",
    )
    assert updated_prod.current_stock == 25
    assert entry_mov.quantity == 15
    assert entry_mov.movement_type == "entrada"

    # Registrar pérdida de 3 unidades
    updated_prod2, loss_mov = await register_inventory_movement(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        product_id=product.id,
        movement_type="perdida",
        quantity=3,
        reason="Frasco averiado en bodega",
    )
    assert updated_prod2.current_stock == 22
    assert loss_mov.quantity == -3
    assert loss_mov.movement_type == "perdida"


@pytest.mark.asyncio
async def test_duplicate_active_product_prevention(db_session: AsyncSession):
    """3. No puede haber dos productos activos con el mismo nombre y presentación en una tienda."""
    store, user = await register_store_and_owner(db_session, 1003, "Granero Popular")

    # 1. Crear Arroz Diana 1 kg
    p1, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Arroz Diana",
        category="Abarrotes",
        presentation="1 kg",
        cost=3800,
        price=4500,
        initial_stock=20,
        min_stock=5,
    )
    assert p1.id is not None

    # 2. Intentar crear otro producto activo con el mismo nombre y presentación (distintas mayúsculas)
    with pytest.raises(DuplicateProductError):
        await create_product(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            name="  arroz diana  ",
            category="Abarrotes",
            presentation="1 KG",
            cost=3900,
            price=4600,
            initial_stock=10,
            min_stock=5,
        )

    # 3. Presentación distinta SÍ está permitida ("Arroz Diana 500 g")
    p_diff_pres, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Arroz Diana",
        category="Abarrotes",
        presentation="500 g",
        cost=2000,
        price=2400,
        initial_stock=15,
        min_stock=5,
    )
    assert p_diff_pres.id is not None
    assert p_diff_pres.id != p1.id

    # 4. Desactivar el primer producto y verificar que ahora sí permite crearlo de nuevo
    await deactivate_product(db_session, store.id, user.id, p1.id)
    p_recreated, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Arroz Diana",
        category="Abarrotes",
        presentation="1 kg",
        cost=4000,
        price=4800,
        initial_stock=30,
        min_stock=5,
    )
    assert p_recreated.id is not None


@pytest.mark.asyncio
async def test_search_unaccent_case_insensitive_and_partial(db_session: AsyncSession):
    """4. Búsqueda insensible a mayúsculas, minúsculas, tildes y coincidencias parciales."""
    store, user = await register_store_and_owner(db_session, 1004, "Abarrotes Don Lucho")

    await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Café Águila Roja",
        category="Bebidas",
        presentation="500 g",
        cost=7000,
        price=9000,
        initial_stock=12,
        min_stock=3,
    )

    await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Azúcar Manuelita",
        category="Abarrotes",
        presentation="1 kg",
        cost=3200,
        price=4000,
        initial_stock=8,
        min_stock=4,
    )

    # 1. Búsqueda sin tilde ("cafe" encuentra "Café")
    res1 = await search_products(db_session, store.id, query_text="cafe")
    assert len(res1) == 1
    assert res1[0].name == "Café Águila Roja"

    # 2. Búsqueda con mayúsculas y tilde ("ÁGUILA")
    res2 = await search_products(db_session, store.id, query_text="ÁGUILA")
    assert len(res2) == 1
    assert res2[0].name == "Café Águila Roja"

    # 3. Búsqueda sin tilde ("azucar" encuentra "Azúcar")
    res3 = await search_products(db_session, store.id, query_text="azucar")
    assert len(res3) == 1
    assert res3[0].name == "Azúcar Manuelita"

    # 4. Extracción de lenguaje natural en preguntas colombianas
    nl_query = "¿cuánto café me queda?"
    term = extract_product_search_term(nl_query)
    assert term == "café"
    res4 = await search_products(db_session, store.id, query_text=term)
    assert len(res4) == 1
    assert res4[0].name == "Café Águila Roja"


@pytest.mark.asyncio
async def test_product_status_boundaries(db_session: AsyncSession):
    """5. Estados del producto en los bordes: Agotado (0), Bajo (<= min_stock), Normal (> min_stock)."""
    store, user = await register_store_and_owner(db_session, 1005, "Variedades Central")

    # Mínimo de referencia: 5
    min_val = 5

    # Caso A: Stock = 0 -> Agotado
    p_zero, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Sal Refisal",
        category="Abarrotes",
        presentation="1 kg",
        cost=1000,
        price=1500,
        initial_stock=0,
        min_stock=min_val,
    )
    assert p_zero.stock_status == "Agotado"
    assert "🔴" in p_zero.status_label

    # Caso B: Stock = 5 (Exactamente igual al mínimo) -> Bajo
    p_equal, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Harina PAN",
        category="Abarrotes",
        presentation="1 kg",
        cost=3000,
        price=4000,
        initial_stock=5,
        min_stock=min_val,
    )
    assert p_equal.stock_status == "Bajo"
    assert "🟡" in p_equal.status_label

    # Caso C: Stock = 6 (Mínimo + 1) -> Normal
    p_normal, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Frijol Bola Roja",
        category="Abarrotes",
        presentation="1 kg",
        cost=6000,
        price=7500,
        initial_stock=6,
        min_stock=min_val,
    )
    assert p_normal.stock_status == "Normal"
    assert "🟢" in p_normal.status_label

    # Caso D: Stock = 1 (Mayor a 0 pero menor al mínimo) -> Bajo
    p_low, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Lentejas Diana",
        category="Abarrotes",
        presentation="500 g",
        cost=2500,
        price=3200,
        initial_stock=1,
        min_stock=min_val,
    )
    assert p_low.stock_status == "Bajo"

    # Verificar que el servicio de alertas agrupa correctamente Agotados y Bajos
    alerts = await get_low_stock_products(db_session, store.id)
    alert_names = [p.name for p in alerts]
    assert "Sal Refisal" in alert_names       # Agotado (0)
    assert "Harina PAN" in alert_names        # Bajo (5)
    assert "Lentejas Diana" in alert_names    # Bajo (1)
    assert "Frijol Bola Roja" not in alert_names  # Normal (6)


@pytest.mark.asyncio
async def test_idempotency_prevents_duplicate_creation_and_movement(db_session: AsyncSession):
    """6. Idempotencia: Una doble confirmación con la misma clave no duplica productos ni movimientos."""
    store, user = await register_store_and_owner(db_session, 1006, "Tienda La 80")

    # 1. Idempotencia en creación de producto
    idemp_key_prod = "test_create_prod_token_abc"
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Chocolatina Jet",
        category="Pasabocas",
        presentation="Unidad",
        cost=500,
        price=800,
        initial_stock=50,
        min_stock=10,
        idempotency_key=idemp_key_prod,
    )
    assert prod.id is not None

    # Repetir la misma llamada con la misma clave de idempotencia
    with pytest.raises(IdempotencyViolationError):
        await create_product(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            name="Chocolatina Jet",
            category="Pasabocas",
            presentation="Unidad",
            cost=500,
            price=800,
            initial_stock=50,
            min_stock=10,
            idempotency_key=idemp_key_prod,
        )

    # 2. Idempotencia en movimiento de inventario
    idemp_key_mov = "test_mov_token_xyz"
    prod_updated, _ = await register_inventory_movement(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        product_id=prod.id,
        movement_type="entrada",
        quantity=20,
        reason="Pedido de chocolatinas",
        idempotency_key=idemp_key_mov,
    )
    assert prod_updated.current_stock == 70

    # Repetir la confirmación del movimiento con la misma clave
    with pytest.raises(IdempotencyViolationError):
        await register_inventory_movement(
            session=db_session,
            store_id=store.id,
            user_id=user.id,
            product_id=prod.id,
            movement_type="entrada",
            quantity=20,
            reason="Pedido de chocolatinas",
            idempotency_key=idemp_key_mov,
        )

    # El stock debe seguir en 70 (no 90)
    assert prod_updated.current_stock == 70


@pytest.mark.asyncio
async def test_strict_isolation_between_stores(db_session: AsyncSession):
    """7. Aislamiento total: La Tienda A no puede ver ni modificar productos de la Tienda B."""
    store_a, user_a = await register_store_and_owner(db_session, 2001, "Tienda Don Juan (Tienda A)")
    store_b, user_b = await register_store_and_owner(db_session, 2002, "Supertienda El Poblado (Tienda B)")

    # Tienda A crea Arroz Diana 1 kg
    prod_a, _ = await create_product(
        session=db_session,
        store_id=store_a.id,
        user_id=user_a.id,
        name="Arroz Diana",
        category="Abarrotes",
        presentation="1 kg",
        cost=3800,
        price=4500,
        initial_stock=30,
        min_stock=5,
    )

    # Tienda B también puede crear Arroz Diana 1 kg en su propia tienda sin conflicto
    prod_b, _ = await create_product(
        session=db_session,
        store_id=store_b.id,
        user_id=user_b.id,
        name="Arroz Diana",
        category="Abarrotes",
        presentation="1 kg",
        cost=4000,
        price=4800,
        initial_stock=10,
        min_stock=2,
    )

    assert prod_a.id != prod_b.id
    assert prod_a.store_id == store_a.id
    assert prod_b.store_id == store_b.id

    # Tienda A busca productos: solo ve prod_a
    prods_store_a = await search_products(db_session, store_a.id)
    assert len(prods_store_a) == 1
    assert prods_store_a[0].id == prod_a.id

    # Tienda B busca productos: solo ve prod_b
    prods_store_b = await search_products(db_session, store_b.id)
    assert len(prods_store_b) == 1
    assert prods_store_b[0].id == prod_b.id

    # Tienda B NO puede acceder al producto de Tienda A por ID
    stolen_prod = await get_product_by_id(db_session, store_b.id, prod_a.id)
    assert stolen_prod is None

    # Tienda B intenta modificar producto de Tienda A -> ProductNotFoundError
    with pytest.raises(ProductNotFoundError):
        await update_product(
            session=db_session,
            store_id=store_b.id,
            user_id=user_b.id,
            product_id=prod_a.id,
            price=99999,
        )

    # Tienda B intenta registrar movimiento en producto de Tienda A -> ProductNotFoundError
    with pytest.raises(ProductNotFoundError):
        await register_inventory_movement(
            session=db_session,
            store_id=store_b.id,
            user_id=user_b.id,
            product_id=prod_a.id,
            movement_type="entrada",
            quantity=50,
            reason="Intrusión",
        )


@pytest.mark.asyncio
async def test_concurrent_movements_real_concurrency_independent_sessions(db_session: AsyncSession):
    """
    Prueba concurrencia real: dos sesiones asíncronas independientes intentan descontar stock
    simultáneamente sobre el mismo producto.
    Con stock inicial = 10 y dos intentos concurrentes de descontar 7 cada uno:
    - Una debe tener éxito (stock baja a 3).
    - La otra debe fallar con NegativeStockError por el bloqueo de fila SELECT FOR UPDATE.
    - El stock final debe quedar exactamente en 3, jamás negativo.
    """
    from conftest import TestingSessionLocal

    store, user = await register_store_and_owner(db_session, 4001, "Tienda Concurrencia")
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Atún Van Camps",
        category="Abarrotes",
        presentation="184 g",
        cost=5000,
        price=7000,
        initial_stock=10,
        min_stock=2,
    )
    product_id = prod.id

    async def attempt_decrement(session_maker, user_id, qty, reason_text):
        async with session_maker() as session:
            return await register_inventory_movement(
                session=session,
                store_id=store.id,
                user_id=user_id,
                product_id=product_id,
                movement_type="perdida",
                quantity=qty,
                reason=reason_text,
            )

    results = await asyncio.gather(
        attempt_decrement(TestingSessionLocal, user.id, 7, "Intento concurrente 1"),
        attempt_decrement(TestingSessionLocal, user.id, 7, "Intento concurrente 2"),
        return_exceptions=True,
    )

    successes = [r for r in results if not isinstance(r, Exception)]
    errors = [r for r in results if isinstance(r, NegativeStockError)]

    # Exactamente una transacción gana y la otra se rechaza
    assert len(successes) == 1, f"Se esperaba 1 éxito, pero hubo {len(successes)}"
    assert len(errors) == 1, f"Se esperaba 1 NegativeStockError, pero hubo {len(errors)}"

    # Verificar stock final en base de datos con una sesión limpia
    async with TestingSessionLocal() as check_session:
        final_prod = await get_product_by_id(check_session, store.id, product_id)
        assert final_prod.current_stock == 3
