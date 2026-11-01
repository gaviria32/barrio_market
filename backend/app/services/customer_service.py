import logging
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.customer import Customer
from app.models.payment import Payment
from app.models.receivable import Receivable
from app.utils.text import normalize_for_search

logger = logging.getLogger(__name__)


class CustomerError(Exception):
    """Excepción base para errores del módulo de clientes."""
    pass


class DuplicateCustomerError(CustomerError):
    """Se intenta registrar un cliente que ya existe activo."""
    pass


class CustomerNotFoundError(CustomerError):
    """Cliente no encontrado."""
    pass


class CustomerHasFinancialHistoryError(CustomerError):
    """No se permite eliminar un cliente que tiene deudas o pagos registrados."""
    pass


async def create_customer(
    session: AsyncSession,
    store_id: int,
    name: str,
    document_id: str | None = None,
    phone: str | None = None,
) -> Customer:
    """
    Crea un nuevo cliente para la tienda:
    - Nombre obligatorio (mínimo 2 caracteres).
    - Cédula (C.C.) opcional, pero si se ingresa no puede estar repetida en clientes activos.
    - Teléfono opcional.
    """
    clean_name = name.strip()
    if len(clean_name) < 2:
        raise CustomerError("El nombre del cliente debe tener al menos 2 caracteres.")

    clean_doc = document_id.strip() if document_id and document_id.strip() else None
    clean_phone = phone.strip() if phone and phone.strip() else None

    # 1. Validar cédula única entre clientes activos de la tienda
    if clean_doc:
        stmt_doc = select(Customer).where(
            Customer.store_id == store_id,
            Customer.document_id == clean_doc,
            Customer.is_active == True,
        )
        existing_by_doc = (await session.execute(stmt_doc)).scalar_one_or_none()
        if existing_by_doc:
            raise DuplicateCustomerError(
                f"Ya existe un cliente activo registrado con la cédula {clean_doc} ({existing_by_doc.name})."
            )

    # 2. Validar que no haya otro cliente activo con el mismo nombre exacto
    normalized_input_name = normalize_for_search(clean_name)
    stmt_name = select(Customer).where(
        Customer.store_id == store_id,
        Customer.is_active == True,
    )
    active_customers = (await session.execute(stmt_name)).scalars().all()
    for cust in active_customers:
        if normalize_for_search(cust.name) == normalized_input_name:
            raise DuplicateCustomerError(
                f"Ya tiene registrado un cliente activo llamado '{clean_name}'."
            )

    customer = Customer(
        store_id=store_id,
        name=clean_name,
        document_id=clean_doc,
        phone=clean_phone,
        is_active=True,
    )
    session.add(customer)
    await session.commit()
    await session.refresh(customer)
    return customer


