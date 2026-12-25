import { type FormEvent, useState } from "react";

import { type ApiError, api } from "../api";
import type { Profile } from "../types";
import { Logo } from "./Logo";
import { ProfileFields, readProfile } from "./ProfileFields";

export function Auth({ onDone }: { onDone: (profile: Profile) => void }) {
  const [isNew, setIsNew] = useState(true);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const login = { email: form.get("email"), password: form.get("password") };
    setBusy(true);
    setProblem("");
    try {
      if (isNew) {
        const { location, ...rest } = readProfile(form);
        onDone(await api("/auth/signup", "POST", { ...login, ...rest, ...location }));
      } else {
        onDone(await api("/auth/login", "POST", login));
      }
    } catch (error) {
      setProblem((error as ApiError).message);
      setBusy(false);
    }
  }

  return (
    <div className="auth">
      <section className="pitch">
        <Logo />
        <h1>Say what you feel like eating.</h1>
        <blockquote>“Something spicy under ₹300, in 30 minutes, no peanuts.”</blockquote>
        <p>
          Genie finds it, fills your cart and shows you the bill. It keeps to your diet and allergies
          every time, and orders only after you say yes.
        </p>
        <p lang="hi">हिंदी या Hinglish में भी बोल सकते हैं।</p>
      </section>
      <form onSubmit={submit}>
        <h2>{isNew ? "Create your account" : "Log in"}</h2>
        <label>
          Email
          <input name="email" type="email" required autoComplete="email" />
        </label>
        <label>
          Password{isNew && " (at least 8 characters)"}
          <input
            name="password"
            type="password"
            required
            minLength={isNew ? 8 : 1}
            maxLength={128}
            autoComplete={isNew ? "new-password" : "current-password"}
          />
        </label>
        {isNew && <ProfileFields />}
        {problem && (
          <p className="problem" role="alert">
            {problem}
          </p>
        )}
        <button className="button" disabled={busy}>
          {isNew ? "Create account" : "Log in"}
        </button>
        <p className="switch">
          {isNew ? "Already have an account?" : "New to Twiggy?"}{" "}
          <button
            type="button"
            className="link"
            onClick={() => {
              setIsNew(!isNew);
              setProblem("");
            }}
          >
            {isNew ? "Log in" : "Create an account"}
          </button>
        </p>
      </form>
    </div>
  );
}
