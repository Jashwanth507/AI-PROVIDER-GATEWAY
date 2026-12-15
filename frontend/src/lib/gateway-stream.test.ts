import { consumeGatewayStream } from "@/lib/gateway-stream";

function streamFrom(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

function chatChunk(content: string, usage?: { prompt_tokens: number; completion_tokens: number; total_tokens: number }) {
  return `data: ${JSON.stringify({ choices: [{ delta: { content } }], ...(usage ? { usage } : {}) })}\n\n`;
}

describe("consumeGatewayStream", () => {
  it("collects chat deltas until [DONE]", async () => {
    let text = "";
    const outcome = await consumeGatewayStream(
      "chat",
      streamFrom([chatChunk("Hel"), chatChunk("lo"), "data: [DONE]\n\n"]),
      (delta) => (text += delta),
    );
    expect(text).toBe("Hello");
    expect(outcome.terminal).toBe(true);
    expect(outcome.errorMessage).toBeNull();
  });

  it("marks a stream that breaks halfway as not terminal but keeps partial text", async () => {
    let text = "";
    const outcome = await consumeGatewayStream(
      "chat",
      streamFrom([chatChunk("partial "), chatChunk("output")]),
      (delta) => (text += delta),
    );
    expect(text).toBe("partial output");
    expect(outcome.terminal).toBe(false);
  });

  it("captures usage from the final chat chunk", async () => {
    const outcome = await consumeGatewayStream(
      "chat",
      streamFrom([
        chatChunk("hi", { prompt_tokens: 11, completion_tokens: 1, total_tokens: 12 }),
        "data: [DONE]\n\n",
      ]),
      () => {},
    );
    expect(outcome.usage).toEqual({ inputTokens: 11, outputTokens: 1, totalTokens: 12 });
  });

  it("surfaces an error chunk", async () => {
    const outcome = await consumeGatewayStream(
      "chat",
      streamFrom([
        chatChunk("before"),
        `data: ${JSON.stringify({ error: { message: "stream_failed" } })}\n\n`,
      ]),
      () => {},
    );
    expect(outcome.errorMessage).toBe("stream_failed");
    expect(outcome.terminal).toBe(false);
  });

  it("parses Anthropic messages events", async () => {
    let text = "";
    const outcome = await consumeGatewayStream(
      "messages",
      streamFrom([
        `event: content_block_delta\ndata: ${JSON.stringify({ type: "content_block_delta", delta: { type: "text_delta", text: "Hi" } })}\n\n`,
        `event: content_block_delta\ndata: ${JSON.stringify({ type: "content_block_delta", delta: { type: "text_delta", text: " there" } })}\n\n`,
        `event: message_stop\ndata: ${JSON.stringify({ type: "message_stop" })}\n\n`,
      ]),
      (delta) => (text += delta),
    );
    expect(text).toBe("Hi there");
    expect(outcome.terminal).toBe(true);
  });

  it("parses Responses events and stops at response.completed", async () => {
    let text = "";
    const outcome = await consumeGatewayStream(
      "responses",
      streamFrom([
        `data: ${JSON.stringify({ type: "response.output_text.delta", delta: "Hi" })}\n\n`,
        `data: ${JSON.stringify({ type: "response.completed" })}\n\n`,
        `data: ${JSON.stringify({ type: "response.output_text.delta", delta: "ignored" })}\n\n`,
      ]),
      (delta) => (text += delta),
    );
    expect(text).toBe("Hi");
    expect(outcome.terminal).toBe(true);
  });
});
