from sqlalchemy import CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin


class CashMovement(Base, TimestampMixin):
    """Movimientos de dinero en caja (entradas por ventas/abonos o salidas por gastos)."""
    __tablename__ = "cash_movements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    # entrada, salida
    movement_type: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)  # COP
    concept: Mapped[str] = mapped_column(String(200), nullable=False)
    # efectivo, transferencia
    payment_method: Mapped[str] = mapped_column(String(50), default="efectivo", nullable=False)

    __table_args__ = (
        CheckConstraint("amount > 0", name="chk_cash_amount_positive"),
    )

    # Relationships
    user = relationship("User", back_populates="cash_movements")
