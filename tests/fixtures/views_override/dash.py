"""Test-only view module for discovery tests — the 'override' package.

Same module name (dash) as tests/fixtures/views_base/dash.py — used to
prove that a later-listed package overrides an earlier one's same-named view.
"""
import flet as ft


def view(page, props):
    return ft.View(route="/dash", controls=[ft.Text("override")])
