import json
import pytest
import responses as resp_lib
from composer_api import get_symphony, put_symphony, ComposerAuthError, ComposerAPIError

BASE = "https://api.composer.trade/api/v0.1/symphonies"
SYMPHONY_ID = "TestSymphony123"
MOCK_SYMPHONY = {"id": "r", "step": "root", "name": "t", "description": "test", "rebalance": "daily", "children": []}


@resp_lib.activate
def test_get_symphony_returns_json():
    resp_lib.add(resp_lib.GET, f"{BASE}/{SYMPHONY_ID}/score", json=MOCK_SYMPHONY, status=200)
    result = get_symphony(SYMPHONY_ID, "key_id", "key_secret")
    assert result == MOCK_SYMPHONY


@resp_lib.activate
def test_get_symphony_raises_on_401():
    resp_lib.add(resp_lib.GET, f"{BASE}/{SYMPHONY_ID}/score", status=401)
    with pytest.raises(ComposerAuthError):
        get_symphony(SYMPHONY_ID, "bad", "bad")


@resp_lib.activate
def test_get_symphony_raises_on_404():
    resp_lib.add(resp_lib.GET, f"{BASE}/{SYMPHONY_ID}/score", status=404)
    import requests
    with pytest.raises(requests.HTTPError):
        get_symphony(SYMPHONY_ID, "key_id", "key_secret")


@resp_lib.activate
def test_put_symphony_succeeds_on_200():
    resp_lib.add(resp_lib.PUT, f"{BASE}/{SYMPHONY_ID}", json={"ok": True}, status=200)
    put_symphony(SYMPHONY_ID, MOCK_SYMPHONY, "key_id", "key_secret")
    # Composer rejects a bare tree: it must be wrapped, with no other top-level fields
    assert json.loads(resp_lib.calls[0].request.body) == {"symphony": {"raw_value": MOCK_SYMPHONY}}


@resp_lib.activate
def test_get_symphony_rejects_response_without_tree():
    resp_lib.add(resp_lib.GET, f"{BASE}/{SYMPHONY_ID}/score", json={"id": "x"}, status=200)
    with pytest.raises(ComposerAPIError, match="no logic tree"):
        get_symphony(SYMPHONY_ID, "key_id", "key_secret")


@resp_lib.activate
def test_put_symphony_raises_on_error_body():
    resp_lib.add(
        resp_lib.PUT, f"{BASE}/{SYMPHONY_ID}",
        json={"error": "invalid symphony structure"},
        status=200,
    )
    with pytest.raises(ComposerAPIError, match="error body"):
        put_symphony(SYMPHONY_ID, MOCK_SYMPHONY, "key_id", "key_secret")


@resp_lib.activate
def test_put_symphony_raises_on_auth_failure():
    resp_lib.add(resp_lib.PUT, f"{BASE}/{SYMPHONY_ID}", status=403)
    with pytest.raises(ComposerAuthError):
        put_symphony(SYMPHONY_ID, MOCK_SYMPHONY, "bad", "bad")
