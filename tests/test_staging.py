"""Per-token staging: each stage() gets its own token, bound to the caller, with a TTL."""
import pytest
from fastapi.testclient import TestClient

from flexkit.api.routes import users as users_routes
from flexkit.contracts.base import ActionRequest
from flexkit.core.interfaces import StagingService
from flexkit.database.base import Base
from flexkit.database.session import ConnectionRegistry
from flexkit.repositories.user_repository import UserRepository
from tests.conftest import _bearer, _v1_app
from tests.test_api_routes import _shared_memory_factory

ALICE = "00000000-0000-0000-0000-00000000000a"
BOB = "00000000-0000-0000-0000-00000000000b"


class _UserStager(StagingService):
    def _stage_impl(self, uow, data: dict) -> dict:
        user = uow.repo(UserRepository).create(data)
        return {"user_id": user.id}


def _user(name: str) -> dict:
    return {"username": name, "email": f"{name}@ex.com", "password_hash": "h", "salt": "s"}


def _usernames(factory) -> set[str]:
    return {u.username for u in UserRepository(factory).list()}


@pytest.fixture
def factory():
    f = _shared_memory_factory()
    f.create_tables(Base)
    yield f
    f.dispose()


def _stage(service, name, caller):
    result = service.execute(ActionRequest(action="stage", data={**_user(name), "_caller_id": caller}))
    assert result.success, result.error
    return result.data["token"]


class _FakeUoW:
    """Records outcome. Concurrent staging needs one DB connection per UoW, which the
    shared-connection in-memory SQLite used by tests cannot give — so fake it here."""

    def __init__(self):
        self.state = "open"

    def stage(self):
        return {"new": [], "modified": [], "deleted": []}

    def commit(self):
        self.state = "committed"

    def rollback(self):
        self.state = "rolled_back"

    def close(self):
        pass


class _FakeFactory:
    def __init__(self):
        self.uows: list[_FakeUoW] = []

    def unit_of_work(self):
        self.uows.append(_FakeUoW())
        return self.uows[-1]


class _NoopStager(StagingService):
    def _stage_impl(self, uow, data: dict) -> dict:
        return {}


def test_two_users_stage_independently():
    factory = _FakeFactory()
    service = _NoopStager(factory)
    alice_token = _stage(service, "alice", ALICE)
    bob_token = _stage(service, "bob", BOB)
    assert alice_token != bob_token
    alice_uow, bob_uow = factory.uows
    assert alice_uow.state == bob_uow.state == "open"  # Bob's stage did not clobber Alice's

    assert service.execute(ActionRequest(action="cancel", data={"token": bob_token, "_caller_id": BOB})).success
    assert service.execute(ActionRequest(action="confirm", data={"token": alice_token, "_caller_id": ALICE})).success
    assert (alice_uow.state, bob_uow.state) == ("committed", "rolled_back")


def test_confirm_requires_token():
    factory = _FakeFactory()
    service = _NoopStager(factory)
    _stage(service, "alice", ALICE)
    result = service.execute(ActionRequest(action="confirm", data={"_caller_id": ALICE}))
    assert not result.success
    assert "token" in result.error.lower()
    assert factory.uows[0].state == "open"


def test_other_user_cannot_confirm_my_token(factory):
    service = _UserStager(factory)
    token = _stage(service, "alice", ALICE)
    for action in ("confirm", "cancel"):
        result = service.execute(ActionRequest(action=action, data={"token": token, "_caller_id": BOB}))
        assert not result.success
        assert "another caller" in result.error
    # The rightful owner can still confirm afterwards.
    assert service.execute(ActionRequest(action="confirm", data={"token": token, "_caller_id": ALICE})).success
    assert _usernames(factory) == {"alice"}


def test_stage_token_expires(factory):
    now = [1000.0]
    service = _UserStager(factory, ttl_seconds=300, clock=lambda: now[0])
    token = _stage(service, "alice", ALICE)
    now[0] += 301
    result = service.execute(ActionRequest(action="confirm", data={"token": token, "_caller_id": ALICE}))
    assert not result.success
    assert "expired" in result.error
    assert _usernames(factory) == set()


def test_stage_sweeps_expired_entries():
    """Abandoned stages are released by the next stage(), not only by confirm/cancel."""
    now = [1000.0]
    factory = _FakeFactory()
    service = _NoopStager(factory, ttl_seconds=300, clock=lambda: now[0])
    _stage(service, "alice", ALICE)
    now[0] += 301
    _stage(service, "bob", BOB)
    abandoned, fresh = factory.uows
    assert (abandoned.state, fresh.state) == ("rolled_back", "open")
    assert len(service._pending) == 1


