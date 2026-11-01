from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin


class Expense(Base, TimestampMixin):
    """Gastos del negocio."""
    __tablename__ = "expenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    # Transporte, Servicios, Compras menores, Otros
    category: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)  # COP
    payment_method: Mapped[str] = mapped_column(String(50), default="efectivo", nullable=False)
    # pagado
    status: Mapped[str] = mapped_column(String(50), default="pagado", nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("amount > 0", name="chk_expense_amount_positive"),
    )

    # Relationships
    store = relationship("Store", back_populates="expenses")
    user = relationship("User", back_populates="expenses")
