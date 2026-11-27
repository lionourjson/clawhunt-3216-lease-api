"""租约及 CRM 适配桩实体。演示数据由测试 fixture 提供。"""
import uuid
from datetime import date

from sqlalchemy import Date, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import AuditMixin, Base


class TenantCompany(Base, AuditMixin):
    __tablename__ = "tenant_companies"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)


class Contract(Base, AuditMixin):
    __tablename__ = "contracts"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)


class Workstation(Base, AuditMixin):
    __tablename__ = "workstations"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="available")


class Lease(Base, AuditMixin):
    __tablename__ = "leases"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    contract_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)


class LeaseWorkstation(Base, AuditMixin):
    __tablename__ = "lease_workstations"
    __table_args__ = (UniqueConstraint("workstation_id", "lease_id", name="uq_lease_station_pair"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    lease_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leases.id", ondelete="CASCADE"), nullable=False)
    workstation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workstations.id"), nullable=False, index=True)


class OutboxEvent(Base, AuditMixin):
    __tablename__ = "outbox_events"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    aggregate_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    payload: Mapped[str] = mapped_column(String(4000), nullable=False)
