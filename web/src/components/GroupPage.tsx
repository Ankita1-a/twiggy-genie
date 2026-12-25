import { useEffect, useState } from "react";

import { type ApiError, api } from "../api";
import type { Group, GroupDish } from "../types";
import { Logo } from "./Logo";
import { Spice, VegMark } from "./marks";

/** What a friend sees after opening a group order link. No account needed. */
export function GroupPage({ groupId }: { groupId: string }) {
  const [group, setGroup] = useState<Group | null>(null);
  const [name, setName] = useState("");
  const [problem, setProblem] = useState("");
  const [done, setDone] = useState("");

  useEffect(() => {
    api<Group>(`/groups/${groupId}`).then(setGroup, (error: ApiError) => setProblem(error.message));
  }, [groupId]);

  async function add(dish: GroupDish) {
    if (!name.trim()) {
      setProblem("Enter your name first, so your friend knows who added it.");
      document.getElementById("guest")?.focus();
      return;
    }
    try {
      const item = { guest_name: name, dish_id: dish.id, quantity: 1 };
      setGroup(await api<Group>(`/groups/${groupId}/items`, "POST", item));
      setDone(`Added ${dish.name}.`);
      setProblem("");
    } catch (error) {
      setProblem((error as ApiError).message);
      setDone("");
    }
  }

  if (!group) {
    return (
      <main className="waiting">
        <Logo />
        <p>{problem || "Opening the menu…"}</p>
      </main>
    );
  }
  return (
    <main className="guest">
      <Logo />
      <h1>
        {group.host_name} is ordering from {group.restaurant.name}
      </h1>
      {group.is_open ? (
        <>
          <p>Add what you want. {group.host_name} sees it at once and places the order.</p>
          <label className="who">
            Your name
            <input
              id="guest"
              value={name}
              maxLength={40}
              autoComplete="given-name"
              onChange={(event) => setName(event.target.value)}
            />
          </label>
          <p className={problem ? "problem" : "note"} role="status">
            {problem || done}
          </p>
          <ul className="menu">
            {group.dishes.map((dish) => (
              <li key={dish.id}>
                <VegMark type={dish.veg_type} />
                <span className="dish">
                  {dish.name} <Spice level={dish.spice_level} />
                  {dish.allergens.length > 0 && (
                    <small>Contains {dish.allergens.join(", ").replaceAll("_", " ")}</small>
                  )}
                </span>
                <span className="price">₹{dish.price}</span>
                <button className="quiet" onClick={() => add(dish)} aria-label={`Add ${dish.name}`}>
                  Add
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p>This group order has ended. Ask {group.host_name} for a new link.</p>
      )}
      {group.items.length > 0 && (
        <section>
          <h2>Added so far</h2>
          <ul>
            {group.items.map((item, index) => (
              <li key={index}>
                {item.guest_name}: {item.quantity} {item.dish_name}
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}