async def search_customers(
    session: AsyncSession,
    store_id: int,
    query_text: str | None = None,
    active_only: bool = True,
    limit: int = 50,
) -> list[Customer]:
    """
    Busca clientes en la tienda:
    - Ignora mayúsculas y tildes en el nombre.
    - Admite coincidencia parcial en nombre o coincidencia en documento.
    """
    stmt = select(Customer).where(Customer.store_id == store_id)
    if active_only:
        stmt = stmt.where(Customer.is_active == True)

    if query_text and query_text.strip():
        term = query_text.strip()
        norm_term = normalize_for_search(term)

        # Cargar clientes de la tienda y filtrar insensible a acentos
        customers = list((await session.execute(stmt)).scalars().all())
        matched = []
        for c in customers:
            name_norm = normalize_for_search(c.name)
            doc_norm = normalize_for_search(c.document_id or "")
            if norm_term in name_norm or (c.document_id and norm_term in doc_norm):
                matched.append(c)
        matched.sort(key=lambda x: x.name.lower())
        return matched[:limit]

    stmt = stmt.order_by(Customer.name.asc()).limit(limit)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_customer_by_id(
    session: AsyncSession,
    store_id: int,
    customer_id: int,
) -> Customer | None:
    """Obtiene un cliente por ID verificando pertenencia a la tienda."""
    stmt = select(Customer).where(Customer.store_id == store_id, Customer.id == customer_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def update_customer(
    session: AsyncSession,
    store_id: int,
    customer_id: int,
    name: str | None = None,
    document_id: str | None = None,
    phone: str | None = None,
) -> Customer:
    """Actualiza datos del cliente con validación de no duplicados."""
    customer = await get_customer_by_id(session, store_id, customer_id)
    if not customer:
        raise CustomerNotFoundError("Cliente no encontrado.")

    if name is not None:
        clean_name = name.strip()
        if len(clean_name) < 2:
            raise CustomerError("El nombre debe tener al menos 2 caracteres.")
        # Validar duplicado de nombre con otro cliente activo
        stmt = select(Customer).where(
            Customer.store_id == store_id,
            Customer.id != customer_id,
            Customer.is_active == True,
        )
        others = (await session.execute(stmt)).scalars().all()
        if any(normalize_for_search(o.name) == normalize_for_search(clean_name) for o in others):
            raise DuplicateCustomerError(f"Ya existe otro cliente activo llamado '{clean_name}'.")
        customer.name = clean_name

    if document_id is not None:
        clean_doc = document_id.strip() if document_id.strip() else None
        if clean_doc:
            stmt_doc = select(Customer).where(
                Customer.store_id == store_id,
                Customer.id != customer_id,
                Customer.document_id == clean_doc,
                Customer.is_active == True,
            )
            existing_doc = (await session.execute(stmt_doc)).scalar_one_or_none()
            if existing_doc:
                raise DuplicateCustomerError(f"La cédula {clean_doc} ya está asignada a {existing_doc.name}.")
        customer.document_id = clean_doc

    if phone is not None:
        customer.phone = phone.strip() if phone.strip() else None

    await session.commit()
    await session.refresh(customer)
    return customer


async def deactivate_customer(
    session: AsyncSession,
    store_id: int,
    customer_id: int,
) -> Customer:
    """Desactiva un cliente (nunca lo elimina físicamente)."""
    customer = await get_customer_by_id(session, store_id, customer_id)
    if not customer:
        raise CustomerNotFoundError("Cliente no encontrado.")

    customer.is_active = False
    await session.commit()
    await session.refresh(customer)
    return customer


async def delete_customer(
    session: AsyncSession,
    store_id: int,
    customer_id: int,
) -> None:
    """
    Elimina físicamente un cliente ÚNICAMENTE si no tiene historial financiero
    (ni deudas ni abonos). Si tiene historial, exige desactivarlo.
    """
    customer = await get_customer_by_id(session, store_id, customer_id)
    if not customer:
        raise CustomerNotFoundError("Cliente no encontrado.")

    # Verificar si tiene deudas o abonos
    stmt_debts = select(func.count(Receivable.id)).where(
        Receivable.store_id == store_id,
        Receivable.customer_id == customer_id,
    )
    debt_count = (await session.execute(stmt_debts)).scalar() or 0

    stmt_payments = select(func.count(Payment.id)).where(
        Payment.store_id == store_id,
        Payment.customer_id == customer_id,
    )
    payment_count = (await session.execute(stmt_payments)).scalar() or 0

    if debt_count > 0 or payment_count > 0:
        raise CustomerHasFinancialHistoryError(
            "No se puede eliminar un cliente con historial de compras o pagos. "
            "En su lugar, puede desactivarlo para que no aparezca en nuevas ventas."
        )

    await session.delete(customer)
    await session.commit()


async def get_customer_financial_summary(
    session: AsyncSession,
    store_id: int,
    customer_id: int,
) -> dict:
    """
    Retorna el estado financiero consolidado de un cliente:
    - total_deuda_original: suma de deudas no anuladas
    - total_abonado: suma de pagos realizados
    - saldo_pendiente: saldo por cobrar
    - deudas_activas: cantidad de deudas en estado 'pendiente'
    """
    customer = await get_customer_by_id(session, store_id, customer_id)
    if not customer:
        raise CustomerNotFoundError("Cliente no encontrado.")

    stmt_debts = (
        select(Receivable)
        .where(
            Receivable.store_id == store_id,
            Receivable.customer_id == customer_id,
            Receivable.status != "anulada",
        )
        .options(selectinload(Receivable.payments), selectinload(Receivable.sale))
        .order_by(Receivable.created_at.desc())
    )
    debts = list((await session.execute(stmt_debts)).scalars().all())

    total_deuda_original = sum(d.amount for d in debts)
    total_abonado = sum(d.paid_amount for d in debts)
    saldo_pendiente = sum(d.pending_balance for d in debts)
    deudas_pendientes = [d for d in debts if d.status == "pendiente"]

    return {
        "customer": customer,
        "total_deuda_original": total_deuda_original,
        "total_abonado": total_abonado,
        "saldo_pendiente": saldo_pendiente,
        "deudas_pendientes_count": len(deudas_pendientes),
        "debts": debts,
    }
