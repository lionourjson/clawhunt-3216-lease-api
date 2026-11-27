"""租约创建 API。CRM 查询及事件 outbox 为本地适配桩。"""
import json
from datetime import date
from fastapi import Depends, FastAPI, Header, HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from app.db import get_db
from app.models.base import new_uuid
from app.models.lease import Contract, Lease, LeaseWorkstation, OutboxEvent, TenantCompany, Workstation
from app.schemas import LeaseCreate

app = FastAPI(title="会员空间平台租约 API", version="1.0.0")


def tenant_context(x_org_id: str = Header(..., min_length=1, max_length=64),
                   x_site_id: str = Header(default="default", max_length=64),
                   x_user_id: str = Header(..., min_length=1, max_length=64)):
    return x_org_id, x_site_id, x_user_id


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.post("/api/space/leases", status_code=201)
def create_lease(payload: LeaseCreate, context=Depends(tenant_context), db: Session = Depends(get_db)):
    org_id, site_id, user_id = context
    station_ids = sorted(payload.workstation_ids, key=str)
    # Transaction advisory locks serialize overlap checks across service workers.
    if db.bind.dialect.name == "postgresql":
        try:
            for station_id in station_ids:
                db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                           {"k": f"{org_id}:{site_id}:{station_id}"})
        except Exception as exc:
            db.rollback()
            raise HTTPException(status_code=503, detail="occupancy lock unavailable") from exc

    tenant = db.scalar(select(TenantCompany).where(TenantCompany.id == payload.tenant_id,
        TenantCompany.org_id == org_id, TenantCompany.site_id == site_id, TenantCompany.deleted_at.is_(None)))
    contract = db.scalar(select(Contract).where(Contract.id == payload.contract_id,
        Contract.org_id == org_id, Contract.site_id == site_id, Contract.deleted_at.is_(None)))
    if tenant is None:
        raise HTTPException(status_code=422, detail="tenant company not found")
    if contract is None or contract.tenant_id != tenant.id or contract.status not in {"signed", "signing"}:
        raise HTTPException(status_code=422, detail="contract must belong to tenant and be signed or signing")
    stations = db.scalars(select(Workstation).where(Workstation.id.in_(station_ids),
        Workstation.org_id == org_id, Workstation.site_id == site_id, Workstation.deleted_at.is_(None))).all()
    known = {s.id: s for s in stations}
    if len(known) != len(station_ids):
        raise HTTPException(status_code=422, detail="one or more workstations not found")

    conflicts = []
    for station_id in station_ids:
        station = known[station_id]
        linked = select(LeaseWorkstation.id).join(Lease, Lease.id == LeaseWorkstation.lease_id).where(
            LeaseWorkstation.workstation_id == station_id, Lease.org_id == org_id, Lease.site_id == site_id,
            Lease.deleted_at.is_(None))
        overlap = db.scalar(linked.where(Lease.start_date < payload.end_date,
            Lease.end_date > payload.start_date).limit(1))
        prior_lease = db.scalar(linked.limit(1))
        # A non-available station without lease records is an externally blocked station.
        if overlap or (station.status != "available" and prior_lease is None):
            conflicts.append(station_id)
    if conflicts:
        raise HTTPException(status_code=409, detail={"message": "workstation occupancy conflict",
            "conflict_workstation_ids": [str(x) for x in conflicts]})

    lease_id = new_uuid()
    future = payload.start_date > date.today()
    status = "reserved" if future else "active"
    lease = Lease(id=lease_id, tenant_id=tenant.id, contract_id=contract.id,
        start_date=payload.start_date, end_date=payload.end_date, status=status,
        org_id=org_id, site_id=site_id, created_by=user_id)
    db.add(lease)
    db.flush()
    for station in stations:
        db.add(LeaseWorkstation(id=new_uuid(), lease_id=lease_id, workstation_id=station.id,
            org_id=org_id, site_id=site_id, created_by=user_id))
        station.status = "reserved" if future else "occupied"
    event = {"lease_id": str(lease_id), "tenant_id": str(tenant.id),
             "workstation_ids": [str(x) for x in station_ids], "status": status}
    db.add(OutboxEvent(id=new_uuid(), event_type="space.lease_created", aggregate_id=lease_id,
        payload=json.dumps(event, separators=(",", ":")), org_id=org_id, site_id=site_id, created_by=user_id))
    db.flush()
    return {"id": str(lease_id), "tenant_id": str(tenant.id), "contract_id": str(contract.id),
            "workstation_ids": [str(x) for x in station_ids], "start_date": payload.start_date,
            "end_date": payload.end_date, "status": status}
