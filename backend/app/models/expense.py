from datetime import datetime, timezone
import pytz
from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin
from app.utils.currency import format_cop

BOGOTA_TZ = pytz.timezone("America/Bogota")


class Expense(Base, TimestampMixin):
    """Gastos del negocio."""
    __tablename__ = "expenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    concept: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    # Servicios públicos, Arriendo, Transporte, Compra de elementos, Mantenimiento, Otros
    category: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)  # COP
    # efectivo, transferencia
    payment_method: Mapped[str] = mapped_column(String(50), default="efectivo", nullable=False)
    # pagado
    status: Mapped[str] = mapped_column(String(50), default="pagado", nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("amount > 0", name="chk_expense_amount_positive"),
        Index("ix_expenses_store_created", "store_id", "created_at"),
    )

    # Relationships
    store = relationship("Store", back_populates="expenses")
    user = relationship("User", back_populates="expenses")

    @property
    def created_at_bogota(self) -> datetime:
        """Convierte la fecha UTC a hora de Bogotá."""
        if self.created_at.tzinfo is None:
            utc_dt = self.created_at.replace(tzinfo=timezone.utc)
        else:
            utc_dt = self.created_at
        return utc_dt.astimezone(BOGOTA_TZ)

    @property
    def formatted_date(self) -> str:
        """Fecha en formato DD/MM/YYYY."""
        return self.created_at_bogota.strftime("%d/%m/%Y")

    @property
    def formatted_time(self) -> str:
        """Hora en formato colombiano 12h ej. 02:30 PM."""
        return self.created_at_bogota.strftime("%I:%M %p")

    @property
    def formatted_datetime(self) -> str:
        """Fecha y hora completas ej. 01/11/2026 02:30 PM."""
        return self.created_at_bogota.strftime("%d/%m/%Y %I:%M %p")

    @property
    def formatted_amount(self) -> str:
        """Valor formateado en pesos colombianos."""
        return format_cop(self.amount)
