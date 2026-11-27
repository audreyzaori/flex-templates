from flexkit.contracts.base import ActionRequest
from flexkit.services.role_service import RoleService
from flexkit.services.user_service import UserService


def test_role_service_create(db_factory):
    service = RoleService(db_factory)
    result = service.execute(ActionRequest(
        action="create",
        data={"name": "admin", "description": "Administrator"}
    ))
    assert result.success is True
    assert result.data["name"] == "admin"


def test_role_service_get(db_factory):
    service = RoleService(db_factory)
    create_result = service.execute(ActionRequest(
        action="create",
        data={"name": "editor", "description": "Editor"}
    ))
    role_id = create_result.data["id"]

    get_result = service.execute(ActionRequest(
        action="get",
        data={"id": role_id}
    ))
    assert get_result.success is True
    assert get_result.data["name"] == "editor"


def test_role_service_list(db_factory):
    service = RoleService(db_factory)
    service.execute(ActionRequest(action="create", data={"name": "admin", "description": "Admin"}))
    service.execute(ActionRequest(action="create", data={"name": "editor", "description": "Editor"}))

    result = service.execute(ActionRequest(action="list", data={}))
    assert result.success is True
    assert len(result.data["roles"]) == 2


def test_role_service_delete(db_factory):
    service = RoleService(db_factory)
    create_result = service.execute(ActionRequest(
        action="create",
        data={"name": "viewer", "description": "Viewer"}
    ))
    role_id = create_result.data["id"]

    delete_result = service.execute(ActionRequest(
        action="delete",
        data={"id": role_id}
    ))
    assert delete_result.success is True


def test_user_service_simple_create(db_factory):
    """Simple create - immediate commit, no preview."""
    service = UserService(db_factory)
    result = service.execute(ActionRequest(
        action="create",
        data={"username": "alice", "email": "alice@example.com", "password": "test123-longpass"}
    ))
    assert result.success is True
    assert result.data["username"] == "alice"


def test_service_ignores_prehashed_input(db_factory):
    """create() must never write caller-supplied password_hash to the database.

    An authenticated caller who POSTs password_hash directly must not be able to
    create an account they can authenticate with a known credential.
    """
    from flexkit.repositories.user_repository import UserRepository
    svc = UserService(db_factory)
    svc.execute(ActionRequest(action="create", data={
        "username": "badactor",
        "email": "bad@x.com",
        "password": "realpassword1",
        "password_hash": "attacker_controlled_hash",
        "salt": "attacker_salt",
    }))
    stored = UserRepository(db_factory).find_for_auth("badactor")
    assert stored["password_hash"] != "attacker_controlled_hash", (
        "Service wrote caller-supplied password_hash to DB — hash injection possible"
    )


def test_user_service_create_with_roles_staged(db_factory):
    """Staged create - preview before commit, with relationships."""
    service = UserService(db_factory)

    # Create roles first
    role_service = RoleService(db_factory)
    admin_result = role_service.execute(ActionRequest(
        action="create",
        data={"name": "admin", "description": "Admin"}
    ))
    admin_id = admin_result.data["id"]

    # Stage create with roles
    result = service.execute(ActionRequest(
        action="stage",
        data={
            "username": "bob",
            "email": "bob@example.com",
            "password": "stagedpass1",
            "role_ids": [admin_id]
        }
    ))
    assert result.success is True
    assert "preview" in result.data
    assert "new" in result.data["preview"]

    # Confirm
    confirm_result = service.execute(ActionRequest(action="confirm", data={"token": result.data["token"]}))
    assert confirm_result.success is True

    # Verify it's in DB
    user_id = result.data["preview"]["new"][0]["id"]
    get_result = service.execute(ActionRequest(
        action="get",
        data={"id": str(user_id)}
    ))
    assert get_result.success is True
    assert len(get_result.data["roles"]) == 1


def test_user_service_stage_can_cancel(db_factory):
    """Cancel a staged operation."""
    service = UserService(db_factory)

    # Stage
    stage_result = service.execute(ActionRequest(
        action="stage",
        data={
            "username": "charlie",
            "email": "charlie@example.com",
            "password": "stagedpass1",
            "role_ids": []
        }
    ))
    assert stage_result.success is True

    # Cancel
    cancel_result = service.execute(ActionRequest(action="cancel", data={"token": stage_result.data["token"]}))
    assert cancel_result.success is True

    # Verify user not created
    list_result = service.execute(ActionRequest(action="list", data={}))
    assert len(list_result.data["items"]) == 0


def test_create_with_plain_password_hashes_it(db_factory):
    from flexkit.contracts.base import ActionRequest
    from flexkit.security.password import verify_password
    from flexkit.services.user_service import UserService

    service = UserService(db_factory)
    result = service.execute(ActionRequest(action="create", data={
        "username": "authuser1", "email": "authuser1@test.com", "password": "hunter2-longpass",
    }))
    assert result.success
    from flexkit.repositories.user_repository import UserRepository
    repo = UserRepository(db_factory)
    users = repo.list(username="authuser1")
    assert users and verify_password("hunter2-longpass", users[0].password_hash)


def test_authenticate_success(db_factory):
    from flexkit.contracts.base import ActionRequest
    from flexkit.services.user_service import UserService

    service = UserService(db_factory)
    service.execute(ActionRequest(action="create", data={
        "username": "authuser2", "email": "authuser2@test.com", "password": "secret-longpass",
    }))
    result = service.execute(ActionRequest(action="authenticate", data={
        "username": "authuser2", "password": "secret-longpass",
    }))
    assert result.success
    assert result.data["username"] == "authuser2"
    assert "roles" in result.data


def test_authenticate_wrong_password(db_factory):
    from flexkit.contracts.base import ActionRequest
    from flexkit.services.user_service import UserService

    service = UserService(db_factory)
    service.execute(ActionRequest(action="create", data={
        "username": "authuser3", "email": "authuser3@test.com", "password": "correct-longpass",
    }))
    result = service.execute(ActionRequest(action="authenticate", data={
        "username": "authuser3", "password": "wrong",
    }))
    assert not result.success
    assert "Invalid credentials" in result.error


def test_authenticate_unknown_user(db_factory):
    from flexkit.contracts.base import ActionRequest
    from flexkit.services.user_service import UserService

    service = UserService(db_factory)
    result = service.execute(ActionRequest(action="authenticate", data={
        "username": "nobody", "password": "secret-longpass",
    }))
    assert not result.success


def test_authenticate_by_email(db_factory):
    from flexkit.contracts.base import ActionRequest
    from flexkit.services.user_service import UserService

    service = UserService(db_factory)
    service.execute(ActionRequest(action="create", data={
        "username": "authuser5", "email": "authuser5@test.com", "password": "emailpass-longpass",
    }))
    result = service.execute(ActionRequest(action="authenticate", data={
        "username": "authuser5@test.com", "password": "emailpass-longpass",
    }))
    assert result.success
    assert result.data["username"] == "authuser5"


def test_authenticate_user_wrapper_raises_on_bad_creds(db_factory):
    import pytest

    from flexkit.services.user_service import UserService

    service = UserService(db_factory)
    with pytest.raises(ValueError, match="Invalid credentials"):
        service.authenticate_user("nobody_at_all", "wrong")
