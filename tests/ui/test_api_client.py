import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from flexkit.ui.api_client import ApiClient


class FakePage:
    def __init__(self, token=None):
        self._storage = {"access_token": token} if token else {}

    def client_storage_get(self, key):
        return self._storage.get(key)


def test_headers_with_token():
    page = MagicMock()
    page.client_storage.get.return_value = "mytoken"
    client = ApiClient(page)
    assert client._headers() == {"Authorization": "Bearer mytoken"}


def test_headers_without_token():
    page = MagicMock()
    page.client_storage.get.return_value = None
    client = ApiClient(page)
    assert client._headers() == {}


def test_store_token():
    page = MagicMock()
    client = ApiClient(page)
    client.store_token("newtoken")
    page.client_storage.set.assert_called_once_with("access_token", "newtoken")


def test_clear_token():
    page = MagicMock()
    client = ApiClient(page)
    client.clear_token()
    page.client_storage.remove.assert_called_once_with("access_token")
