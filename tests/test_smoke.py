"""
Smoke tests — the 'is anything fundamentally broken?' safety net.

Run these after any change.  If they all pass, the app at least *boots*.
If they fail, the failure message tells you which route or import broke.
"""
import importlib

import pytest

from tests.conftest import FakePage


# Every URL the app should know how to render.
ALL_ROUTES = [
    "/",
    "/login",
    "/products",
    "/products/1",
    "/products/2?tab=stock",
    "/manage/users",
    "/manage/roles",
    "/admin/scheduler",
    "/this-is-an-unknown-page",
]


@pytest.fixture
def configured_router(router):
    """Same router, but with the parameterized routes from main.py registered."""
    router.register("/products/{id}", "flexkit.views.product_detail")
    return router


@pytest.mark.parametrize("url", ALL_ROUTES)
def test_route_renders_without_errors(configured_router, url):
    """If this fails, your app won't load. Check the traceback for the broken view."""
    page = FakePage(url)
    configured_router.route_change(page)

    assert len(page.views) == 1, f"No view rendered for {url!r}"
    assert page.update_count == 1


def test_main_module_imports_cleanly():
    """If `python main.py` gives an ImportError, this catches it."""
    importlib.import_module("main")


@pytest.mark.parametrize(
    "module_path",
    [
        "flexkit.config.settings",
        "flexkit.config.cli",
        "flexkit.contracts.base",
        "flexkit.contracts.view_context",
        "flexkit.core.events",
        "flexkit.core.interfaces",
        "flexkit.database.base",
        "flexkit.database.session",
        "flexkit.database.query",
        "flexkit.database.uow",
        "flexkit.models.user",
        "flexkit.models.password_reset_token",
        "flexkit.models.product",
        "flexkit.repositories.base",
        "flexkit.repositories.user_repository",
        "flexkit.repositories.password_reset_token_repository",
        "flexkit.repositories.product_repository",
        "flexkit.adapters.redis_adapter",
        "flexkit.adapters.file_adapter",
        "flexkit.services.navigation_service",
        "flexkit.services.nav",
        "flexkit.services.schema_inspector",
        "flexkit.services.connection_tester",
        "flexkit.services.cache_registry",
        "flexkit.services.cache_tester",
        "flexkit.services.product_service",
        "flexkit.security.crypto",
        "flexkit.security.vault_store",
        "flexkit.security.vault_service",
        "flexkit.api.server",
        "flexkit.api.mount_service",
        "flexkit.api.router_registry",
        "flexkit.api.rate_limiter",
        "flexkit.api.v1",
        "flexkit.auth.jwt_handler",
        "flexkit.auth.dependencies",
        "flexkit.api.routes.auth",
        "flexkit.api.routes.users",
        "flexkit.api.routes.caches",
        "flexkit.api.routes.products",
        "flexkit.middleware.logging",
        "flexkit.tasks.scheduler",
        "flexkit.ui.adapter",
        "flexkit.ui.error_adapter",
        "flexkit.ui.router",
        "flexkit.ui.layouts.base_view",
        "flexkit.ui.components.dev_nav",
        "flexkit.ui.components.nav_button",
        "flexkit.ui.components.back_button",
        "flexkit.ui.components.nav_bar",
        "flexkit.ui.components.side_bar",
        "flexkit.ui.components.card",
        "flexkit.ui.components.copy_button",
        "flexkit.ui.components.admin_tabs",
        "flexkit.ui.components.status_card",
        "flexkit.adapters.backend_adapter",
        "flexkit.adapters._utils",
        "flexkit.adapters.auth_adapter",
        "flexkit.adapters.users_adapter",
        "flexkit.adapters.roles_adapter",
        "flexkit.adapters.scheduler_adapter",
        "flexkit.adapters.http_session",
        "flexkit.adapters.http_auth_adapter",
        "flexkit.adapters.http_users_adapter",
        "flexkit.adapters.http_roles_adapter",
        "flexkit.adapters.http_scheduler_adapter",
        "flexkit.adapters.http_backend_adapter",
        "flexkit.api.routes.scheduler",
        "flexkit.api.websocket.manager",
        "flexkit.api.routes.ws",
        "flexkit.ui.layouts.protected_view",
        "flexkit.email.console_sender",
        "flexkit.email.smtp_sender",
        "flexkit.ui.components.manage_tabs",
        "flexkit.views.home",
        "flexkit.views.login",
        "flexkit.views.products",
        "flexkit.views.product_detail",
        "flexkit.views.security",
        "flexkit.views.vault_test",
        "flexkit.views.not_found",
        "flexkit.views.admin.databases",
        "flexkit.views.admin.caches",
        "flexkit.views.manage.users",
        "flexkit.views.manage.roles",
        "flexkit.views.admin.scheduler",
    ],
)
def test_module_imports_cleanly(module_path):
    """Every lib module should be importable in isolation."""
    importlib.import_module(module_path)
