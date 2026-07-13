from typing import Any

import httpx


class ApiClient:
    """httpx wrapper for Flet views. Stores JWT in page.client_storage.

    Inject via props["api"] in views:
        self._api: ApiClient = self.props["api"]
        data = await self._api.get("/v1/users")
    """

    def __init__(self, page, base_url: str = "http://127.0.0.1:8080"):
        self._page = page
        self._base = base_url.rstrip("/")

    def _headers(self) -> dict:
        token = self._page.client_storage.get("access_token")
        return {"Authorization": f"Bearer {token}"} if token else {}

    def store_token(self, token: str) -> None:
        self._page.client_storage.set("access_token", token)

    def clear_token(self) -> None:
        self._page.client_storage.remove("access_token")

    async def get(self, path: str, **kwargs) -> Any:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{self._base}{path}", headers=self._headers(), **kwargs)
            r.raise_for_status()
            return r.json()

    async def post(self, path: str, **kwargs) -> Any:
        async with httpx.AsyncClient() as client:
            r = await client.post(f"{self._base}{path}", headers=self._headers(), **kwargs)
            r.raise_for_status()
            return r.json()

    async def put(self, path: str, **kwargs) -> Any:
        async with httpx.AsyncClient() as client:
            r = await client.put(f"{self._base}{path}", headers=self._headers(), **kwargs)
            r.raise_for_status()
            return r.json()

    async def delete(self, path: str, **kwargs) -> Any:
        async with httpx.AsyncClient() as client:
            r = await client.delete(f"{self._base}{path}", headers=self._headers(), **kwargs)
            r.raise_for_status()
            return r.json()
