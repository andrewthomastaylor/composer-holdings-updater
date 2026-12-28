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
        "Accept": "application/json",
    }


def get_symphony(symphony_id: str, key_id: str, key_secret: str, timeout: int = 30) -> dict:
    """GET the symphony's logic tree. Raises ComposerAuthError on 401/403."""
    url = f"{_BASE}/api/v0.1/symphonies/{symphony_id}/score"
    response = requests.get(
        url,
        headers=_headers(key_id, key_secret),
        params={"score_version": "v1"},
        timeout=timeout,
    )

    if response.status_code in (401, 403):
        raise ComposerAuthError(f"Composer auth failed: {response.status_code}")

    response.raise_for_status()
    tree = response.json()
    if not isinstance(tree, dict) or tree.get("step") != "root":
        raise ComposerAPIError(f"Composer returned no logic tree for symphony {symphony_id}")
    return tree


def put_symphony(
    symphony_id: str,
    symphony_json: dict,
    key_id: str,
    key_secret: str,
    timeout: int = 30,
) -> None:
    """
    PUT an updated logic tree to Composer.

    Only the tree is sent. Name, color, hashtag, tags and sharing are optional in the
    API and the tree endpoint does not return them, so they are left out, not guessed.
    """
    url = f"{_BASE}/api/v0.1/symphonies/{symphony_id}"
    response = requests.put(
        url,
        headers=_headers(key_id, key_secret),
        json={"symphony": {"raw_value": symphony_json}},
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
