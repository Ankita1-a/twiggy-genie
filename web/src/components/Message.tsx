import { Fragment, useEffect, useState } from "react";

import { api } from "../api";
import type { Entry, Order, Preview, Status, Trace } from "../types";
import { VegMark } from "./marks";

interface Props {
  entry: Entry;
  thinking: boolean;
  cartTotal?: number;
  onAnswer?: (text: string) => void; // only on the latest message
}

export function Message({ entry, thinking, cartTotal, onAnswer }: Props) {
  if (entry.role === "user") return <p className="mine">{entry.text}</p>;
  return (
    <article className="genie">
      {entry.trace.length > 0 && <Steps trace={entry.trace} />}
      <Text text={entry.text} />
      {thinking && !entry.text.trim() && <p className="thinking">Genie is looking…</p>}
      {entry.preview && (
        <PreviewCard
          preview={entry.preview}
          changed={cartTotal !== entry.preview.total}
          onAnswer={onAnswer}
        />
      )}
      {entry.order && <OrderCard order={entry.order} />}
      {entry.error && (
        <p className="problem" role="alert">
          {entry.error}
        </p>
      )}
    </article>
  );
}

/** Paragraphs and **bold**, the only formatting Genie uses. React escapes everything else. */
function Text({ text }: { text: string }) {
  const paragraphs = text.split(/\n{2,}/).map((p) => p.trim()).filter(Boolean);
  return paragraphs.map((paragraph, index) => (
    <p key={index}>
      {paragraph.split("**").map((part, i) => (
        <Fragment key={i}>{i % 2 ? <strong>{part}</strong> : part}</Fragment>
      ))}
    </p>
  ));
}

const TOOL_NAMES: Record<string, string> = {
  search_restaurants: "Searched",
  get_menu: "Read the menu",
  add_to_cart: "Added to cart",
  update_cart_item: "Changed the cart",
  view_cart: "Checked the cart",
  preview_order: "Prepared the bill",
  place_order: "Placed the order",
  track_order: "Checked the order",
  cancel_order: "Cancelled the order",
};

function Steps({ trace }: { trace: Trace[] }) {
  return (
    <ol className="steps">
      {trace.map((step) => (
        <li key={step.id} className={step.status}>
          <details>
            <summary>
              <strong>
                {step.status === "refused" ? "Refused: " : ""}
                {TOOL_NAMES[step.name] ?? step.name}
              </strong>{" "}
              {step.status === "running" ? "…" : step.summary}
            </summary>
            <code>
              {step.name}({JSON.stringify(step.args)}){step.ms !== undefined && ` took ${step.ms} ms`}
            </code>
          </details>
        </li>
      ))}
    </ol>
  );
}

interface PreviewProps {
  preview: Preview;
  changed: boolean; // the cart is not what this bill says any more
  onAnswer?: (text: string) => void;
}

function PreviewCard({ preview, changed, onAnswer }: PreviewProps) {
  return (
    <section className="card">
      <h3>{preview.restaurant_name}</h3>
      <ul>
        {preview.items.map((item) => (
          <li key={item.dish_id}>
            <VegMark type={item.veg_type} />
            <span>
              {item.quantity} × {item.name}
            </span>
            <span className="price">₹{item.line_total}</span>
          </li>
        ))}
      </ul>
      <p className="total">
        <span>Total</span>
        <strong>₹{preview.total}</strong>
      </p>
      <p>
        To {preview.address}, in about {preview.eta_minutes} minutes.
      </p>
      {preview.reasons.map((reason) => (
        <p className="note" key={reason}>
          {reason} Genie will ask you twice.
        </p>
      ))}
      {preview.unverified_allergens.length > 0 && (
        <p className="problem">
          The menu does not say whether dishes contain {preview.unverified_allergens.join(" or ")}. Check
          with the restaurant.
        </p>
      )}
      {onAnswer && (
        <div className="actions">
          {/* For a changed cart the server answers a yes with the new bill, not an order. */}
          <button className="button" onClick={() => onAnswer("Yes")}>
            {changed ? "Your cart changed. See the new bill" : `Yes, order for ₹${preview.total}`}
          </button>
          <button className="quiet" onClick={() => onAnswer("No")}>
            Not now
          </button>
        </div>
      )}
    </section>
  );
}

const STAGES: [Status, string][] = [
  ["PLACED", "Placed"],
  ["ACCEPTED", "Accepted"],
  ["PREPARING", "Cooking"],
  ["OUT_FOR_DELIVERY", "On the way"],
  ["DELIVERED", "Delivered"],
];

/** Follows the order live: the server pushes every change. */
function OrderCard({ order: first }: { order: Order }) {
  const [order, setOrder] = useState(first);
  useEffect(() => {
    if (first.status === "DELIVERED" || first.status === "CANCELLED") return;
    const source = new EventSource(`/api/orders/${first.order_id}/events`);
    source.onmessage = (event) => {
      const next: Order = JSON.parse(event.data).order;
      setOrder(next);
      if (next.status === "DELIVERED" || next.status === "CANCELLED") source.close();
    };
    return () => source.close();
  }, [first.order_id, first.status]);

  const now = STAGES.findIndex(([status]) => status === order.status);
  const cancelled = order.status === "CANCELLED";
  return (
    <section className="card order">
      <h3>{order.restaurant_name}</h3>
      <p>
        {order.items.map((item) => `${item.quantity} × ${item.name}`).join(", ")}, ₹{order.total}
      </p>
      {cancelled ? (
        <p className="stamp">Cancelled</p>
      ) : (
        <ol className="stages" aria-label="Order progress">
          {STAGES.map(([status, label], index) => (
            <li
              key={status}
              className={index <= now ? "reached" : ""}
              aria-current={index === now ? "step" : undefined}
            >
              {label}
            </li>
          ))}
        </ol>
      )}
      <p className="note">
        Order {order.order_id}
        {order.can_cancel && (
          <button
            className="link"
            onClick={() =>
              api<Order>(`/orders/${order.order_id}/cancel`, "POST").then(setOrder, () => {})
            }
          >
            Cancel order
          </button>
        )}
      </p>
    </section>
  );
}
