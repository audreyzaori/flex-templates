"""FletRouter(views_packages=[...]) — multi-package discovery and override behavior."""
from tests.conftest import FakePage
from flexkit.core.events import EventBus
from flexkit.services.navigation_service import NavigationService
from flexkit.ui.router import FletRouter


def _router(packages):
    r = FletRouter(NavigationService(EventBus()), views_packages=packages)
    r.set_props_factory(lambda: {})
    return r


def test_default_views_packages_resolves_flexkits_own_home():
    r = _router(None)
    page = FakePage("/")
    r.route_change(page)
    assert len(page.views) == 1


def test_extra_package_view_is_discovered():
    r = _router(["tests.fixtures.views_base"])
    page = FakePage("/dash")
    r.route_change(page)
    assert page.views[0].controls[0].value == "base"


def test_later_package_overrides_earlier_same_named_view():
    r = _router(["tests.fixtures.views_base", "tests.fixtures.views_override"])
    page = FakePage("/dash")
    r.route_change(page)
    assert page.views[0].controls[0].value == "override"


def test_missing_route_still_falls_back_to_not_found():
    r = _router(["tests.fixtures.views_base"])
    page = FakePage("/nope")
    r.route_change(page)
    assert len(page.views) == 1  # flexkit's not_found view renders, no crash
