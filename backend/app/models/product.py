from datetime import datetime
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin, utc_now


class Product(Base, TimestampMixin):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)

    name: Mapped[str] = mapped_column(String(150), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    presentation: Mapped[str] = mapped_column(String(80), nullable=False)  # ej. "1 kg", "500 ml", "Unidad"

    cost: Mapped[int] = mapped_column(Integer, default=0, nullable=False)   # COP sin decimales
    price: Mapped[int] = mapped_column(Integer, nullable=False)             # COP sin decimales

    current_stock: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    min_stock: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint("current_stock >= 0", name="chk_product_stock_non_negative"),
        CheckConstraint("price >= 0", name="chk_product_price_non_negative"),
        CheckConstraint("cost >= 0", name="chk_product_cost_non_negative"),
        Index(
            "uq_products_active_store_name_pres",
            "store_id",
            func.lower(name),
            func.lower(presentation),
            unique=True,
            postgresql_where=(is_active == True),
        ),
    )

    # Relationships
    store = relationship("Store", back_populates="products")
    movements = relationship("InventoryMovement", back_populates="product", cascade="all, delete-orphan")
    sale_items = relationship("SaleItem", back_populates="product")

    @property
    def stock_status(self) -> str:
        """Calcula el estado del producto: Agotado (0), Bajo (<= min_stock), Normal (> min_stock)."""
        if self.current_stock == 0:
            return "Agotado"
        if self.current_stock <= self.min_stock:
            return "Bajo"
        return "Normal"

    @property
    def status(self) -> str:
        """Alias en minúsculas ('agotado', 'bajo', 'normal') para la API / Mini App."""
        return self.stock_status.lower()

    @property
    def display_status(self) -> str:
        """Alias para el estado legible."""
        return self.stock_status

    @property
    def status_label(self) -> str:
        """Etiqueta visual corta para menús y listas."""
        status = self.stock_status
        if status == "Agotado":
            return "🔴 Agotado"
        if status == "Bajo":
            return "🟡 Stock bajo"
        return "🟢 Normal"
