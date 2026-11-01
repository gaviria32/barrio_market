from datetime import datetime, timezone
import pytz
from sqlalchemy import CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin

BOGOTA_TZ = pytz.timezone("America/Bogota")


class Payment(Base, TimestampMixin):
    """Abonos de clientes a sus deudas (fiados)."""
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    receivable_id: Mapped[int] = mapped_column(Integer, ForeignKey("receivables.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    amount: Mapped[int] = mapped_column(Integer, nullable=False)  # COP
    payment_method: Mapped[str] = mapped_column(String(50), nullable=False)  # efectivo, transferencia
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)

    __table_args__ = (
        CheckConstraint("amount > 0", name="chk_payment_amount_positive"),
    )

    # Relationships
    receivable = relationship("Receivable", back_populates="payments")
    customer = relationship("Customer", back_populates="payments")
    user = relationship("User")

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
        """Fecha y hora en formato colombiano ej. 01/11/2026 02:45 PM."""
        return self.created_at_bogota.strftime("%d/%m/%Y %I:%M %p")
