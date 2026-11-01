from datetime import datetime, timezone
import pytz
from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin
from app.utils.currency import format_cop

BOGOTA_TZ = pytz.timezone("America/Bogota")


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
        Index("ix_cash_movements_store_created", "store_id", "created_at"),
    )

    # Relationships
    user = relationship("User", back_populates="cash_movements")

    @property
    def created_at_bogota(self) -> datetime:
        """Convierte la fecha UTC a hora de Bogotá."""
        if self.created_at.tzinfo is None:
            utc_dt = self.created_at.replace(tzinfo=timezone.utc)
        else:
            utc_dt = self.created_at
        return utc_dt.astimezone(BOGOTA_TZ)

    @property
    def formatted_datetime(self) -> str:
        """Fecha y hora completas ej. 01/11/2026 02:30 PM."""
        return self.created_at_bogota.strftime("%d/%m/%Y %I:%M %p")

    @property
    def formatted_amount(self) -> str:
        """Valor formateado en pesos colombianos."""
        return format_cop(self.amount)
