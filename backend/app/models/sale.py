from datetime import datetime, timezone
import pytz
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin

BOGOTA_TZ = pytz.timezone("America/Bogota")


class Sale(Base, TimestampMixin):
    __tablename__ = "sales"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    consecutive_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    total: Mapped[int] = mapped_column(Integer, nullable=False)  # COP sin decimales
    # confirmada, anulada
    status: Mapped[str] = mapped_column(String(50), default="confirmada", nullable=False)
    # efectivo, transferencia, credito
    payment_method: Mapped[str] = mapped_column(String(50), nullable=False)

    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("total >= 0", name="chk_sale_total_non_negative"),
        UniqueConstraint("store_id", "consecutive_number", name="uq_sales_store_consecutive"),
    )

    # Relationships
    store = relationship("Store", back_populates="sales")
    user = relationship("User", back_populates="sales")
    items = relationship("SaleItem", back_populates="sale", cascade="all, delete-orphan")
    receivable = relationship("Receivable", back_populates="sale", uselist=False)

    @property
    def invoice_code(self) -> str:
        """Retorna el código de venta formateado ej. #001, #042."""
        return f"#{self.consecutive_number:03d}"

    @property
    def created_at_bogota(self) -> datetime:
        """Convierte la fecha UTC a hora de Bogotá."""
        if self.created_at.tzinfo is None:
            utc_dt = self.created_at.replace(tzinfo=timezone.utc)
        else:
            utc_dt = self.created_at
        return utc_dt.astimezone(BOGOTA_TZ)

    @property
    def formatted_time(self) -> str:
        """Hora de venta en formato colombiano ej. 02:45 PM."""
        return self.created_at_bogota.strftime("%I:%M %p")

    @property
    def formatted_datetime(self) -> str:
        """Fecha y hora en formato colombiano ej. 01/11/2026 02:45 PM."""
        return self.created_at_bogota.strftime("%d/%m/%Y %I:%M %p")


class SaleItem(Base):
    __tablename__ = "sale_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sale_id: Mapped[int] = mapped_column(Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id: Mapped[int] = mapped_column(Integer, ForeignKey("products.id"), nullable=False, index=True)

    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[int] = mapped_column(Integer, nullable=False)  # COP precio aplicado al momento de vender
    subtotal: Mapped[int] = mapped_column(Integer, nullable=False)    # COP

    __table_args__ = (
        CheckConstraint("quantity > 0", name="chk_sale_item_quantity_positive"),
        CheckConstraint("unit_price >= 0", name="chk_sale_item_price_non_negative"),
        CheckConstraint("subtotal >= 0", name="chk_sale_item_subtotal_non_negative"),
    )

    # Relationships
    sale = relationship("Sale", back_populates="items")
    product = relationship("Product", back_populates="sale_items")
