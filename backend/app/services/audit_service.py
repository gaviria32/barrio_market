from sqlalchemy.ext.asyncio import AsyncSession
from app.models.audit import AuditLog


async def record_audit_log(
    session: AsyncSession,
    store_id: int,
    user_id: int,
    operation: str,
    changes: str | None = None,
) -> AuditLog:
    """Registra una entrada en la pista de auditoría."""
    log_entry = AuditLog(
        store_id=store_id,
        user_id=user_id,
        operation=operation,
        changes=changes,
    )
    session.add(log_entry)
    return log_entry
