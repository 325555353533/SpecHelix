"""Bounded stream capture must preserve the old decoded-text contract."""

from __future__ import annotations

import hashlib

import pytest

from spechelix.capture import (
    CAPTURE_VERSION,
    READ_SIZE,
    StreamCapture,
    StreamCaptureResult,
)

EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def _reference(data: bytes, *, head_limit: int = 4000, tail_limit: int = 4000) -> dict:
    text = data.decode("utf-8", errors="replace")
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "byte_count": len(data),
        "line_count": len(text.splitlines()),
        "char_count": len(text),
        "head": text[:head_limit],
        "tail": text[-tail_limit:],
        "head_truncated": len(text) > head_limit,
        "tail_truncated": len(text) > tail_limit,
    }


def _capture(data: bytes, chunk_size: int) -> StreamCaptureResult:
    capture = StreamCapture()
    for offset in range(0, len(data), chunk_size):
        capture.update(data[offset : offset + chunk_size])
    return capture.finish(complete=True)


def _fields(result: StreamCaptureResult) -> dict:
    return {
        "sha256": result.sha256,
        "byte_count": result.byte_count,
        "line_count": result.line_count,
        "char_count": result.char_count,
        "head": result.head,
        "tail": result.tail,
        "head_truncated": result.head_truncated,
        "tail_truncated": result.tail_truncated,
    }


def test_capture_constants_and_empty_stream() -> None:
    assert READ_SIZE == 64 * 1024
    assert CAPTURE_VERSION == 1
    capture = StreamCapture()
    result = capture.finish(complete=True)
    assert result == StreamCaptureResult(
        sha256=EMPTY_SHA256,
        byte_count=0,
        line_count=0,
        char_count=0,
        head="",
        tail="",
        head_truncated=False,
        tail_truncated=False,
        complete=True,
        error=None,
    )


def test_output_fields_keep_old_flat_keys_and_add_bounded_head() -> None:
    capture = StreamCapture()
    capture.update(b"hello\nworld\n")
    fields = capture.finish(complete=True).output_fields("stderr")
    assert fields == {
        "stderr_sha256": hashlib.sha256(b"hello\nworld\n").hexdigest(),
        "stderr_bytes": 12,
        "stderr_lines": 2,
        "stderr_tail": "hello\nworld\n",
        "stderr_tail_truncated": False,
        "stderr_head": "hello\nworld\n",
        "stderr_head_truncated": False,
    }


@pytest.mark.parametrize(
    "text",
    [
        "",
        "one line without newline",
        "one\ntwo\n",
        "one\n\ntwo",
        "one\r\ntwo\rthree\nfour",
        "\r\r\n\n",
        "a\vb\fc\x1cd\x1de\x1ef\x85g\u2028h\u2029i",
        "中文\r\nemoji 😀\n尾行",
    ],
)
@pytest.mark.parametrize("chunk_size", [1, 2, 3, 7, 64, 65536])
def test_all_unicode_line_boundaries_match_splitlines(text: str, chunk_size: int) -> None:
    data = text.encode("utf-8")
    assert _fields(_capture(data, chunk_size)) == _reference(data)


@pytest.mark.parametrize("chunk_size", [1, 2, 3, 5, 17])
def test_invalid_utf8_matches_full_decode_at_every_chunk_boundary(chunk_size: int) -> None:
    data = (
        b"prefix\n"
        + b"\xe2\x82"
        + b"ok"
        + b"\xff\xfe"
        + b"\r"
        + b"\n"
        + b"\xe4\xb8\xad"
        + b"\xf0\x9f\x98\x80"
        + b"\xc3"
    )
    assert _fields(_capture(data, chunk_size)) == _reference(data)


def test_crlf_split_between_chunks_counts_one_line() -> None:
    capture = StreamCapture()
    capture.update(b"left\r")
    capture.update(b"\nright")
    result = capture.finish(complete=True)
    assert result.line_count == 2
    assert result.tail == "left\r\nright"


def test_crlf_split_across_three_chunks_is_not_a_line() -> None:
    capture = StreamCapture()
    for block in (b"a\r", b"\n", b"b"):
        capture.update(block)
    result = capture.finish(complete=True)
    assert result.line_count == 2


def test_giant_single_line_keeps_only_bounded_head_and_tail() -> None:
    data = b"a" * 200_000 + "中".encode() + b"\xff" + b"z" * 200_000
    result = _capture(data, chunk_size=READ_SIZE)
    expected = _reference(data)
    assert _fields(result) == expected
    assert result.line_count == 1
    assert result.head_truncated and result.tail_truncated
    assert len(result.head) == 4000 and len(result.tail) == 4000


def test_tail_and_truncation_use_decoded_characters_not_bytes() -> None:
    data = "中".encode() * 2000
    result = _capture(data, chunk_size=READ_SIZE)
    assert result.tail == "中" * 2000
    assert result.tail_truncated is False
    assert result.head_truncated is False
    assert result.char_count == 2000 and result.byte_count == 6000
    assert "\ufffd" not in result.tail


def test_5000_multibyte_chars_truncate_without_splitting_a_character() -> None:
    text = "é" * 5000
    result = _capture(text.encode(), chunk_size=31)
    assert result.tail == text[-4000:]
    assert result.head == text[:4000]
    assert result.tail_truncated and result.head_truncated
    assert "\ufffd" not in result.tail


def test_empty_blocks_do_not_change_the_result() -> None:
    capture = StreamCapture()
    capture.update(b"")
    capture.update(b"x")
    capture.update(b"")
    result = capture.finish(complete=True)
    assert result.sha256 == hashlib.sha256(b"x").hexdigest()
    assert result.line_count == 1


def test_finish_records_incomplete_capture_and_blocks_late_writes() -> None:
    capture = StreamCapture()
    capture.update(b"partial")
    result = capture.finish(complete=False, error="reader failed")
    assert result.complete is False
    assert result.error == "reader failed"
    with pytest.raises(RuntimeError, match="finished"):
        capture.update(b"late")


def test_custom_head_and_tail_limits_are_respected() -> None:
    capture = StreamCapture(head_limit=3, tail_limit=4)
    capture.update(b"abcdefgh")
    result = capture.finish(complete=True)
    assert result.head == "abc" and result.tail == "efgh"
    assert result.head_truncated and result.tail_truncated


def test_negative_limits_are_rejected() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        StreamCapture(head_limit=-1)
    with pytest.raises(ValueError, match="non-negative"):
        StreamCapture(tail_limit=-1)


def test_bytearray_input_and_idempotent_finish() -> None:
    capture = StreamCapture()
    capture.update(bytearray(b"bytes\n"))
    first = capture.finish(complete=True)
    second = capture.finish(complete=False, error="ignored after freeze")
    assert first is second
    assert first.byte_count == 6 and first.line_count == 1


def test_zero_limits_keep_no_buffers_but_keep_counts() -> None:
    capture = StreamCapture(head_limit=0, tail_limit=0)
    capture.update(b"anything")
    result = capture.finish(complete=True)
    assert result.head == "" and result.tail == ""
    assert result.head_truncated and result.tail_truncated
    assert result.byte_count == 8 and result.line_count == 1


def test_finish_can_be_incomplete_without_an_error_string() -> None:
    capture = StreamCapture()
    capture.update(b"partial")
    result = capture.finish(complete=False)
    assert result.complete is False
    assert result.error is None
