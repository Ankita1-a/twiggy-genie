import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "./api";
import { Auth } from "./components/Auth";
import { Bill } from "./components/Bill";
import { Chat } from "./components/Chat";
import { ConnectDialog } from "./components/ConnectDialog";
import { Logo } from "./components/Logo";
import { ProfileDialog } from "./components/ProfileDialog";
import type { Cart, Profile } from "./types";

export function App() {
  const [profile, setProfile] = useState<Profile | null>();
  const [problem, setProblem] = useState("");

  const load = useCallback(() => {
    setProblem("");
    api<Profile>("/me")
      .then(setProfile)
      .catch((error: ApiError) =>
        error.status === 401 ? setProfile(null) : setProblem(error.message),
      );
  }, []);
  useEffect(load, [load]);

  if (problem) {
    return (
      <main className="waiting">
        <Logo />
        <p>{problem}</p>
        <button className="button" onClick={load}>
          Try again
        </button>
      </main>
    );
  }
  if (profile === undefined) {
    return (
      <main className="waiting">
        <Logo />
        <p>Opening the kitchen…</p>
      </main>
    );
  }
  if (profile === null) return <Auth onDone={setProfile} />;
  return <Home profile={profile} onProfile={setProfile} />;
}

type Open = "profile" | "connect" | null;

function Home({ profile, onProfile }: { profile: Profile; onProfile: (p: Profile | null) => void }) {
  const [cart, setCart] = useState<Cart | null>(null);
  const [open, setOpen] = useState<Open>(null);
  const [chatNumber, setChatNumber] = useState(0);

  const refreshCart = useCallback(() => {
    api<Cart>("/cart").then(setCart, () => {});
  }, []);
  useEffect(refreshCart, [refreshCart, profile]);

  async function newChat() {
    await api("/chat", "DELETE");
    setChatNumber((n) => n + 1);
  }

  async function logOut() {
    await api("/auth/logout", "POST").catch(() => {});
    onProfile(null);
  }

  return (
    <div className="home">
      <header className="bar">
        <Logo />
        <nav>
          <button onClick={newChat}>New chat</button>
          <button onClick={() => setOpen("connect")}>Connect an assistant</button>
          <button onClick={() => setOpen("profile")}>{profile.name.split(" ")[0]}’s profile</button>
        </nav>
      </header>
      <Chat key={chatNumber} cart={cart} onCart={setCart} />
      <Bill cart={cart} onCart={setCart} onRefresh={refreshCart} />
      {open === "profile" && (
        <ProfileDialog
          profile={profile}
          onSaved={onProfile}
          onLogOut={logOut}
          onClose={() => setOpen(null)}
        />
      )}
      {open === "connect" && <ConnectDialog onClose={() => setOpen(null)} />}
    </div>
  );
}
