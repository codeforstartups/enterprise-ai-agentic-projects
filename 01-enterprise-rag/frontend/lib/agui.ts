// Client-side AG-UI event types + a tiny line-delimited JSON stream reader.
export type Citation = {
  marker: number;
  document: string;
  s3_uri: string;
  score: number;
  snippet: string;
  metadata?: Record<string, unknown>;
};

export type AguiEvent =
  | { type: "RUN_STARTED" }
  | { type: "TEXT_MESSAGE_START"; messageId: string }
  | { type: "TEXT_MESSAGE_CONTENT"; delta: string }
  | { type: "TEXT_MESSAGE_END" }
  | { type: "CUSTOM"; name: string; value: unknown }
  | { type: "RUN_FINISHED" }
  | { type: "RUN_ERROR"; message: string };

// Reads a ReadableStream of newline-delimited JSON events, calling onEvent per event.
export async function readEventStream(
  res: Response,
  onEvent: (e: AguiEvent) => void
): Promise<void> {
  const reader = res.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let nl: number;
    while ((nl = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, nl).trim();
      buffer = buffer.slice(nl + 1);
      if (!line) continue;
      try {
        onEvent(JSON.parse(line) as AguiEvent);
      } catch {
        // ignore partial/non-JSON keepalive lines
      }
    }
  }
}
