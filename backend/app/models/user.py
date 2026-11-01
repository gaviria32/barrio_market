from sqlalchemy import BigInteger, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True, nullable=False)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)

    # Relationships
    store = relationship("Store", back_populates="users")
    inventory_movements = relationship("InventoryMovement", back_populates="user")
    sales = relationship("Sale", back_populates="user")
    expenses = relationship("Expense", back_populates="user")
    cash_movements = relationship("CashMovement", back_populates="user")
    audit_logs = relationship("AuditLog", back_populates="user")
