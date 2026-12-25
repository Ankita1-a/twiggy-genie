import { type FormEvent, useState } from "react";

import { type ApiError, api } from "../api";
import type { Profile } from "../types";
import { Dialog } from "./Dialog";
import { ProfileFields, readProfile } from "./ProfileFields";

interface Props {
  profile: Profile;
  onSaved: (profile: Profile) => void;
  onLogOut: () => void;
  onClose: () => void;
}

export function ProfileDialog({ profile, onSaved, onLogOut, onClose }: Props) {
  const [problem, setProblem] = useState("");

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      onSaved(await api("/me", "PATCH", readProfile(new FormData(event.currentTarget))));
      onClose();
    } catch (error) {
      setProblem((error as ApiError).message);
    }
  }

  return (
    <Dialog title="Your profile" onClose={onClose}>
      <form onSubmit={save}>
        <p>Genie follows these for every order. Chatting cannot switch them off.</p>
        <ProfileFields profile={profile} />
        {problem && (
          <p className="problem" role="alert">
            {problem}
          </p>
        )}
        <div className="actions">
          <button className="button">Save profile</button>
          <button type="button" className="quiet" onClick={onLogOut}>
            Log out
          </button>
        </div>
      </form>
    </Dialog>
  );
}
