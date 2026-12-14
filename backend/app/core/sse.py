"""Server-Sent Events parsing and formatting.

The parser is transport-agnostic: it consumes an async iterator of text lines
(as produced by ``httpx.Response.aiter_lines``) and yields complete SSE events.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass


@dataclass(frozen=True)
class SSEEvent:
    data: str | None = None
    event: str | None = None
    id: str | None = None
    retry: str | None = None
    comment: str | None = None


async def parse_sse(lines: AsyncIterator[str]) -> AsyncIterator[SSEEvent]:
    """Parse an SSE byte/line stream into events.

    Handles LF and CRLF, multi-line ``data`` fields, comments/keep-alives,
    ``event``/``id``/``retry`` fields, empty events and streams that end without
    a trailing blank line.
    """
    data_lines: list[str] = []
    event: str | None = None
    event_id: str | None = None
    retry: str | None = None

    async for raw_line in lines:
        line = raw_line.rstrip("\r\n")

        if line == "":
            if data_lines or event or event_id or retry:
                yield SSEEvent(
                    data="\n".join(data_lines) if data_lines else None,
                    event=event,
                    id=event_id,
                    retry=retry,
                )
                data_lines, event, event_id, retry = [], None, None, None
            continue

        if line.startswith(":"):
            # Comments/keep-alives are forwarded immediately, never buffered.
            yield SSEEvent(comment=line[1:].lstrip())
            continue

        field, _, value = line.partition(":")
        if value.startswith(" "):
            value = value[1:]

        if field == "data":
            data_lines.append(value)
        elif field == "event":
            event = value
        elif field == "id":
            event_id = value
        elif field == "retry":
            retry = value

    # Stream ended without a final blank line.
    if data_lines or event or event_id or retry:
        yield SSEEvent(
            data="\n".join(data_lines) if data_lines else None,
            event=event,
            id=event_id,
            retry=retry,
        )


def format_sse_data(data: str) -> str:
    return f"data: {data}\n\n"


def format_sse_comment(comment: str) -> str:
    return f": {comment}\n\n"
