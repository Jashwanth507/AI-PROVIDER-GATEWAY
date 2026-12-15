import { parseSSE, type SSEEvent } from "@/lib/sse";

function streamFrom(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

async function collect(chunks: string[]): Promise<SSEEvent[]> {
  const events: SSEEvent[] = [];
  for await (const event of parseSSE(streamFrom(chunks))) events.push(event);
  return events;
}

describe("parseSSE", () => {
  it("parses a single data event", async () => {
    expect(await collect(["data: hello\n\n"])).toEqual([{ event: undefined, data: "hello", id: undefined }]);
  });

  it("joins multi-line data fields with newlines", async () => {
    const events = await collect(["data: line1\ndata: line2\n\n"]);
    expect(events[0].data).toBe("line1\nline2");
  });

  it("handles events split across chunk boundaries", async () => {
    const events = await collect(["da", "ta: par", "tial\n", "\n"]);
    expect(events).toEqual([{ event: undefined, data: "partial", id: undefined }]);
  });

  it("handles CRLF line endings", async () => {
    const events = await collect(["event: delta\r\ndata: {\"a\":1}\r\n\r\n"]);
    expect(events[0]).toMatchObject({ event: "delta", data: '{"a":1}' });
  });

  it("ignores comments and empty fields", async () => {
    const events = await collect([": keep-alive\n\ndata: x\n\n"]);
    expect(events).toHaveLength(1);
    expect(events[0].data).toBe("x");
  });

  it("passes [DONE] through as data", async () => {
    const events = await collect(["data: [DONE]\n\n"]);
    expect(events[0].data).toBe("[DONE]");
  });

  it("emits a trailing block without a final blank line", async () => {
    const events = await collect(["data: last"]);
    expect(events).toEqual([{ event: undefined, data: "last", id: undefined }]);
  });

  it("parses several events from one chunk", async () => {
    const events = await collect(["data: a\n\ndata: b\n\ndata: c\n\n"]);
    expect(events.map((event) => event.data)).toEqual(["a", "b", "c"]);
  });
});
