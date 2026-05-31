import logging
import requests

logger = logging.getLogger(__name__)

_BASE = "https://api.composer.trade"


class ComposerAuthError(Exception):
    pass


class ComposerAPIError(Exception):
    pass


def _headers(key_id: str, key_secret: str) -> dict:
    return {
        "x-api-key-id": key_id,
        "Authorization": f"Bearer {key_secret}",
        "Content-Type": "application/json",
    }


def get_symphony(symphony_id: str, key_id: str, key_secret: str, timeout: int = 30) -> dict:
    """GET symphony JSON from Composer API. Raises ComposerAuthError on 401/403."""
    url = f"{_BASE}/api/v0.1/symphonies/{symphony_id}"
    response = requests.get(url, headers=_headers(key_id, key_secret), timeout=timeout)

    if response.status_code in (401, 403):
        raise ComposerAuthError(f"Composer auth failed: {response.status_code}")

    response.raise_for_status()
    return response.json()


def put_symphony(
    symphony_id: str,
    symphony_json: dict,
    key_id: str,
    key_secret: str,
    timeout: int = 30,
) -> None:
    """PUT updated symphony JSON to Composer API."""
    url = f"{_BASE}/api/v0.1/symphonies/{symphony_id}"
    response = requests.put(
        url,
        headers=_headers(key_id, key_secret),
        json=symphony_json,
        timeout=timeout,
    )

    if response.status_code in (401, 403):
        raise ComposerAuthError(f"Composer auth failed on PUT: {response.status_code}")

    response.raise_for_status()

    try:
        body = response.json()
        if isinstance(body, dict) and body.get("error"):
            raise ComposerAPIError(f"Composer PUT returned error body: {body}")
    except (ValueError, KeyError):
        pass

    logger.info(f"PUT symphony {symphony_id}: {response.status_code} OK")
