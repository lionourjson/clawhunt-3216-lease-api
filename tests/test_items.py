"""租约创建 API 单元及集成测试。"""
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor
from app.models.lease import Lease, LeaseWorkstation, OutboxEvent, Workstation
from sqlalchemy import select, func

def body(seed, stations=None, start=None, end=None):
    return {"tenant_id": str(seed["tenant"]), "contract_id": str(seed["contract"]),
            "workstation_ids": [str(x) for x in (stations or seed["stations"][:1])],
            "start_date": (start or date.today()).isoformat(),
            "end_date": (end or date.today() + timedelta(days=30)).isoformat()}


def test_success_updates_station_and_emits_event(client, database, seed, headers):
    result = client.post("/api/space/leases", json=body(seed), headers=headers)
    assert result.status_code == 201, result.text
    with database() as db:
        assert db.scalar(select(Workstation.status).where(Workstation.id == seed["stations"][0])) == "occupied"
        assert db.scalar(select(func.count()).select_from(OutboxEvent).where(OutboxEvent.event_type == "space.lease_created")) == 1


def test_future_start_reserves_station(client, database, seed, headers):
    start = date.today() + timedelta(days=2)
    result = client.post("/api/space/leases", json=body(seed, start=start), headers=headers)
    assert result.status_code == 201 and result.json()["status"] == "reserved"
    with database() as db:
        assert db.scalar(select(Workstation.status).where(Workstation.id == seed["stations"][0])) == "reserved"


def test_conflict_returns_station_list_and_no_event(client, database, seed, headers):
    stations = seed["stations"]
    assert client.post("/api/space/leases", json=body(seed, stations), headers=headers).status_code == 201
    result = client.post("/api/space/leases", json=body(seed, stations), headers=headers)
    assert result.status_code == 409
    assert result.json()["detail"]["conflict_workstation_ids"] == sorted(map(str, stations))
    with database() as db:
        assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 1


def test_non_available_station_without_lease_is_conflict(client, database, seed, headers):
    station_id = seed["stations"][0]
    with database.begin() as db:
        db.get(Workstation, station_id).status = "maintenance"
    result = client.post("/api/space/leases", json=body(seed, [station_id]), headers=headers)
    assert result.status_code == 409
    assert result.json()["detail"]["conflict_workstation_ids"] == [str(station_id)]
    with database() as db:
        assert db.scalar(select(func.count()).select_from(Lease)) == 0
        assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 0


def test_future_reservation_blocks_overlapping_lease(client, seed, headers):
    station = seed["stations"][0]
    start = date.today() + timedelta(days=20)
    end = start + timedelta(days=10)
    reserved = client.post("/api/space/leases", json=body(seed, [station], start, end), headers=headers)
    conflict = client.post("/api/space/leases", json=body(seed, [station], start + timedelta(days=1), end + timedelta(days=1)), headers=headers)
    assert reserved.status_code == 201 and reserved.json()["status"] == "reserved"
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["conflict_workstation_ids"] == [str(station)]


def test_parallel_requests_return_valid_api_outcomes(client, seed, headers):
    # SQLite does not implement PostgreSQL advisory locks; production-equivalent
    # winner assertion lives in test_postgres_concurrent_requests_have_one_winner.
    payload = body(seed, [seed["stations"][0]])
    def request():
        return client.post("/api/space/leases", json=payload, headers=headers).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: request(), range(2)))
    assert all(status in {201, 409} for status in statuses)


