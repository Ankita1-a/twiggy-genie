import { useEffect, useState } from "react";

import { type ApiError, api } from "../api";
import type { Cart, Group } from "../types";
import { CopyButton } from "./CopyButton";
import { Spice, VegMark } from "./marks";

interface Props {
  cart: Cart | null;
  onCart: (cart: Cart) => void;
  onRefresh: () => void;
}

/** The cart, always in view, printed like a restaurant bill. */
export function Bill({ cart, onCart, onRefresh }: Props) {
  const [open, setOpen] = useState(false); // only matters on a phone
  const [problem, setProblem] = useState("");
  const count = cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0;

  async function change(request: Promise<Cart>) {
    try {
      onCart(await request);
      setProblem("");
    } catch (error) {
      setProblem((error as ApiError).message);
    }
  }

  return (
    <aside className={open ? "bill open" : "bill"} aria-label="Your cart">
      <button className="bill-tab" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span>{count ? `${count} in your cart` : "Your cart is empty"}</span>
        <strong>{count ? `₹${cart?.total}` : ""}</strong>
      </button>
      <div className="slip">
        {!cart?.items.length ? (
          <div className="empty">
            <h2>Your bill</h2>
            <p>Nothing here yet. Tell Genie what you feel like, and it fills this in as it goes.</p>
          </div>
        ) : (
          <>
            <header>
              <h2>{cart.restaurant_name}</h2>
              <p>Arrives in about {cart.eta_minutes} minutes</p>
            </header>
            <ul>
              {cart.items.map((item) => (
                <li key={item.dish_id}>
                  <VegMark type={item.veg_type} />
                  <span className="dish">
                    {item.name} <Spice level={item.spice_level} />
                    <span className="stepper">
                      <button
                        aria-label={`One less ${item.name}`}
                        onClick={() => change(setQuantity(item.dish_id, item.quantity - 1))}
                      >
                        −
                      </button>
                      <output>{item.quantity}</output>
                      <button
                        aria-label={`One more ${item.name}`}
                        onClick={() => change(setQuantity(item.dish_id, item.quantity + 1))}
                      >
                        +
                      </button>
                    </span>
                  </span>
                  <span className="price">₹{item.line_total}</span>
                </li>
              ))}
            </ul>
            <p className="total">
              <span>Total</span>
              <strong>₹{cart.total}</strong>
            </p>
            {cart.limits.max_total && (
              <p className="note">Your limit for this order is ₹{cart.limits.max_total}.</p>
            )}
            {[...cart.problems, problem].filter(Boolean).map((text) => (
              <p className="problem" role="alert" key={text}>
                {text}
              </p>
            ))}
            <GroupLink key={cart.restaurant_id} onChange={onRefresh} />
            <button className="link" onClick={() => change(api<Cart>("/cart", "DELETE"))}>
              Empty the cart
            </button>
          </>
        )}
      </div>
    </aside>
  );
}

function setQuantity(dishId: string, quantity: number) {
  return api<Cart>(`/cart/items/${dishId}`, "PUT", { quantity });
}

function GroupLink({ onChange }: { onChange: () => void }) {
  const [group, setGroup] = useState<Group | null>(null);
  const added = group?.items.length ?? 0;

  useEffect(() => void api<Group | null>("/group").then(setGroup, () => {}), []);
  useEffect(() => {
    if (!group) return;
    const timer = setInterval(() => {
      if (!document.hidden) api<Group | null>("/group").then(setGroup, () => {});
    }, 4000);
    return () => clearInterval(timer);
  }, [group?.group_id]);
  useEffect(() => {
    if (added) onChange();
  }, [added, onChange]);

  if (!group) {
    return (
      <button className="quiet" onClick={() => api<Group>("/group", "POST").then(setGroup, () => {})}>
        Order with friends
      </button>
    );
  }
  const link = `${location.origin}/g/${group.group_id}`;
  return (
    <div className="group">
      <p>Send this link. Friends can add dishes from {group.restaurant.name}; only you can order.</p>
      <p className="copyline">
        <code>{link}</code>
        <CopyButton text={link} />
      </p>
      <ul>
        {group.items.map((item, index) => (
          <li key={index}>
            {item.guest_name} added {item.quantity} {item.dish_name}
          </li>
        ))}
      </ul>
      <button
        className="link"
        onClick={() => api("/group", "DELETE").then(() => setGroup(null), () => {})}
      >
        Stop sharing
      </button>
    </div>
  );
}
