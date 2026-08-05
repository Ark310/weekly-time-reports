from __future__ import annotations

import json

from wtr.store.config import DEFAULTS, load, save


def test_defaults_carry_the_portal_and_locations():
    assert DEFAULTS["portal_url"] == "https://portal.contoso.example"
    assert DEFAULTS["holiday_locations"] == ["Offshore", "Karachi"]
    assert DEFAULTS["regular_days_baseline"] == 4.86
    assert DEFAULTS["standard_hours"] == 7.0


def test_load_returns_defaults_when_the_file_is_absent(tmp_path):
    cfg = load(tmp_path / "nope.json")
    assert cfg["portal_url"] == DEFAULTS["portal_url"]


def test_round_trip_preserves_overrides(tmp_path):
    path = tmp_path / "wtr_settings.json"
    save({"username": "AbdulK", "standard_hours": 8.0}, path)
    cfg = load(path)
    assert cfg["username"] == "AbdulK"
    assert cfg["standard_hours"] == 8.0
    assert cfg["portal_url"] == DEFAULTS["portal_url"]   # default still filled in


def test_a_secret_key_is_never_written(tmp_path):
    """Passwords belong in the keyring. If one is passed in, it must not land
    on disk."""
    path = tmp_path / "wtr_settings.json"
    save({"username": "AbdulK", "password": "s3cret", "token": "abc"}, path)
    text = path.read_text(encoding="utf-8")
    assert "s3cret" not in text
    assert "abc" not in text
    assert "password" not in text
    assert "token" not in text


def test_a_secret_key_is_stripped_regardless_of_case(tmp_path):
    """The hint match must not be case-sensitive -- a `Password` or `PASSWORD`
    key is exactly as much of a secret as `password`."""
    path = tmp_path / "wtr_settings.json"
    save({"username": "AbdulK", "Password": "s3cret", "API_TOKEN": "abc"}, path)
    text = path.read_text(encoding="utf-8")
    assert "s3cret" not in text
    assert "abc" not in text


def test_a_corrupt_file_falls_back_to_defaults_rather_than_raising(tmp_path):
    path = tmp_path / "wtr_settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert load(path)["portal_url"] == DEFAULTS["portal_url"]


def test_load_strips_a_secret_key_if_one_was_hand_edited_into_the_file(tmp_path):
    """Defense in depth: save() stripping secrets on the way out is not the
    only path a secret could reach the file (a hand edit, an older version of
    the file). load() must not surface one either."""
    path = tmp_path / "wtr_settings.json"
    path.write_text(json.dumps({"username": "AbdulK", "password": "s3cret"}),
                     encoding="utf-8")
    cfg = load(path)
    assert "password" not in cfg
    assert cfg["username"] == "AbdulK"
