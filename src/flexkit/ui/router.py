import importlib
import importlib.util
import re
from types import ModuleType
from typing import Callable
from urllib.parse import parse_qs, urlparse

import flet as ft

from flexkit.contracts.base import ActionRequest
from flexkit.services.navigation_service import NavigationService


class FletRouter:
    """
    URL → view loader for Flet.

    Convention (zero config):
        /login       → flexkit.views.login.view(page, props)
        /            → flexkit.views.home.view(page, props)
        /not_found   → flexkit.views.not_found.view(page, props)  (404 fallback)

    Multiple packages (a consumer adding its own views):
        FletRouter(nav_service, views_packages=["flexkit.views", "myapp.views"])
        A later-listed package's same-named module overrides an earlier one's.

    Named routes (explicit, for parameterized URLs):
        router.register("/users/{id}", "myapp.views.user_detail")
        → /users/42  passes props["params"] = {"id": "42"}

    Props:
        Every view receives a props dict from set_props_factory().
        props["params"] is always present (empty dict if no URL params).
    """

    def __init__(
        self,
        navigation_service: NavigationService,
        views_packages: list[str] | None = None,
    ):
        self._nav_service = navigation_service
        self._views_packages = views_packages or ["flexkit.views"]
        self._cache: dict[str, ModuleType] = {}
        self._named_routes: list[tuple[re.Pattern, str]] = []
        self._props_factory: Callable[[], dict] = lambda: {}
        self._logged_overrides: set[str] = set()

    # ── Configuration ──────────────────────────────────────────────────────

    def register(self, pattern: str, module_path: str) -> "FletRouter":
        """
        Register a parameterized route.
        Pattern syntax: /users/{id}  or  /reports/{year}/{month}
        Returns self so calls can be chained.
        """
        regex = re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", pattern)
        self._named_routes.append((re.compile(f"^{regex}$"), module_path))
        return self

    def set_props_factory(self, factory: Callable[[], dict]) -> None:
        """
        Provide a function that returns the services/deps for every view.
        Called fresh on every route change so factories are always current.

        Example:
            router.set_props_factory(lambda: {
                "user_service": container.user_service(),
                "nav_service": container.navigation_service(),
            })
        """
        self._props_factory = factory

    # ── Flet entry point ───────────────────────────────────────────────────

    def route_change(self, page: ft.Page) -> None:
        """
        Wire this to ft.app(on_route_change=router.route_change).
        Also tells NavigationService about the new URL so history stays in sync
        when the user navigates via browser back/forward or direct URL entry.
        """
        raw = page.route or "/"
        parsed = urlparse(raw)
        path = parsed.path or "/"
        query = {
            k: (v[0] if len(v) == 1 else v)
            for k, v in parse_qs(parsed.query).items()
        }

        page.views.clear()

        # Keep NavigationService history in sync with Flet's URL bar.
        self._nav_service.execute(ActionRequest(action="visit", data={"url": raw}))

        view = self._resolve(path, page, query)
        page.views.append(view)
        page.update()

    def view_pop(self, page: ft.Page) -> None:
        """Wire to ft.app(on_view_pop=router.view_pop) for hardware back button."""
        page.views.pop()
        if page.views:
            page.go(page.views[-1].route)

    # ── Resolution ─────────────────────────────────────────────────────────

    def _resolve(self, path: str, page: ft.Page, query: dict) -> ft.View:
        try:
            # 1. Check named/parameterized routes first (most specific wins).
            for pattern, module_path in self._named_routes:
                match = pattern.match(path)
                if match:
                    return self._load_view(module_path, page, match.groupdict(), query)

            # 2. Convention-based: try each configured package, in reverse —
            #    a later-listed package's same-named module overrides an earlier one's.
            segment = "home" if path in ("/", "") else path.strip("/").replace("/", ".")
            view = self._resolve_in_packages(segment, page, {}, query)
            if view is not None:
                return view

            # 3. Total miss — fall back to not_found, resolved through the same
            #    reversed-package loop so a consumer's own not_found wins too.
            view = self._resolve_in_packages("not_found", page, {"url": path}, query)
            if view is not None:
                return view
            raise ModuleNotFoundError(
                f"No view (or not_found fallback) found for '{path}' in "
                f"{self._views_packages}"
            )
        except Exception as exc:
            return self._error_view(page, str(exc))

    def _resolve_in_packages(
        self, module_name: str, page: ft.Page, params: dict, query: dict
    ) -> ft.View | None:
        """Try each configured package, in reverse, for `module_name`.

        A later-listed package's same-named module wins. Returns None on a
        total miss (caller decides the fallback).
        """
        for idx in range(len(self._views_packages) - 1, -1, -1):
            package = self._views_packages[idx]
            module_path = f"{package}.{module_name}"
            try:
                view = self._load_view(module_path, page, params, query)
            except ModuleNotFoundError:
                continue
            self._log_override_once(module_name, package, idx)
            return view
        return None

    def _log_override_once(
        self, module_name: str, winner_package: str, winner_idx: int
    ) -> None:
        """Print an override notice the first time `module_name` resolves, if
        an earlier-listed package also provides it (spec lookup only — never
        executes the losing module).
        """
        if module_name in self._logged_overrides:
            return
        self._logged_overrides.add(module_name)
        for earlier_package in self._views_packages[:winner_idx]:
            try:
                spec = importlib.util.find_spec(f"{earlier_package}.{module_name}")
            except ModuleNotFoundError:
                spec = None
            if spec is not None:
                print(
                    f"View module '{module_name}' in '{earlier_package}' is "
                    f"overridden by '{winner_package}' — skipping."
                )
                break

    def _error_view(self, page: ft.Page, message: str) -> ft.View:
        return ft.View(
            route=page.route or "/",
            controls=[
                ft.Column(
                    [
                        ft.Text("Page Error", size=20, weight=ft.FontWeight.BOLD),
                        ft.Text(message, color=ft.Colors.RED_400),
                        ft.TextButton(
                            content=ft.Text("← Home"),
                            on_click=lambda _: page.go("/"),
                        ),
                    ],
                    spacing=12,
                )
            ],
        )

    # ── View loading ───────────────────────────────────────────────────────

    def _load_view(
        self, module_path: str, page: ft.Page, params: dict, query: dict
    ) -> ft.View:
        mod = self._get_module(module_path)

        if not hasattr(mod, "view"):
            raise AttributeError(
                f"{module_path} must define a top-level view(page, props) function"
            )

        props = self._props_factory()
        props["params"] = params
        props["query"] = query

        return mod.view(page, props)

    def _get_module(self, module_path: str) -> ModuleType:
        if module_path not in self._cache:
            self._cache[module_path] = importlib.import_module(module_path)
        return self._cache[module_path]

    def invalidate_cache(self, module_path: str | None = None) -> None:
        """Clear one cached module or the entire cache (useful in dev/hot-reload)."""
        if module_path:
            self._cache.pop(module_path, None)
        else:
            self._cache.clear()
