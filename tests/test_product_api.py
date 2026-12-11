"""
Basic wiring tests for the products API routes.

Verifies that:
- GET /v1/products is publicly accessible (no auth required)
- GET /v1/products/<nonexistent-uuid> returns 404 (no auth required)
- POST /v1/products without a JWT returns 401

Full CRUD tests come in Task 5.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from flexkit.database.base import Base
from flexkit.database.session import ConnectionRegistry
from tests.conftest import _http_mem_factory, _v1_app


@pytest.fixture
def api_client(monkeypatch):
    """In-memory DB registered as 'postgres', products routers mounted."""
    from flexkit.api.routes import products as products_routes

    factory = _http_mem_factory()
    factory.create_tables(Base)

    monkeypatch.setattr(
        ConnectionRegistry,
        "_factories",
        {"postgres": factory},
    )

    # Mount both routers — public_router (unauthenticated GETs) and
    # router (JWT-protected writes).  _v1_app wraps them under /v1 with no
    # auth enforcement of its own, so the 401 must come from the Depends on
    # the write router itself.
    from fastapi import APIRouter, Depends

    from flexkit.auth.dependencies import get_current_user
    protected = APIRouter(dependencies=[Depends(get_current_user)])
    protected.include_router(products_routes.router)
    app = _v1_app(products_routes.public_router, protected)

    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def http_product_factory(monkeypatch):
    """In-memory DB registered as 'postgres'."""
    factory = _http_mem_factory()
    factory.create_tables(Base)

    monkeypatch.setattr(
        ConnectionRegistry,
        "_factories",
        {"postgres": factory},
    )

    return factory


@pytest.fixture
def product_client(http_product_factory):
    """In-memory DB registered as 'postgres', products routers mounted with auth."""
    from flexkit.api.routes import auth as auth_routes
    from flexkit.api.routes import products as products_routes

    # Mount products and auth routers for token generation
    app = _v1_app(
        auth_routes.router,
        products_routes.public_router,
        products_routes.router,
    )

    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def auth_token(product_client):
    """Admin JWT: product writes are admin-gated (see tests/test_route_authorization.py)."""
    import uuid

    from flexkit.auth.jwt_handler import create_token
    return create_token({"sub": str(uuid.uuid4()), "roles": ["admin"]})


# ── public read endpoints ─────────────────────────────────────────────────────

def test_list_products_returns_200_no_auth(api_client):
    """GET /v1/products is publicly accessible and returns an empty list."""
    response = api_client.get("/v1/products")
    assert response.status_code == 200
    body = response.json()
    assert body["items"] == []
    assert body["total"] == 0


def test_get_product_404_when_missing(api_client):
    """GET /v1/products/<nonexistent-uuid> returns 404 without auth."""
    missing_id = uuid.uuid4()
    response = api_client.get(f"/v1/products/{missing_id}")
    assert response.status_code == 404


# ── protected write endpoints ─────────────────────────────────────────────────

def test_post_product_without_jwt_returns_401(api_client):
    """POST /v1/products with no Authorization header must return 401."""
    response = api_client.post("/v1/products", json={
        "name": "Widget",
        "price": 9.99,
    })
    assert response.status_code == 401


def test_patch_product_without_jwt_returns_401(api_client):
    """PATCH /v1/products/{id} with no Authorization header must return 401."""
    response = api_client.patch(f"/v1/products/{uuid.uuid4()}", json={"price": 5.00})
    assert response.status_code == 401


def test_delete_product_without_jwt_returns_401(api_client):
    """DELETE /v1/products/{id} with no Authorization header must return 401."""
    response = api_client.delete(f"/v1/products/{uuid.uuid4()}")
    assert response.status_code == 401


# ── Authenticated CRUD ────────────────────────────────────────────────────

def test_create_product_with_token(product_client, auth_token):
    """Create a product with a valid JWT token."""
    resp = product_client.post(
        "/v1/products",
        json={"name": "Widget", "price": 9.99},
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Widget"
    assert body["price"] == 9.99
    assert "id" in body


def test_create_product_missing_name_returns_400(product_client, auth_token):
    """POST /v1/products without name field returns 400."""
    resp = product_client.post(
        "/v1/products",
        json={"price": 9.99},
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert resp.status_code == 400


def test_get_product_returns_200(product_client, auth_token):
    """GET /v1/products/{id} returns the product."""
    create_resp = product_client.post(
        "/v1/products",
        json={"name": "Gadget", "price": 19.99},
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    product_id = create_resp.json()["id"]
    resp = product_client.get(f"/v1/products/{product_id}")
    assert resp.status_code == 200
    assert resp.json()["name"] == "Gadget"


def test_list_products_returns_paginated(product_client, auth_token):
    """GET /v1/products?page=1&page_size=2 returns paginated results."""
    for i in range(3):
        product_client.post(
            "/v1/products",
            json={"name": f"Item-{i}", "price": float(i + 1)},
            headers={"Authorization": f"Bearer {auth_token}"},
        )
    resp = product_client.get("/v1/products?page=1&page_size=2")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["items"]) == 2
    assert body["total"] >= 3


def test_update_product_partial(product_client, auth_token):
    """PATCH /v1/products/{id} with partial data updates the product."""
    create_resp = product_client.post(
        "/v1/products",
        json={"name": "Original", "price": 5.00},
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    product_id = create_resp.json()["id"]
    resp = product_client.patch(
        f"/v1/products/{product_id}",
        json={"price": 8.00},
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["price"] == 8.0
    assert resp.json()["name"] == "Original"


def test_delete_product(product_client, auth_token):
    """DELETE /v1/products/{id} removes the product."""
    create_resp = product_client.post(
        "/v1/products",
        json={"name": "Disposable", "price": 1.00},
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    product_id = create_resp.json()["id"]
    del_resp = product_client.delete(
        f"/v1/products/{product_id}",
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert del_resp.status_code == 204

    get_resp = product_client.get(f"/v1/products/{product_id}")
    assert get_resp.status_code == 404


def test_update_nonexistent_product_returns_404(product_client, auth_token):
    """PATCH /v1/products/{nonexistent-id} returns 404."""
    resp = product_client.patch(
        f"/v1/products/{uuid.uuid4()}",
        json={"price": 99.99},
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert resp.status_code == 404


def test_list_products_rejects_page_size_over_200(api_client):
    assert api_client.get("/v1/products?page_size=201").status_code == 422


def test_list_products_rejects_page_zero(api_client):
    assert api_client.get("/v1/products?page=0").status_code == 422


def test_list_products_accepts_page_size_200(api_client):
    assert api_client.get("/v1/products?page_size=200").status_code == 200


def _mk(client, token, name):
    r = client.post("/v1/products", json={"name": name, "price": 1},
                    headers={"Authorization": f"Bearer {token}"})
    return r.json()["id"]


def test_patch_product_ignores_body_id(product_client, auth_token):
    h = {"Authorization": f"Bearer {auth_token}"}
    a, b = _mk(product_client, auth_token, "A"), _mk(product_client, auth_token, "B")
    product_client.patch(f"/v1/products/{a}", json={"id": b, "name": "x"}, headers=h)
    assert product_client.get(f"/v1/products/{b}").json()["name"] == "B"
    assert product_client.get(f"/v1/products/{a}").json()["name"] == "x"


def test_patch_product_ignores_unknown_columns(product_client, auth_token):
    h = {"Authorization": f"Bearer {auth_token}"}
    a = _mk(product_client, auth_token, "A")
    before = product_client.get(f"/v1/products/{a}").json()
    resp = product_client.patch(f"/v1/products/{a}",
                                json={"created_at": "2000-01-01", "name": "y"}, headers=h)
    assert resp.status_code == 200
    after = product_client.get(f"/v1/products/{a}").json()
    assert after.get("created_at") == before.get("created_at")
