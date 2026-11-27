"""SQLite-backed isolated adapter fixtures for fast API and rollback coverage."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from app.db import get_db
from app.main import app
from app.models.base import Base
from app.models.lease import Contract, Lease, LeaseWorkstation, OutboxEvent, TenantCompany, Workstation


@pytest.fixture()
def database(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, expire_on_commit=False)
    yield maker
    engine.dispose()


@pytest.fixture()
def client(database):
    def get_test_db():
        session = database()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
    app.dependency_overrides[get_db] = get_test_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def seed(database):
    import uuid
    org, site = "org-test", "site-test"
    tenant_id, contract_id, station_ids = uuid.uuid4(), uuid.uuid4(), [uuid.uuid4(), uuid.uuid4()]
    with database.begin() as session:
        session.add(TenantCompany(id=tenant_id, name="虚构企业甲", org_id=org, site_id=site))
        session.add(Contract(id=contract_id, tenant_id=tenant_id, status="signed", org_id=org, site_id=site))
        for station_id in station_ids:
            session.add(Workstation(id=station_id, status="available", org_id=org, site_id=site))
    return {"org": org, "site": site, "tenant": tenant_id, "contract": contract_id, "stations": station_ids}


@pytest.fixture()
def headers(seed):
    return {"X-Org-Id": seed["org"], "X-Site-Id": seed["site"], "X-User-Id": "fake-user-1"}