def test_postgres_concurrent_requests_have_one_winner():
    import os
    import uuid
    import pytest
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text as sql_text
    from sqlalchemy.orm import sessionmaker
    from app.db import get_db
    from app.main import app
    from app.models.base import Base
    from app.models.lease import Contract, TenantCompany, Workstation

    database_url = os.environ.get("APP_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("APP_TEST_DATABASE_URL is not configured")
    schema = "lease_test_" + uuid.uuid4().hex
    admin = create_engine(database_url)
    with admin.begin() as connection:
        connection.execute(sql_text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(database_url, pool_size=5, max_overflow=5)
    from sqlalchemy import event
    @event.listens_for(engine, "connect")
    def set_search_path(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute(f'SET search_path TO "{schema}"')
        cursor.close()
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, expire_on_commit=False)
    tenant_id, contract_id, station_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with maker.begin() as db:
        db.add(TenantCompany(id=tenant_id, name="虚构测试企业", org_id="org-pg-test", site_id="site-pg-test"))
        db.add(Contract(id=contract_id, tenant_id=tenant_id, status="signed", org_id="org-pg-test", site_id="site-pg-test"))
        db.add(Workstation(id=station_id, status="available", org_id="org-pg-test", site_id="site-pg-test"))
    def get_test_db():
        db = maker()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
    app.dependency_overrides[get_db] = get_test_db
    payload = {"tenant_id": str(tenant_id), "contract_id": str(contract_id),
               "workstation_ids": [str(station_id)], "start_date": date.today().isoformat(),
               "end_date": (date.today() + timedelta(days=30)).isoformat()}
    headers = {"X-Org-Id": "org-pg-test", "X-Site-Id": "site-pg-test", "X-User-Id": "fake-user-pg"}
    try:
        with TestClient(app) as pg_client:
            def request():
                response = pg_client.post("/api/space/leases", json=payload, headers=headers)
                return response.status_code, response.json()
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: request(), range(2)))
        winners = [body for status, body in results if status == 201]
        conflicts = [body for status, body in results if status == 409]
        assert len(winners) == len(conflicts) == 1
        assert conflicts[0]["detail"]["conflict_workstation_ids"] == [str(station_id)]
        with maker() as db:
            assert db.scalar(select(func.count()).select_from(Lease)) == 1
            assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 1
            assert db.scalar(select(Workstation.status).where(Workstation.id == station_id)) == "occupied"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(sql_text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def test_missing_tenant_and_contract_rejected(client, seed, headers):
    import uuid
    missing_tenant = body(seed); missing_tenant["tenant_id"] = str(uuid.uuid4())
    missing_contract = body(seed); missing_contract["contract_id"] = str(uuid.uuid4())
    assert client.post("/api/space/leases", json=missing_tenant, headers=headers).status_code == 422
    assert client.post("/api/space/leases", json=missing_contract, headers=headers).status_code == 422


def test_contract_wrong_tenant_rejected(client, database, seed, headers):
    import uuid
    other = uuid.uuid4()
    with database.begin() as db:
        from app.models.lease import TenantCompany
        db.add(TenantCompany(id=other, name="虚构企业乙", org_id=seed["org"], site_id=seed["site"]))
    data = body(seed); data["tenant_id"] = str(other)
    assert client.post("/api/space/leases", json=data, headers=headers).status_code == 422


def test_empty_station_list_rejected_and_duplicates_deduplicated(client, database, seed, headers):
    empty = body(seed); empty["workstation_ids"] = []
    duplicate = body(seed, [seed["stations"][0]] * 101)
    assert client.post("/api/space/leases", json=empty, headers=headers).status_code == 422
    result = client.post("/api/space/leases", json=duplicate, headers=headers)
    assert result.status_code == 201, result.text
    assert result.json()["workstation_ids"] == [str(seed["stations"][0])]
    with database() as db:
        assert db.scalar(select(func.count()).select_from(LeaseWorkstation)) == 1


def test_invalid_period_and_bad_uuid_rejected(client, seed, headers):
    bad_period = body(seed); bad_period["end_date"] = bad_period["start_date"]
    bad_id = body(seed); bad_id["tenant_id"] = "not-a-uuid"
    assert client.post("/api/space/leases", json=bad_period, headers=headers).status_code == 422
    assert client.post("/api/space/leases", json=bad_id, headers=headers).status_code == 422


def test_unknown_station_rejected_without_event(client, database, seed, headers):
    import uuid
    result = client.post("/api/space/leases", json=body(seed, [uuid.uuid4()]), headers=headers)
    assert result.status_code == 422
    with database() as db:
        assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 0


def test_adjacent_rental_periods_do_not_conflict(client, seed, headers):
    station = seed["stations"][0]
    first_end = date.today() + timedelta(days=10)
    first = client.post("/api/space/leases", json=body(seed, [station], date.today(), first_end), headers=headers)
    second = client.post("/api/space/leases", json=body(seed, [station], first_end, first_end + timedelta(days=7)), headers=headers)
    assert first.status_code == second.status_code == 201


def test_contract_signing_status_allowed_and_invalid_status_rejected(client, database, seed, headers):
    from app.models.lease import Contract
    with database.begin() as db:
        contract = db.get(Contract, seed["contract"])
        contract.status = "signing"
    assert client.post("/api/space/leases", json=body(seed), headers=headers).status_code == 201

    # A separate seeded DB fixture isolates this rejected-state assertion.
    with database.begin() as db:
        contract = db.get(Contract, seed["contract"])
        contract.status = "draft"
    data = body(seed, [seed["stations"][1]])
    assert client.post("/api/space/leases", json=data, headers=headers).status_code == 422


def test_station_list_limits_and_missing_identity_headers(client, database, seed, headers):
    import uuid
    data = body(seed)
    data["workstation_ids"] = [str(uuid.uuid4()) for _ in range(101)]
    assert client.post("/api/space/leases", json=data, headers=headers).status_code == 422
    assert client.post("/api/space/leases", json=body(seed), headers={"X-Org-Id": seed["org"]}).status_code == 422

    additional_ids = [uuid.uuid4() for _ in range(98)]
    with database.begin() as db:
        for station_id in additional_ids:
            db.add(Workstation(id=station_id, status="available", org_id=seed["org"], site_id=seed["site"]))
    maximum = body(seed)
    maximum["workstation_ids"] = [str(seed["stations"][0]), str(seed["stations"][1]),
                                  *map(str, additional_ids)]
    assert len(maximum["workstation_ids"]) == 100
    assert client.post("/api/space/leases", json=maximum, headers=headers).status_code == 201


def test_failed_event_flush_rolls_back_lease_and_station(client, database, seed, headers, monkeypatch):
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import Session as SQLSession
    from app.main import app

    original_flush = SQLSession.flush
    def fail_when_event_is_added(self, objects=None):
        if any(isinstance(item, OutboxEvent) for item in self.new):
            raise RuntimeError("simulated event outbox write failure")
        return original_flush(self, objects)
    monkeypatch.setattr(SQLSession, "flush", fail_when_event_is_added)

    with TestClient(app, raise_server_exceptions=False) as safe_client:
        result = safe_client.post("/api/space/leases", json=body(seed), headers=headers)
    assert result.status_code == 500
    with database() as db:
        assert db.scalar(select(func.count()).select_from(Lease)) == 0
        assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 0
        assert db.scalar(select(Workstation.status).where(Workstation.id == seed["stations"][0])) == "available"


def test_integrity_error_details_are_not_exposed(client, seed, headers, monkeypatch):
    from fastapi.testclient import TestClient
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import Session as SQLSession
    from app.main import app

    original_flush = SQLSession.flush
    def fail_when_event_is_added(self, objects=None):
        if any(isinstance(item, OutboxEvent) for item in self.new):
            raise IntegrityError("INSERT INTO private_schema.secret_table", {},
                                 Exception("sensitive database detail"))
        return original_flush(self, objects)
    monkeypatch.setattr(SQLSession, "flush", fail_when_event_is_added)

    with TestClient(app, raise_server_exceptions=False) as safe_client:
        result = safe_client.post("/api/space/leases", json=body(seed), headers=headers)
    assert result.status_code == 500
    assert result.text == "Internal Server Error"
    assert "private_schema" not in result.text
    assert "sensitive database detail" not in result.text


def test_foreign_org_or_site_records_are_not_visible(client, database, seed, headers):
    import uuid
    from app.models.lease import Contract, TenantCompany

    foreign_tenant_id, foreign_contract_id, foreign_station_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with database.begin() as db:
        db.add(TenantCompany(id=foreign_tenant_id, name="虚构隔离企业",
            org_id=seed["org"] + "-other", site_id=seed["site"]))
        db.add(Contract(id=foreign_contract_id, tenant_id=seed["tenant"], status="signed",
            org_id=seed["org"], site_id=seed["site"] + "-other"))
        db.add(Workstation(id=foreign_station_id, status="available",
            org_id=seed["org"] + "-other", site_id=seed["site"]))

    foreign_tenant = body(seed)
    foreign_tenant["tenant_id"] = str(foreign_tenant_id)
    foreign_contract = body(seed)
    foreign_contract["contract_id"] = str(foreign_contract_id)
    foreign_station = body(seed, [foreign_station_id])

    assert client.post("/api/space/leases", json=foreign_tenant, headers=headers).status_code == 422
    assert client.post("/api/space/leases", json=foreign_contract, headers=headers).status_code == 422
    assert client.post("/api/space/leases", json=foreign_station, headers=headers).status_code == 422
    with database() as db:
        assert db.scalar(select(func.count()).select_from(Lease)) == 0
        assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 0
