import { type FormEvent, useEffect, useState } from "react";

import { type ApiError, api } from "../api";
import type { McpToken } from "../types";
import { CopyButton } from "./CopyButton";
import { Dialog } from "./Dialog";

export function ConnectDialog({ onClose }: { onClose: () => void }) {
  const [tokens, setTokens] = useState<McpToken[]>([]);
  const [fresh, setFresh] = useState("");
  const [problem, setProblem] = useState("");
  const url = `${location.origin}/mcp`;

  const load = () => api<McpToken[]>("/me/tokens").then(setTokens, () => {});
  useEffect(() => void load(), []);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const label = String(new FormData(event.currentTarget).get("label")).trim();
    try {
      setFresh((await api<{ token: string }>("/me/tokens", "POST", { label })).token);
      load();
    } catch (error) {
      setProblem((error as ApiError).message);
    }
  }

  async function revoke(id: string) {
    await api(`/me/tokens/${id}`, "DELETE").catch(() => {});
    load();
  }

  const config = JSON.stringify(
    { mcpServers: { twiggy: { url, headers: { Authorization: `Bearer ${fresh}` } } } },
    null,
    2,
  );

  return (
    <Dialog title="Connect an assistant" onClose={onClose}>
      <p>
        Order from Cursor, Claude or any other assistant that supports MCP. It acts as you, with your
        diet, allergies and budget.
      </p>
      <p className="copyline">
        <code>{url}</code>
        <CopyButton text={url} />
      </p>
      {fresh ? (
        <>
          <p>
            <strong>Copy this now.</strong> The token is not shown again. This is the setup for Cursor;
            other assistants need the same address and header.
          </p>
          <pre>{config}</pre>
          <div className="actions">
            <CopyButton text={config} label="Copy setup" />
            <CopyButton text={fresh} label="Copy only the token" />
          </div>
        </>
      ) : (
        <form className="inline" onSubmit={create}>
          <label>
            Which assistant is it for?
            <input name="label" required maxLength={80} defaultValue="Cursor" />
          </label>
          <button className="button">Create token</button>
        </form>
      )}
      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}
      {tokens.length > 0 && (
        <ul className="tokens">
          {tokens.map((token) => (
            <li key={token.id}>
              <span>
                {token.label}
                <small> until {new Date(token.expires_at).toLocaleDateString("en-IN")}</small>
              </span>
              <button className="quiet" onClick={() => revoke(token.id)}>
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
    </Dialog>
  );
}
