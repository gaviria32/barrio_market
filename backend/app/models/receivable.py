from datetime import datetime, timezone
import pytz
from sqlalchemy import CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin

BOGOTA_TZ = pytz.timezone("America/Bogota")


class Receivable(Base, TimestampMixin):
    """Registro de fiados (cuentas por cobrar de clientes)."""
    __tablename__ = "receivables"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    sale_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sales.id", ondelete="SET NULL"), nullable=True, index=True)
    customer_id: Mapped[int] = mapped_column(Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True)

    amount: Mapped[int] = mapped_column(Integer, nullable=False)  # COP (valor original del fiado)
    # pendiente, pagada, anulada
    status: Mapped[str] = mapped_column(String(50), default="pendiente", nullable=False)

    __table_args__ = (
        CheckConstraint("amount >= 0", name="chk_receivable_amount_non_negative"),
    )

    # Relationships
    sale = relationship("Sale", back_populates="receivable")
    customer = relationship("Customer", back_populates="receivables")
    payments = relationship("Payment", back_populates="receivable", cascade="all, delete-orphan", order_by="Payment.created_at.asc()")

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

    @property
    def paid_amount(self) -> int:
        """Suma de abonos si la relación payments está cargada."""
        if "payments" in self.__dict__ and self.payments:
            return sum(p.amount for p in self.payments)
        return 0

    @property
    def pending_balance(self) -> int:
        """Saldo pendiente calculado como: monto original - abonos."""
        return max(0, self.amount - self.paid_amount)
