/**
 * Consumes a gateway SSE stream for the three supported APIs and reports a
 * structured outcome. Extracted from the playground so the "stream breaks
 * halfway" behaviour is unit-testable without UI.
 */

import { parseSSE } from "@/lib/sse";

export type GatewayApiKind = "chat" | "responses" | "messages";

export interface StreamUsage {
  inputTokens?: number;
  outputTokens?: number;
  totalTokens?: number;
}

export interface StreamOutcome {
  /** True only when the protocol's terminal marker was received. */
  terminal: boolean;
  chunks: number;
  usage: StreamUsage | null;
  errorMessage: string | null;
}

function readUsage(parsed: Record<string, unknown>, current: StreamUsage | null): StreamUsage | null {
  const usage =
    (parsed.usage as Record<string, number> | undefined) ??
    ((parsed.message as Record<string, unknown> | undefined)?.usage as Record<string, number> | undefined) ??
    ((parsed.response as Record<string, unknown> | undefined)?.usage as Record<string, number> | undefined);
  if (!usage) return current;
  return {
    inputTokens: usage.input_tokens ?? usage.prompt_tokens ?? current?.inputTokens,
    outputTokens: usage.output_tokens ?? usage.completion_tokens ?? current?.outputTokens,
    totalTokens: usage.total_tokens ?? current?.totalTokens,
  };
}

function extractDelta(kind: GatewayApiKind, parsed: Record<string, unknown>): string {
  if (kind === "chat") {
    const choices = parsed.choices as Array<{ delta?: { content?: string } }> | undefined;
    return choices?.[0]?.delta?.content ?? "";
  }
  if (kind === "responses") {
    return parsed.type === "response.output_text.delta" ? String(parsed.delta ?? "") : "";
  }
  const delta = parsed.delta as { text?: string } | undefined;
  return parsed.type === "content_block_delta" ? (delta?.text ?? "") : "";
}

export async function consumeGatewayStream(
  kind: GatewayApiKind,
  stream: ReadableStream<Uint8Array>,
  onDelta: (text: string) => void,
): Promise<StreamOutcome> {
  let terminal = false;
  let chunks = 0;
  let usage: StreamUsage | null = null;
  let errorMessage: string | null = null;

  for await (const event of parseSSE(stream)) {
    chunks += 1;
    const data = event.data;
    if (kind === "chat" && data.trim() === "[DONE]") {
      terminal = true;
      break;
    }
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(data) as Record<string, unknown>;
    } catch {
      continue;
    }

    const error = parsed.error as { message?: string } | string | undefined;
    if (error) {
      errorMessage = typeof error === "string" ? error : (error.message ?? "Provider error");
      break;
    }

    usage = readUsage(parsed, usage);
    const delta = extractDelta(kind, parsed);
    if (delta) onDelta(delta);

    if (kind === "responses" && parsed.type === "response.completed") terminal = true;
    if (kind === "responses" && parsed.type === "response.failed") {
      const response = parsed.response as { error?: { message?: string } } | undefined;
      errorMessage = response?.error?.message ?? "Response failed";
      break;
    }
    if (kind === "messages" && parsed.type === "message_stop") terminal = true;
    if (kind === "messages" && parsed.type === "error") {
      const inner = parsed.error as { message?: string } | undefined;
      errorMessage = inner?.message ?? "Message failed";
      break;
    }
    if (terminal) break;
  }

  return { terminal, chunks, usage, errorMessage };
}
