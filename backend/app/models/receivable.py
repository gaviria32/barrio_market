from sqlalchemy import CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin


class Receivable(Base, TimestampMixin):
    """Registro de fiados (cuentas por cobrar de clientes)."""
    __tablename__ = "receivables"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    sale_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sales.id", ondelete="SET NULL"), nullable=True, index=True)
    customer_id: Mapped[int] = mapped_column(Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True)

    amount: Mapped[int] = mapped_column(Integer, nullable=False)  # COP
    # pendiente, pagada
    status: Mapped[str] = mapped_column(String(50), default="pendiente", nullable=False)

    __table_args__ = (
        CheckConstraint("amount >= 0", name="chk_receivable_amount_non_negative"),
    )

    # Relationships
    sale = relationship("Sale", back_populates="receivable")
    customer = relationship("Customer", back_populates="receivables")
