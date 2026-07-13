"""FletRouter(views_packages=[...]) — multi-package discovery and override behavior."""
from flexkit.core.events import EventBus
from flexkit.services.navigation_service import NavigationService
from flexkit.ui.router import FletRouter
from tests.conftest import FakePage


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
    # tests.fixtures.views_base has no not_found module, so the reversed
    # loop finds nothing here and _resolve's except clause renders the
    # generic error view instead — still exactly one view, no crash.
    assert len(page.views) == 1


def test_override_logged_once_per_module_name(capsys):
    r = _router(["tests.fixtures.views_base", "tests.fixtures.views_override"])

    page1 = FakePage("/dash")
    r.route_change(page1)
    out = capsys.readouterr().out
    assert "overridden by" in out

    page2 = FakePage("/dash")
    r.route_change(page2)
    out2 = capsys.readouterr().out
    assert "overridden by" not in out2


def test_later_package_not_found_wins_fallback():
    r = _router(["tests.fixtures.views_base", "tests.fixtures.views_override"])
    page = FakePage("/nope")
    r.route_change(page)
    assert page.views[0].controls[0].value == "override_not_found"
