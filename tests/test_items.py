"""租约创建 API 单元及集成测试。"""
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor
from app.models.lease import Lease, LeaseWorkstation, OutboxEvent, Workstation
from sqlalchemy import select, func

_guard = Lock()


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
    station = seed["stations"][0]
    assert client.post("/api/space/leases", json=body(seed, [station]), headers=headers).status_code == 201
    result = client.post("/api/space/leases", json=body(seed, [station]), headers=headers)
    assert result.status_code == 409
    assert result.json()["detail"]["conflict_workstation_ids"] == [str(station)]
    with database() as db:
        assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 1


def test_two_parallel_requests_have_one_winner(client, seed, headers):
    payload = body(seed, [seed["stations"][0]])
    def request():
        return client.post("/api/space/leases", json=payload, headers=headers).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: request(), range(2)))
    assert sorted(statuses) == [201, 409]


def test_missing_tenant_rejected(client, seed, headers):
    data = body(seed); data["tenant_id"] = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    assert client.post("/api/space/leases", json=data, headers=headers).status_code == 422


def test_contract_wrong_tenant_rejected(client, database, seed, headers):
    import uuid
    other = uuid.uuid4()
    with database.begin() as db:
        from app.models.lease import TenantCompany
        db.add(TenantCompany(id=other, name="虚构企业乙", org_id=seed["org"], site_id=seed["site"]))
    data = body(seed); data["tenant_id"] = str(other)
    assert client.post("/api/space/leases", json=data, headers=headers).status_code == 422


def test_empty_and_duplicate_station_list_rejected(client, seed, headers):
    empty = body(seed); empty["workstation_ids"] = []
    duplicate = body(seed, [seed["stations"][0], seed["stations"][0]])
    assert client.post("/api/space/leases", json=empty, headers=headers).status_code == 422
    assert client.post("/api/space/leases", json=duplicate, headers=headers).status_code == 422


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
