def test_get_config_is_cached():
    from flexkit.api.routes import auth as auth_routes
    from flexkit.auth import caller

    assert caller._get_config() is caller._get_config()
    assert auth_routes._get_config() is auth_routes._get_config()


def test_jwt_expiry_env_var_is_not_a_second_source():
    from flexkit.auth import jwt_handler
    assert not hasattr(jwt_handler, "_EXPIRY_MINUTES")  # expiry comes from FrameworkConfig


def test_login_and_caller_share_one_config():
    from flexkit.api.routes import auth as auth_routes
    from flexkit.auth import caller
    assert auth_routes._get_config is caller._get_config
