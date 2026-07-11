import pytest
from fastapi import HTTPException

from flexkit.auth.caller import Caller, GuestCaller


# ── Caller: properties ──────────────────────────────────────────────────────

def test_caller_id():
    c = Caller({"id": "abc-123", "roles": [], "is_superuser": False})
    assert c.id == "abc-123"


def test_caller_roles():
    c = Caller({"id": "u1", "roles": ["admin", "editor"], "is_superuser": False})
    assert c.roles == ["admin", "editor"]


def test_caller_roles_defaults_to_empty():
    c = Caller({"id": "u1"})
    assert c.roles == []


def test_caller_is_superuser_true():
    c = Caller({"id": "u1", "is_superuser": True})
    assert c.is_superuser is True


def test_caller_is_superuser_defaults_false():
    c = Caller({"id": "u1"})
    assert c.is_superuser is False


def test_caller_is_guest_false():
    c = Caller({"id": "u1"})
    assert c.is_guest is False


def test_caller_jti():
    c = Caller({"id": "u1", "jti": "token-42"})
    assert c.jti == "token-42"


def test_caller_jti_none_when_absent():
    c = Caller({"id": "u1"})
    assert c.jti is None


# ── Caller: has_role ────────────────────────────────────────────────────────

def test_has_role_returns_true_when_present():
    c = Caller({"id": "u1", "roles": ["admin"]})
    assert c.has_role("admin") is True


def test_has_role_returns_false_when_absent():
    c = Caller({"id": "u1", "roles": ["editor"]})
    assert c.has_role("admin") is False


def test_has_role_matches_any_of_multiple():
    c = Caller({"id": "u1", "roles": ["editor"]})
    assert c.has_role("admin", "editor") is True


def test_has_role_empty_roles():
    c = Caller({"id": "u1", "roles": []})
    assert c.has_role("admin") is False


# ── Caller: require ─────────────────────────────────────────────────────────

def test_require_passes_with_matching_role():
    c = Caller({"id": "u1", "roles": ["admin"]})
    c.require("admin")  # no exception


def test_require_passes_for_superuser_without_role():
    c = Caller({"id": "u1", "roles": [], "is_superuser": True})
    c.require("admin")  # superuser always passes


def test_require_raises_403_when_role_missing():
    c = Caller({"id": "u1", "roles": ["editor"]})
    with pytest.raises(HTTPException) as exc_info:
        c.require("admin")
    assert exc_info.value.status_code == 403


def test_require_raises_403_with_role_list_in_detail():
    c = Caller({"id": "u1", "roles": []})
    with pytest.raises(HTTPException) as exc_info:
        c.require("admin", "superadmin")
    assert "admin" in exc_info.value.detail


def test_require_passes_with_any_matching_role():
    c = Caller({"id": "u1", "roles": ["superadmin"]})
    c.require("admin", "superadmin")  # no exception


# ── Caller: guard ───────────────────────────────────────────────────────────

def test_guard_passes_for_own_id():
    c = Caller({"id": "user-1", "roles": []})
    c.guard("user-1")  # no exception


def test_guard_passes_for_superuser():
    c = Caller({"id": "user-1", "roles": [], "is_superuser": True})
    c.guard("other-user")  # superuser bypasses owner check


def test_guard_raises_403_for_different_id():
    c = Caller({"id": "user-1", "roles": []})
    with pytest.raises(HTTPException) as exc_info:
        c.guard("user-2")
    assert exc_info.value.status_code == 403


def test_guard_passes_with_bypass_role():
    c = Caller({"id": "user-1", "roles": ["moderator"]})
    c.guard("user-2", bypass_roles=["moderator"])  # bypass_role held


def test_guard_raises_when_bypass_role_absent():
    c = Caller({"id": "user-1", "roles": ["editor"]})
    with pytest.raises(HTTPException):
        c.guard("user-2", bypass_roles=["moderator"])


def test_guard_no_bypass_roles_by_default():
    c = Caller({"id": "user-1", "roles": ["admin"]})
    with pytest.raises(HTTPException):
        c.guard("user-2")  # no bypass_roles — admin doesn't auto-bypass


def test_guard_coerces_owner_id_to_str():
    c = Caller({"id": "42", "roles": []})
    c.guard(42)  # int compared as str — should pass


# ── GuestCaller: properties ─────────────────────────────────────────────────

def test_guest_id_is_sentinel():
    g = GuestCaller()
    assert g.id == "guest"


def test_guest_is_guest_true():
    g = GuestCaller()
    assert g.is_guest is True


def test_guest_is_superuser_false():
    g = GuestCaller()
    assert g.is_superuser is False


def test_guest_roles_empty():
    g = GuestCaller()
    assert g.roles == []


def test_guest_jti_none():
    g = GuestCaller()
    assert g.jti is None


# ── GuestCaller: auth checks always raise ───────────────────────────────────

def test_guest_require_always_403():
    g = GuestCaller()
    with pytest.raises(HTTPException) as exc_info:
        g.require("admin")
    assert exc_info.value.status_code == 403


def test_guest_require_no_roles_still_403():
    g = GuestCaller()
    with pytest.raises(HTTPException):
        g.require()


def test_guest_guard_always_403():
    g = GuestCaller()
    with pytest.raises(HTTPException) as exc_info:
        g.guard("any-owner")
    assert exc_info.value.status_code == 403


def test_guest_guard_bypass_role_still_403():
    g = GuestCaller()
    with pytest.raises(HTTPException):
        g.guard("any-owner", bypass_roles=["admin"])


def test_guest_has_role_always_false():
    g = GuestCaller()
    assert g.has_role("admin") is False
