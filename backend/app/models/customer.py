from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin


class Customer(Base, TimestampMixin):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)

    name: Mapped[str] = mapped_column(String(150), nullable=False)
    document_id: Mapped[str | None] = mapped_column(String(50), nullable=True)  # Cédula de ciudadanía (C.C.) opcional
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)

    __table_args__ = (
        Index(
            "uq_customers_active_store_doc",
            "store_id",
            "document_id",
            unique=True,
            postgresql_where=text("is_active = true AND document_id IS NOT NULL"),
        ),
        Index("ix_customers_active", "store_id", "is_active"),
    )

    # Relationships
    store = relationship("Store", back_populates="customers")
    receivables = relationship("Receivable", back_populates="customer", cascade="all, delete-orphan")
    payments = relationship("Payment", back_populates="customer", cascade="all, delete-orphan")

    @property
    def pending_debt(self) -> int:
        """Calcula el saldo pendiente si receivables y sus payments están cargados."""
        if "receivables" in self.__dict__ and self.receivables:
            return sum(r.pending_balance for r in self.receivables if r.status != "anulada")
        return 0

    @property
    def display_name(self) -> str:
        """Nombre formateado con C.C. si existe."""
        if self.document_id:
            return f"{self.name} (C.C. {self.document_id})"
        return self.name
