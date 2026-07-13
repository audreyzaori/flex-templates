"""First-time setup wizard — accordion step cards."""
from __future__ import annotations

import flet as ft

from flexkit.contracts.base import ActionRequest
from flexkit.ui.components.copy_button import CopyButton
from flexkit.ui.layouts.base_view import BaseView

# ── Badge colours ──────────────────────────────────────────────────────────────
_BADGE = {
    "pending": ("#444444", "#aaaaaa", "PENDING"),
    "done":    ("#1b5e20", "#a5d6a7", "DONE"),
    "locked":  ("#222222", "#555555", "LOCKED"),
    "skipped": ("#4a3000", "#ffcc80", "SKIPPED"),
}


class SetupView(BaseView):
    title = "First-Time Setup"
    show_sidebar = False

    def __init__(self, page: ft.Page, props: dict):
        super().__init__(page, props)
        self._setup_service = props["setup_service"]
        self._open_step: str | None = None
        self._vault_keys: dict = {}
        self._error: str = ""
        self._content_ref: ft.Container | None = None

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _get_status(self) -> dict:
        result = self._setup_service.execute(ActionRequest(action="status", data={}))
        return result.data if result.success else {"steps": {}, "required_done": False, "complete": False}

    def _refresh(self):
        if self._content_ref:
            self._content_ref.content = self._build_landing()
            self._content_ref.update()

    def _open(self, step: str):
        self._error = ""
        self._open_step = step if self._open_step != step else None
        self._refresh()

    def _badge(self, status: str) -> ft.Container:
        bg, fg, label = _BADGE.get(status, _BADGE["pending"])
        return ft.Container(
            content=ft.Text(label, size=10, color=fg, weight="bold"),
            bgcolor=bg, border_radius=10, padding=ft.padding.symmetric(horizontal=8, vertical=3),
        )

    # ── Progress bar ──────────────────────────────────────────────────────────

    def _build_progress(self, steps: dict) -> ft.Control:
        required = ["app_identity", "vault", "database", "admin"]
        done_count = sum(1 for s in required if steps.get(s) == "done")
        return ft.Column([
            ft.Row([
                ft.Text(f"{done_count} of {len(required)} required steps complete",
                        size=13, weight="bold"),
                ft.Text("Optional steps can be skipped", size=11, color="grey"),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            ft.Container(
                content=ft.Container(
                    bgcolor=ft.Colors.GREEN_700,
                    border_radius=4,
                    expand=True,
                    height=6,
                ),
                bgcolor=ft.Colors.with_opacity(0.15, ft.Colors.WHITE),
                border_radius=4,
                height=6,
                expand=True,
            ),
        ], spacing=6)

    # ── Required step card ────────────────────────────────────────────────────

    def _build_required_card(self, step: str, num: int, title: str,
                              description: str, status: str) -> ft.Control:
        locked = status == "locked"
        is_open = self._open_step == step and not locked

        header = ft.Row([
            ft.Column([
                ft.Text(f"STEP {num}", size=10, color="grey"),
                ft.Text(title, weight="bold"),
                ft.Text(description, size=11, color="grey"),
            ], expand=True, spacing=2),
            ft.Row([
                self._badge(status),
                ft.ElevatedButton(
                    content=ft.Text("Edit" if status == "done" else "Configure", size=11),
                    disabled=locked,
                    on_click=lambda _e, s=step: self._open(s),
                ),
            ], spacing=8),
        ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)

        border_color = (
            ft.Colors.GREEN_700 if status == "done"
            else ft.Colors.BLUE_400 if is_open
            else ft.Colors.with_opacity(0.15, ft.Colors.WHITE)
        )
        card_content = [header]
        if is_open:
            card_content.append(ft.Divider(height=1, color=ft.Colors.with_opacity(0.1, ft.Colors.WHITE)))
            card_content.append(self._build_step_form(step))

        return ft.Container(
            content=ft.Column(card_content, spacing=10),
            border=ft.border.all(1, border_color),
            border_radius=8,
            padding=14,
            bgcolor=ft.Colors.with_opacity(0.05 if not locked else 0.02, ft.Colors.WHITE),
            opacity=0.5 if locked else 1.0,
        )

    # ── Optional step row ─────────────────────────────────────────────────────

    def _build_optional_row(self, step: str, title: str, description: str,
                             status: str, skip_action: str) -> ft.Control:
        is_open = self._open_step == step
        label = "Configure" if status != "done" else "Edit"
        row_content: list[ft.Control] = [
            ft.Row([
                ft.Column([
                    ft.Text(title, weight="bold", size=13),
                    ft.Text(description, size=11, color="grey"),
                ], expand=True, spacing=2),
                ft.Row([
                    self._badge(status),
                    ft.ElevatedButton(
                        content=ft.Text(label, size=11),
                        on_click=lambda _e, s=step: self._open(s),
                    ),
                    ft.OutlinedButton(
                        content=ft.Text("Skip", size=11),
                        visible=(status not in ("done", "skipped")),
                        on_click=lambda _e, a=skip_action: self._skip(a),
                    ),
                ], spacing=8),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        ]
        if is_open:
            row_content.append(ft.Divider(height=1, color=ft.Colors.with_opacity(0.1, ft.Colors.WHITE)))
            row_content.append(self._build_step_form(step))

        return ft.Container(
            content=ft.Column(row_content, spacing=10),
            border=ft.border.all(1, ft.Colors.BLUE_400 if is_open
                                  else ft.Colors.with_opacity(0.1, ft.Colors.WHITE)),
            border_radius=8,
            padding=12,
            bgcolor=ft.Colors.with_opacity(0.03, ft.Colors.WHITE),
        )

    def _skip(self, action: str):
        self._setup_service.execute(ActionRequest(action=action, data={}))
        self._open_step = None
        self._refresh()

    # ── Complete Setup button ─────────────────────────────────────────────────

    def _build_complete_button(self, required_done: bool) -> ft.Control:
        return ft.Row([
            ft.Column([
                ft.ElevatedButton(
                    content=ft.Text("Complete Setup ✓", size=13),
                    disabled=not required_done,
                    on_click=self._on_complete,
                ),
                ft.Text(
                    "" if required_done else "Complete all 4 required steps to enable this button",
                    size=11, color="grey",
                ),
            ], horizontal_alignment=ft.CrossAxisAlignment.END),
        ], alignment=ft.MainAxisAlignment.END)

    def _on_complete(self, _e):
        result = self._setup_service.execute(ActionRequest(action="complete", data={}))
        if result.success:
            self.nav_service.execute(ActionRequest(action="visit", data={"url": "/"}))
        else:
            self._error = result.error or "Setup failed"
            self._refresh()

    # ── Main landing builder ──────────────────────────────────────────────────

    def _build_landing(self) -> ft.Control:
        status = self._get_status()
        steps = status.get("steps", {})
        required_done = status.get("required_done", False)

        required_cards = ft.Row([
            ft.Column([
                self._build_required_card(
                    "app_identity", 1, "App Identity",
                    "Name, version, environment → .secrets/.env",
                    steps.get("app_identity", "pending"),
                ),
                self._build_required_card(
                    "admin", 4, "Admin Account",
                    "Email + password → .secrets/.env",
                    steps.get("admin", "pending"),
                ),
            ], expand=True, spacing=10),
            ft.Column([
                self._build_required_card(
                    "vault", 2, "Security Vault",
                    "Bootstrap vault keys → .secrets/.env",
                    steps.get("vault", "pending"),
                ),
                self._build_required_card(
                    "database", 3, "Database",
                    "PostgreSQL URL → vault (encrypted)",
                    steps.get("database", "locked"),
                ),
            ], expand=True, spacing=10),
        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.START)

        optional_rows = ft.Column([
            self._build_optional_row(
                "auth", "Auth & Sessions",
                "JWT expiry, refresh tokens, idle timeout",
                steps.get("auth", "pending"), "skip_auth",
            ),
            self._build_optional_row(
                "network", "Network",
                "Host, port, CORS origins",
                steps.get("network", "pending"), "skip_network",
            ),
            self._build_optional_row(
                "rate_limits", "Rate Limiting",
                "Requests/min, login throttle",
                steps.get("rate_limits", "pending"), "skip_rate_limits",
            ),
        ], spacing=8)

        return ft.Column([
            ft.Text("First-Time Setup", size=22, weight="bold"),
            ft.Text("Configure your app before launching. Required steps must be completed; optional steps can be skipped.",
                    size=12, color="grey"),
            ft.Divider(),
            self._build_progress(steps),
            ft.Divider(height=4, color=ft.Colors.TRANSPARENT),
            ft.Text("REQUIRED", size=11, color="grey", weight="bold"),
            required_cards,
            ft.Divider(height=4, color=ft.Colors.TRANSPARENT),
            ft.Text("OPTIONAL", size=11, color="grey", weight="bold"),
            optional_rows,
            ft.Divider(),
            ft.Text(self._error, color=ft.Colors.RED_400, size=12) if self._error else ft.Container(height=0),
            self._build_complete_button(required_done),
        ], spacing=12, scroll=ft.ScrollMode.AUTO)

    def build_content(self) -> ft.Control:
        self._content_ref = ft.Container(
            content=self._build_landing(),
            expand=True,
        )
        return self._content_ref

    # ── Step form dispatch ────────────────────────────────────────────────────

    def _build_step_form(self, step: str) -> ft.Control:
        match step:
            case "app_identity":
                return self._form_app_identity()
            case "vault":
                return self._form_vault()
            case "database":
                return self._form_database()
            case "admin":
                return self._form_admin()
            case "auth":
                return self._form_auth()
            case "network":
                return self._form_network()
            case "rate_limits":
                return self._form_rate_limits()
            case _:
                return ft.Text("Unknown step")

    def _save_and_close(self, action: str, data: dict):
        result = self._setup_service.execute(ActionRequest(action=action, data=data))
        if result.success:
            self._open_step = None
            self._error = ""
        else:
            self._error = result.error or "Save failed"
        self._refresh()

    def _form_app_identity(self) -> ft.Control:
        title_field   = ft.TextField(label="App Name",    value="My App",      width=260)
        version_field = ft.TextField(label="Version",     value="1.0.0",       width=120)
        env_dropdown  = ft.Dropdown(
            label="Environment", width=160,
            value="development",
            options=[
                ft.dropdown.Option("development"),
                ft.dropdown.Option("production"),
            ],
        )
        err = ft.Text(self._error, color=ft.Colors.RED_400, size=11)
        return ft.Column([
            ft.Text("JWT_SECRET_KEY will be auto-generated if not already set.", size=11, color="grey"),
            ft.Row([title_field, version_field, env_dropdown], spacing=10),
            err,
            ft.Row([
                ft.ElevatedButton(
                    content=ft.Text("Save & Continue"),
                    on_click=lambda _e: self._save_and_close("save_app_identity", {
                        "app_title":   title_field.value,
                        "app_version": version_field.value,
                        "app_env":     env_dropdown.value,
                    }),
                ),
                ft.TextButton(content=ft.Text("Cancel"), on_click=lambda _e: self._open("app_identity")),
            ], spacing=8),
        ], spacing=10)

    def _form_vault(self) -> ft.Control:
        result = self._setup_service.execute(ActionRequest(action="bootstrap_vault", data={}))
        if not result.success:
            return ft.Column([
                ft.Text(f"Vault bootstrap failed: {result.error}", color=ft.Colors.RED_400),
                ft.ElevatedButton(
                    content=ft.Text("Retry"),
                    on_click=lambda _e: self._refresh(),
                ),
            ])
        self._vault_keys = {
            "master_key":  result.data["master_key"],
            "confirm_key": result.data["confirm_key"],
        }
        return ft.Column([
            ft.Text(
                "Vault initialised. Save these keys somewhere safe — you'll need the Master Key to unlock the vault.",
                size=12, color="grey",
            ),
            ft.Divider(),
            ft.Row([
                ft.Column([
                    ft.Text("Master Key", weight="bold", size=11),
                    ft.TextField(
                        value=self._vault_keys["master_key"],
                        read_only=True, text_size=10,
                        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.WHITE),
                    ),
                ], expand=True),
                CopyButton(self.page, self._vault_keys["master_key"]),
            ]),
            ft.Row([
                ft.Column([
                    ft.Text("Confirmation Key", weight="bold", size=11),
                    ft.TextField(
                        value=self._vault_keys["confirm_key"],
                        read_only=True, text_size=10,
                        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.WHITE),
                    ),
                ], expand=True),
                CopyButton(self.page, self._vault_keys["confirm_key"]),
            ]),
            ft.Text(
                "The Confirmation Key is only needed when saving changes to the vault later.",
                size=11, color=ft.Colors.ORANGE_300,
            ),
            ft.ElevatedButton(
                content=ft.Text("I've saved them — Mark Done"),
                on_click=lambda _e: self._open_step_done(),
            ),
        ], spacing=10)

    def _open_step_done(self):
        self._open_step = None
        self._refresh()

    def _form_database(self) -> ft.Control:
        url_field = ft.TextField(
            label="DATABASE_POSTGRES",
            hint_text="postgresql://user:password@localhost:5432/myapp",
            width=500, text_size=12,
        )
        err = ft.Text(self._error, color=ft.Colors.RED_400, size=11)
        return ft.Column([
            ft.Text("Stored encrypted in the vault — never written to disk in plaintext.", size=11, color="grey"),
            url_field,
            err,
            ft.Row([
                ft.ElevatedButton(
                    content=ft.Text("Save & Continue"),
                    on_click=lambda _e: self._save_and_close("save_database",
                                                              {"database_postgres": url_field.value}),
                ),
                ft.TextButton(content=ft.Text("Cancel"), on_click=lambda _e: self._open("database")),
            ], spacing=8),
        ], spacing=10)

    def _form_admin(self) -> ft.Control:
        email_field    = ft.TextField(label="Admin Email",    width=280)
        password_field = ft.TextField(label="Admin Password", password=True,
                                      can_reveal_password=True, width=280)
        err = ft.Text(self._error, color=ft.Colors.RED_400, size=11)
        return ft.Column([
            ft.Text("Creates the first superuser account on first vault unlock.", size=11, color="grey"),
            ft.Row([email_field, password_field], spacing=10),
            err,
            ft.Row([
                ft.ElevatedButton(
                    content=ft.Text("Save & Continue"),
                    on_click=lambda _e: self._save_and_close("save_admin", {
                        "admin_email":    email_field.value,
                        "admin_password": password_field.value,
                    }),
                ),
                ft.TextButton(content=ft.Text("Cancel"), on_click=lambda _e: self._open("admin")),
            ], spacing=8),
        ], spacing=10)

    def _form_auth(self) -> ft.Control:
        expire_field   = ft.TextField(label="JWT Expire (minutes)", value="30",  width=180)
        refresh_toggle = ft.Checkbox(label="Enable refresh tokens",  value=False)
        idle_field     = ft.TextField(label="Idle timeout (minutes)", value="30", width=180)
        enforce_toggle = ft.Checkbox(label="Session enforcement",     value=True)
        err = ft.Text(self._error, color=ft.Colors.RED_400, size=11)
        return ft.Column([
            ft.Row([expire_field, idle_field], spacing=10),
            ft.Row([refresh_toggle, enforce_toggle], spacing=20),
            err,
            ft.Row([
                ft.ElevatedButton(
                    content=ft.Text("Save & Continue"),
                    on_click=lambda _e: self._save_and_close("save_auth", {
                        "jwt_expire_minutes":           int(expire_field.value or 30),
                        "jwt_refresh_enabled":          refresh_toggle.value,
                        "session_idle_timeout_minutes": int(idle_field.value or 30),
                        "session_enforcement":          enforce_toggle.value,
                    }),
                ),
                ft.TextButton(content=ft.Text("Cancel"), on_click=lambda _e: self._open("auth")),
            ], spacing=8),
        ], spacing=10)

    def _form_network(self) -> ft.Control:
        host_field = ft.TextField(label="Host",         value="127.0.0.1", width=160)
        port_field = ft.TextField(label="Port",         value="8080",      width=100)
        cors_field = ft.TextField(label="CORS Origins", value="http://localhost:3000", width=320)
        err = ft.Text(self._error, color=ft.Colors.RED_400, size=11)
        return ft.Column([
            ft.Row([host_field, port_field, cors_field], spacing=10),
            err,
            ft.Row([
                ft.ElevatedButton(
                    content=ft.Text("Save & Continue"),
                    on_click=lambda _e: self._save_and_close("save_network", {
                        "host":         host_field.value,
                        "port":         int(port_field.value or 8080),
                        "cors_origins": cors_field.value,
                    }),
                ),
                ft.TextButton(content=ft.Text("Cancel"), on_click=lambda _e: self._open("network")),
            ], spacing=8),
        ], spacing=10)

    def _form_rate_limits(self) -> ft.Control:
        rps_field   = ft.TextField(label="Requests / minute",      value="60",  width=200)
        login_field = ft.TextField(label="Login attempts / minute", value="10", width=200)
        err = ft.Text(self._error, color=ft.Colors.RED_400, size=11)
        return ft.Column([
            ft.Row([rps_field, login_field], spacing=10),
            err,
            ft.Row([
                ft.ElevatedButton(
                    content=ft.Text("Save & Continue"),
                    on_click=lambda _e: self._save_and_close("save_rate_limits", {
                        "rate_limit_per_minute":       int(rps_field.value or 60),
                        "rate_limit_login_per_minute": int(login_field.value or 10),
                    }),
                ),
                ft.TextButton(content=ft.Text("Cancel"), on_click=lambda _e: self._open("rate_limits")),
            ], spacing=8),
        ], spacing=10)


def view(page: ft.Page, props: dict) -> ft.View:
    return SetupView(page, props).render()
