"""Uploads cut off halfway (a phone losing mobile data) leave no partial file in the temp folder."""
from __future__ import annotations

import asyncio
import tempfile

import pytest
from fastapi import HTTPException
from service.api.uploads import receive_to_temp
from starlette.requests import ClientDisconnect


class FakeRequest:
    def __init__(self, chunks: list[bytes], drop_after: int | None = None) -> None:
        self.chunks, self.drop_after = chunks, drop_after

    async def stream(self):  # type: ignore[no-untyped-def]
        for n, c in enumerate(self.chunks):
            if self.drop_after is not None and n == self.drop_after:
                raise ClientDisconnect()
            yield c


def _run(req: FakeRequest, max_bytes: int = 1000):  # type: ignore[no-untyped-def]
    return asyncio.run(receive_to_temp(req, "memo.m4a", max_bytes, "too big", "empty"))  # type: ignore[arg-type]


@pytest.fixture
def tmpdir_only(tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tmp_path


def test_complete_upload_is_kept(tmpdir_only) -> None:  # type: ignore[no-untyped-def]
    path = _run(FakeRequest([b"ab", b"cd"]))
    assert path.read_bytes() == b"abcd" and path.suffix == ".m4a"


@pytest.mark.parametrize(("req", "expect"), [
    (FakeRequest([b"ab", b"cd", b"ef"], drop_after=2), ClientDisconnect),  # connection lost mid-upload
    (FakeRequest([b"x" * 600, b"x" * 600]), HTTPException),  # too large
    (FakeRequest([]), HTTPException),  # empty
])
def test_failed_upload_leaves_nothing(tmpdir_only, req, expect) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(expect):
        _run(req)
    assert list(tmpdir_only.iterdir()) == []
