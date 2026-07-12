"""Test-only view module for discovery tests — the 'base' package."""
import flet as ft


def view(page, props):
    return ft.View(route="/dash", controls=[ft.Text("base")])
