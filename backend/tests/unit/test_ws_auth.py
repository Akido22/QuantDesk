from __future__ import annotations

import pytest

from app.api.routes.ws import extract_token


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not-json",
        "[]",
        '"auth"',
        "null",
        '{"type":"status","token":"abc"}',
        '{"type":"auth"}',
        '{"type":"auth","token":123}',
        '{"type":"auth","token":""}',
        '{"token":"abc"}',
    ],
)
def test_malformed_auth_frames_return_none(raw: str) -> None:
    assert extract_token(raw) is None


def test_valid_auth_frame_returns_the_token() -> None:
    assert extract_token('{"type":"auth","token":"abc.def.ghi"}') == "abc.def.ghi"


def test_unknown_fields_are_ignored() -> None:
    raw = '{"type":"auth","token":"abc","extra":{"nested":true}}'
    assert extract_token(raw) == "abc"