def test_route_binds_token_to_caller_not_body(factory, monkeypatch):
    """A client-supplied _caller_id is ignored; the JWT subject owns the token."""
    monkeypatch.setattr(ConnectionRegistry, "_factories", {"postgres": factory})
    monkeypatch.setattr(users_routes, "_service_cache", {})
    app = _v1_app(users_routes.router)
    alice = TestClient(app, headers=_bearer(ALICE, ["admin"]))
    bob = TestClient(app, headers=_bearer(BOB, ["admin"]))

    resp = alice.post("/v1/users/with-roles/stage", json={
        "username": "carol", "email": "carol@ex.com", "password": "stagedpass1", "role_ids": [], "_caller_id": BOB,
    })
    assert resp.status_code == 200
    token = resp.json()["token"]

    denied = bob.post("/v1/users/with-roles/confirm", json={"token": token, "_caller_id": ALICE})
    assert denied.status_code == 403
    assert "another caller" in denied.json()["detail"]
    assert alice.post("/v1/users/with-roles/confirm", json={"token": token}).status_code == 200


@pytest.mark.parametrize("path", ["/v1/users/bulk-delete/request", "/v1/users/bulk-delete/approve"])
def test_bulk_delete_routes_removed(path):
    client = TestClient(_v1_app(users_routes.router), headers=_bearer(ALICE, ["admin"]))
    assert client.post(path, json={}).status_code == 404



@pytest.mark.parametrize("second", ["confirm", "cancel"])
def test_concurrent_claims_of_one_token_finish_it_once(second):
    """Two threads race on one token: one claim wins, the other fails cleanly (no KeyError)."""
    import threading

    gate = threading.Barrier(2, timeout=5)
    armed = [False]

    def clock():
        if armed[0]:
            gate.wait()  # both calls are inside confirm/cancel before either claims
        return 0.0

    factory = _FakeFactory()
    service = _NoopStager(factory, clock=clock)
    token = _stage(service, "alice", ALICE)
    uow = factory.uows[0]
    calls = []
    uow.commit = lambda: calls.append("commit")
    uow.rollback = lambda: calls.append("rollback")
    import time

    class _SlowGet(dict):
        def get(self, *a):  # widen the check-then-pop window so the threads overlap
            value = super().get(*a)
            time.sleep(0.05)
            return value

    service._pending = _SlowGet(service._pending)
    armed[0] = True

    results = []

    def run(action):
        results.append((action, service.execute(
            ActionRequest(action=action, data={"token": token, "_caller_id": ALICE}))))

    threads = [threading.Thread(target=run, args=(a,)) for a in ("confirm", second)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(calls) == 1  # finished exactly once
    for _, r in results:
        assert "KeyError" not in (r.error or "")
    if second == "confirm":
        assert calls == ["commit"]
        assert sorted(r.success for _, r in results) == [False, True]
        assert "Nothing to confirm" in next(r.error for _, r in results if not r.success)
    else:
        # cancel never fails; confirm fails cleanly only if cancel claimed first
        for action, r in results:
            assert r.success or (action == "confirm" and calls == ["rollback"]
                                 and "Nothing to confirm" in r.error)


def test_route_unknown_token_is_404(factory, monkeypatch):
    monkeypatch.setattr(ConnectionRegistry, "_factories", {"postgres": factory})
    monkeypatch.setattr(users_routes, "_service_cache", {})
    alice = TestClient(_v1_app(users_routes.router), headers=_bearer(ALICE, ["admin"]))
    assert alice.post("/v1/users/with-roles/confirm", json={"token": "nope"}).status_code == 404


def test_staging_ttl_is_short_on_sqlite(factory):
    # SQLite allows one writer: a long-lived stage would lock out logins.
    assert _NoopStager(factory)._ttl == 30
    assert _NoopStager(_FakeFactory())._ttl == 300  # non-sqlite default


def test_abandoned_stage_is_released_without_another_call():
    # Nobody calls stage/confirm again: the lock must still be freed on its own.
    import time as _t
    factory = _FakeFactory()
    service = _NoopStager(factory, ttl_seconds=0.05)
    _stage(service, "ghost", "alice")
    deadline = _t.monotonic() + 5
    while factory.uows[0].state != "rolled_back" and _t.monotonic() < deadline:
        _t.sleep(0.05)
    assert factory.uows[0].state == "rolled_back"


def test_stage_refused_when_pending_cap_reached():
    factory = _FakeFactory()
    service = _NoopStager(factory, max_pending=2)
    t1, _ = _stage(service, "a", ALICE), _stage(service, "b", ALICE)
    result = service.execute(ActionRequest(action="stage", data={"_caller_id": ALICE}))
    assert not result.success and "Too many pending" in result.error
    assert len(factory.uows) == 2  # refused before opening a transaction
    assert service.execute(ActionRequest(action="confirm", data={"token": t1, "_caller_id": ALICE})).success


def test_expired_stage_frees_slot_for_cap():
    now = [1000.0]
    service = _NoopStager(_FakeFactory(), ttl_seconds=30, clock=lambda: now[0], max_pending=1)
    _stage(service, "a", ALICE)
    now[0] += 31
    _stage(service, "b", ALICE)  # the expired entry is swept before the cap check
