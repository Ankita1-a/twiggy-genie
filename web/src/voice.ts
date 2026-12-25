import { useEffect, useRef, useState } from "react";

interface Recognition extends EventTarget {
  lang: string;
  interimResults: boolean;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onend: (() => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  start(): void;
  stop(): void;
}

type Browser = { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };
const browser = window as unknown as Browser;
const Recogniser = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;

export const canListen = Boolean(Recogniser);
export const canSpeak = "speechSynthesis" in window;

/** Speech in: shows words as they are heard, then calls onDone with the whole sentence. */
export function useListening(onWords: (text: string) => void, onDone: (text: string) => void) {
  const [listening, setListening] = useState(false);
  const [problem, setProblem] = useState("");
  const active = useRef<Recognition | null>(null);
  useEffect(() => () => active.current?.stop(), []);

  function start(language: string) {
    if (!Recogniser) return;
    stopSpeaking();
    let heard = "";
    const recogniser = new Recogniser();
    recogniser.lang = language;
    recogniser.interimResults = true;
    recogniser.onresult = (event) => {
      heard = Array.from(event.results, (result) => result[0].transcript).join("");
      onWords(heard);
    };
    recogniser.onerror = (event) => {
      if (event.error === "not-allowed") {
        setProblem("Allow the microphone in your browser's settings to speak to Genie.");
      } else if (event.error !== "no-speech" && event.error !== "aborted") {
        setProblem("I could not hear that. Try again, or type it.");
      }
    };
    recogniser.onend = () => {
      setListening(false);
      active.current = null;
      if (heard.trim()) onDone(heard.trim());
    };
    active.current = recogniser;
    setProblem("");
    setListening(true);
    recogniser.start();
  }

  return { listening, problem, start, stop: () => active.current?.stop() };
}

/** Speech out, in Hindi if the reply is written in Hindi. */
export function speak(text: string) {
  if (!canSpeak) return;
  stopSpeaking();
  const words = new SpeechSynthesisUtterance(text.replaceAll("**", "").replaceAll("₹", "rupees "));
  words.lang = /[\u0900-\u097F]/.test(text) ? "hi-IN" : "en-IN";
  speechSynthesis.speak(words);
}

export function stopSpeaking() {
  if (canSpeak) speechSynthesis.cancel();
}
