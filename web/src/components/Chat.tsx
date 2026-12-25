import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { type ApiError, api, loadChat, sendMessage } from "../api";
import type { Cart, ChatEvent, Entry, Suggestions } from "../types";
import { canListen, canSpeak, speak, stopSpeaking, useListening } from "../voice";
import { Message } from "./Message";

export function Chat({ cart, onCart }: { cart: Cart | null; onCart: (cart: Cart) => void }) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [suggestions, setSuggestions] = useState<Suggestions | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [readAloud, setReadAloud] = useState(false);
  const [language, setLanguage] = useState("en-IN");
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    loadChat().then(setEntries, () => {});
    api<Suggestions>("/suggestions").then(setSuggestions, () => {});
  }, []);
  useEffect(() => {
    if (entries.length) end.current?.scrollIntoView({ block: "end" });
  }, [entries]);

  const send = useCallback(
    async (text: string, spoken = false) => {
      text = text.trim();
      if (!text || busy) return;
      stopSpeaking();
      setDraft("");
      setBusy(true);
      setEntries((all) => [
        ...all,
        { role: "user", text, trace: [] },
        { role: "assistant", text: "", trace: [] },
      ]);
      let reply = "";
      const update = (change: (entry: Entry) => Entry) =>
        setEntries((all) => [...all.slice(0, -1), change(all[all.length - 1])]);
      try {
        await sendMessage(text, (event) => {
          if (event.type === "text") reply += event.delta;
          if (event.type === "cart") onCart(event.cart);
          update((entry) => apply(entry, event));
        });
      } catch (error) {
        update((entry) => ({ ...entry, error: (error as ApiError).message }));
      }
      setBusy(false);
      if (reply && (spoken || readAloud)) speak(reply);
      if (!spoken) input.current?.focus();
    },
    [busy, onCart, readAloud],
  );

  const voice = useListening(setDraft, (text) => send(text, true));

  function submit(event: FormEvent) {
    event.preventDefault();
    send(draft);
  }

  return (
    <main className="chat">
      <div className="scroll">
        {entries.length === 0 && suggestions && <Welcome {...suggestions} onPick={send} />}
        <div role="log" aria-live="polite" aria-busy={busy}>
          {entries.map((entry, index) => {
            const isLast = index === entries.length - 1;
            return (
              <Message
                key={index}
                entry={entry}
                thinking={isLast && busy}
                cartTotal={cart?.total}
                onAnswer={isLast && !busy ? send : undefined}
              />
            );
          })}
        </div>
        <div ref={end} className="end" />
      </div>
      <form className="composer" onSubmit={submit}>
        {voice.problem && (
          <p className="problem" role="alert">
            {voice.problem}
          </p>
        )}
        <div className="field">
          <textarea
            ref={input}
            rows={1}
            maxLength={1000}
            value={draft}
            aria-label="Message to Genie"
            placeholder={voice.listening ? "Listening…" : "Kuch teekha?"}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                submit(event);
              }
            }}
          />
          {canListen && (
            <button
              type="button"
              className={voice.listening ? "mic on" : "mic"}
              aria-pressed={voice.listening}
              onClick={() => (voice.listening ? voice.stop() : voice.start(language))}
            >
              {voice.listening ? "Stop" : "Speak"}
            </button>
          )}
          <button className="button" disabled={busy || !draft.trim()}>
            Send
          </button>
        </div>
        <div className="options">
          {canListen && (
            <label>
              I will speak{" "}
              <select value={language} onChange={(event) => setLanguage(event.target.value)}>
                <option value="en-IN">English or Hinglish</option>
                <option value="hi-IN">Hindi</option>
              </select>
            </label>
          )}
          {canSpeak && (
            <label>
              <input
                type="checkbox"
                checked={readAloud}
                onChange={(event) => {
                  setReadAloud(event.target.checked);
                  stopSpeaking();
                }}
              />{" "}
              Read replies aloud
            </label>
          )}
        </div>
      </form>
    </main>
  );
}

/** Add one event from the stream to Genie's current reply. */
function apply(entry: Entry, event: ChatEvent): Entry {
  switch (event.type) {
    case "text":
      return { ...entry, text: entry.text + event.delta };
    case "tool": {
      const { type: _, ...step } = event;
      const known = entry.trace.some((t) => t.id === step.id);
      return {
        ...entry,
        trace: known ? entry.trace.map((t) => (t.id === step.id ? step : t)) : [...entry.trace, step],
      };
    }
    case "preview":
      return { ...entry, preview: event.preview };
    case "order":
      return { ...entry, order: event.order };
    case "error":
      return { ...entry, error: event.message };
    default:
      return entry;
  }
}

function Welcome(props: Suggestions & { onPick: (text: string) => void }) {
  return (
    <section className="welcome">
      <h1>{props.greeting}</h1>
      <div className="starters">
        {props.usuals.map((usual) => (
          <button
            key={usual.dish_id}
            className="usual"
            onClick={() => props.onPick(`My usual ${usual.name} from ${usual.restaurant_name}`)}
          >
            Your usual: {usual.name}
            <small>
              {usual.restaurant_name}, ₹{usual.price}
            </small>
          </button>
        ))}
        {props.prompts.map((prompt) => (
          <button key={prompt} onClick={() => props.onPick(prompt)}>
            {prompt}
          </button>
        ))}
      </div>
    </section>
  );
}
