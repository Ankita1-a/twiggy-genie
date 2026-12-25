import type { ChatEvent, Entry, Order, Preview, Trace } from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

async function toError(response: Response): Promise<ApiError> {
  const body = await response.json().catch(() => null);
  const error = body?.error;
  if (error?.fields?.length) {
    const first = error.fields[0];
    const field = String(first.field).split(".").pop()?.replaceAll("_", " ");
    const reason = String(first.message).replace("Value error, ", "");
    return new ApiError(response.status, error.code, `Check the ${field}: ${reason}.`);
  }
  return new ApiError(
    response.status,
    error?.code ?? "UNREACHABLE",
    error?.message ?? "Twiggy is waking up. Try again in half a minute.",
  );
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "OFFLINE", "Twiggy did not answer. Check your connection and try again.");
  }
  if (!response.ok) throw await toError(response);
  return response.status === 204 ? (undefined as T) : response.json();
}

/** Send a message and hand over each event as it arrives. */
export async function sendMessage(message: string, onEvent: (event: ChatEvent) => void) {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message }),
  });
  if (!response.ok || !response.body) throw await toError(response);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let waiting = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    const parts = (waiting + value).split("\n\n");
    waiting = parts.pop() ?? "";
    for (const part of parts) {
      if (part.startsWith("data: ")) onEvent(JSON.parse(part.slice(6)));
    }
  }
}

interface SavedMessage {
  role: "user" | "assistant";
  text: string;
  trace?: Trace[];
  card?: { preview?: Preview; order?: Order };
}

/** The saved conversation, with everything Genie did for one message joined together. */
export async function loadChat(): Promise<Entry[]> {
  const { messages } = await api<{ messages: SavedMessage[] }>("/chat");
  const entries: Entry[] = [];
  for (const { role, text, trace = [], card } of messages) {
    const last = entries.at(-1);
    if (role === "assistant" && last?.role === "assistant") {
      last.text += `\n\n${text}`;
      last.trace.push(...trace);
      Object.assign(last, card);
    } else {
      entries.push({ role, text, trace: [...trace], ...card });
    }
  }
  return entries;
}
