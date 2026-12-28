import pytest


def _make_config(symphonies=None):
    return {"symphonies": symphonies or [
        {
            "id": "Symphony1",
            "blocks": [
                {"block_id": "uuid-1", "group_name": "Block A", "source_etf": "SPY", "top_n": 100}
            ],
        }
    ]}


def test_valid_config_passes():
    from update_symphony import validate_config
    validate_config(_make_config())  # should not raise


def test_missing_symphonies_key_raises():
    from update_symphony import validate_config
    with pytest.raises(ValueError, match="symphonies"):
        validate_config({})


def test_missing_block_id_raises():
    from update_symphony import validate_config
    config = _make_config([{
        "id": "S1",
        "blocks": [{"group_name": "X", "source_etf": "SPY", "top_n": 100}],
    }])
    with pytest.raises(ValueError, match="block_id"):
        validate_config(config)


def test_duplicate_block_ids_raise():
    from update_symphony import validate_config
    config = _make_config([{
        "id": "S1",
        "blocks": [
            {"block_id": "same-uuid", "group_name": "A", "source_etf": "SPY", "top_n": 100},
            {"block_id": "same-uuid", "group_name": "B", "source_etf": "XLK", "top_n": 50},
        ],
    }])
    with pytest.raises(ValueError, match="Duplicate"):
        validate_config(config)


def test_symphony_filter_not_in_config_raises():
    from update_symphony import validate_config
    with pytest.raises(ValueError, match="not found"):
        validate_config(_make_config(), symphony_filter="NonExistentId")


def test_block_filter_not_in_symphony_raises():
    from update_symphony import validate_config
    with pytest.raises(ValueError, match="not found"):
        validate_config(_make_config(), symphony_filter="Symphony1", block_filter="bad-uuid")


@pytest.mark.parametrize("top_n", [0, -5, "100", 2.5, True])
def test_bad_top_n_raises(top_n):
    from update_symphony import validate_config
    config = _make_config()
    config["symphonies"][0]["blocks"][0]["top_n"] = top_n
    with pytest.raises(ValueError, match="top_n"):
        validate_config(config)
