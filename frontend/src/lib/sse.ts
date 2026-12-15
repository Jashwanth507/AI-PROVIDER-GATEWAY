/**
 * Minimal, spec-shaped Server-Sent Events parser.
 *
 * Handles event blocks split across arbitrary chunk boundaries, `\n` or
 * `\r\n` line endings, multi-line `data:` fields, comments and `event:`
 * names. Returns plain objects; callers decide what `data` means.
 */

export interface SSEEvent {
  event?: string;
  data: string;
  id?: string;
}

function parseBlock(raw: string): SSEEvent | null {
  const data: string[] = [];
  let event: string | undefined;
  let id: string | undefined;
  for (const line of raw.split(/\r?\n/)) {
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "data") data.push(value);
    else if (field === "event") event = value;
    else if (field === "id") id = value;
  }
  if (data.length === 0) return null;
  return { event, data: data.join("\n"), id };
}

export async function* parseSSE(
  stream: ReadableStream<Uint8Array>,
): AsyncGenerator<SSEEvent> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      for (;;) {
        const match = /\r?\n\r?\n/.exec(buffer);
        if (!match) break;
        const block = buffer.slice(0, match.index);
        buffer = buffer.slice(match.index + match[0].length);
        const event = parseBlock(block);
        if (event) yield event;
      }
    }
    buffer += decoder.decode();
    const event = parseBlock(buffer);
    if (event) yield event;
  } finally {
    reader.releaseLock();
  }
}
