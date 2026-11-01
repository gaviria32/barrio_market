import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.customer import Customer
from app.models.expense import Expense
from app.models.inventory import InventoryMovement
from app.models.product import Product
from app.models.receivable import Receivable
from app.models.sale import Sale, SaleItem
from app.services.store_service import register_store_and_owner


@pytest.mark.asyncio
async def test_product_creation_and_integrity(db_session: AsyncSession):
    store, user = await register_store_and_owner(
        session=db_session,
        telegram_id=123456,
        store_name="Tienda Central",
    )

    product = Product(
        store_id=store.id,
        name="Arroz Diana",
        category="Abarrotes",
        presentation="1 kg",
        cost=3800,
        price=4500,
        current_stock=20,
        min_stock=5,
    )
    db_session.add(product)
    await db_session.commit()
    await db_session.refresh(product)

    assert product.id is not None
    assert product.current_stock == 20
    assert product.cost == 3800
    assert product.price == 4500


@pytest.mark.asyncio
async def test_product_cannot_have_negative_stock_in_db(db_session: AsyncSession):
    store, _ = await register_store_and_owner(
        session=db_session,
        telegram_id=654321,
        store_name="Abarrotes Don Pepe",
    )

    invalid_product = Product(
        store_id=store.id,
        name="Leche Alquería",
        category="Lácteos",
        presentation="1 L",
        cost=3000,
        price=4000,
        current_stock=-5,  # Violación del CheckConstraint
    )
    db_session.add(invalid_product)

    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_full_business_models_relationship(db_session: AsyncSession):
    """Prueba la creación coordinada de modelos de negocio vinculados a store_id."""
    store, user = await register_store_and_owner(
        session=db_session,
        telegram_id=777888,
        store_name="Minimarket La 70",
    )

    # 1. Producto y movimiento inicial
    prod = Product(
        store_id=store.id,
        name="Aceite Premier",
        category="Abarrotes",
        presentation="500 ml",
        cost=5000,
        price=6500,
        current_stock=10,
    )
    db_session.add(prod)
    await db_session.flush()

    inv_mov = InventoryMovement(
        store_id=store.id,
        product_id=prod.id,
        user_id=user.id,
        quantity=10,
        movement_type="entrada",
        reason="Inventario inicial",
    )
    db_session.add(inv_mov)

    # 2. Venta
    sale = Sale(
        store_id=store.id,
        user_id=user.id,
        total=6500,
        status="confirmada",
        payment_method="efectivo",
    )
    db_session.add(sale)
    await db_session.flush()

    item = SaleItem(
        sale_id=sale.id,
        product_id=prod.id,
        quantity=1,
        unit_price=6500,
        subtotal=6500,
    )
    db_session.add(item)

    # 3. Cliente y fiado
    cust = Customer(store_id=store.id, name="Doña Gloria", phone="3001234567")
    db_session.add(cust)
    await db_session.flush()

    rec = Receivable(
        store_id=store.id,
        customer_id=cust.id,
        amount=15000,
        status="pendiente",
    )
    db_session.add(rec)

    # 4. Gasto
    exp = Expense(
        store_id=store.id,
        user_id=user.id,
        category="Transporte",
        amount=10000,
        payment_method="efectivo",
        description="Acarreo plaza de mercado",
    )
    db_session.add(exp)

    await db_session.commit()

    assert sale.id is not None
    assert rec.id is not None
    assert exp.id is not None
    assert cust.id is not None
