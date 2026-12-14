"""SSE parser tests."""

import pytest

from app.core.sse import parse_sse

pytestmark = pytest.mark.anyio


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


async def _lines(*values: str):
    for value in values:
        yield value


async def _events(*lines: str):
    return [event async for event in parse_sse(_lines(*lines))]


async def test_single_data_event() -> None:
    events = await _events("data: hello", "")
    assert [(event.data, event.comment) for event in events] == [("hello", None)]


async def test_multiple_data_events() -> None:
    events = await _events("data: one", "", "data: two", "")
    assert [event.data for event in events] == ["one", "two"]


async def test_multiline_data_is_joined() -> None:
    events = await _events("data: a", "data: b", "")
    assert [event.data for event in events] == ["a\nb"]


async def test_crlf_and_lf_line_endings() -> None:
    assert [event.data for event in await _events("data: crlf\r\n", "\r\n")] == [
        "crlf"
    ]
    assert [event.data for event in await _events("data: lf", "")] == ["lf"]


async def test_comments_and_keepalives() -> None:
    events = await _events(": ping", "", "data: x", "")
    assert [event.comment for event in events if event.comment] == ["ping"]
    assert [event.data for event in events if event.data] == ["x"]


async def test_done_marker_is_preserved() -> None:
    assert [event.data for event in await _events("data: [DONE]", "")] == [
        "[DONE]"
    ]


async def test_empty_events_are_ignored() -> None:
    assert await _events("", "", "") == []


async def test_malformed_lines_do_not_crash() -> None:
    events = await _events("garbage", "", "data: ok", "")
    assert [event.data for event in events] == ["ok"]


async def test_stream_without_final_blank_line() -> None:
    events = await _events("data: tail")
    assert [event.data for event in events] == ["tail"]


async def test_event_id_and_retry_fields() -> None:
    events = await _events(
        "event: message", "id: 7", "retry: 1000", "data: x", ""
    )
    event = events[0]
    assert (event.event, event.id, event.retry, event.data) == (
        "message",
        "7",
        "1000",
        "x",
    )
