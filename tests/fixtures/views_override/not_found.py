"""Test-only not_found view for discovery tests — the 'override' package.

Used to prove that a later-listed consumer package's own not_found module
wins the fallback path too, not just the framework's flexkit.views.not_found.
"""
import flet as ft


def view(page, props):
    return ft.View(route=page.route or "/", controls=[ft.Text("override_not_found")])
