from datetime import datetime, timezone
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.admin_round_configs import router
from app.auth.dependencies import get_current_admin
from app.config import Settings
from app.db.models import Domain, Round, Subdomain
from app.db.repository import DomainsRepository, RoundsRepository
from app.dependencies import get_database, get_runtime_settings
from test_repositories import MemoryDatabase


def setup_client():
    db = MemoryDatabase()
    now = datetime.now(timezone.utc)
    domains = DomainsRepository(db)
    domains.create_domain(Domain(code='TECH', name='Tech', created_at=now, last_modified_at=now))
    domains.create_subdomain(Subdomain(domain_code='TECH', code='WEB', name='Web', created_at=now, last_modified_at=now))
    RoundsRepository(db).create_round(Round(cycle=2027, number=1, created_at=now, last_modified_at=now))
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_database] = lambda: db
    app.dependency_overrides[get_runtime_settings] = lambda: Settings(_env_file=None, current_cycle=2027)
    app.dependency_overrides[get_current_admin] = lambda: object()  # regular admin
    return TestClient(app), db


def test_create_edit_conflicts_and_round_lifecycle():
    client, db = setup_client()
    url = '/admin/round/1/configurations/WEB'
    payload = {'mcq_count': 3, 'subjective_count': 2}
    assert client.post(url, json={'mcq_count': -1, 'subjective_count': 0}).status_code == 422
    assert client.post('/admin/round/1/configurations/UNKNOWN', json=payload).status_code == 404
    created = client.post(url, json=payload)
    assert created.status_code == 201, created.text
    assert client.post(url, json=payload).status_code == 409
    assert len(client.get('/admin/round/1/configurations').json()) == 1
    version = created.json()['last_modified_at']
    updated = client.put(url, json={**payload, 'mcq_count': 4, 'last_modified_at': version})
    assert updated.status_code == 200, updated.text
    assert client.put(url, json={**payload, 'last_modified_at': version}).status_code == 409
    assert client.put(url, json=payload).status_code == 409
    round_ = RoundsRepository(db).get_round(2027, 1)
    round_.status = 'active'
    RoundsRepository(db).update_round(round_)
    assert client.put(url, json={**payload, 'last_modified_at': updated.json()['last_modified_at']}).status_code == 409
    assert client.request('DELETE', url, json={'last_modified_at': updated.json()['last_modified_at']}).status_code == 409


def test_transaction_conflict_does_not_save():
    client, db = setup_client()
    from app.db import ConditionFailedError
    with patch.object(db, 'transact_write', side_effect=ConditionFailedError('conflict')):
        result = client.post('/admin/round/1/configurations/WEB', json={'mcq_count': 1, 'subjective_count': 0})
    assert result.status_code == 409
    assert client.get('/admin/round/1/configurations').json() == []
