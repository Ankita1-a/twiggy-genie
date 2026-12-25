import type { VegType } from "../types";

const LABEL: Record<VegType, string> = { veg: "Veg", egg: "Contains egg", nonveg: "Non-veg" };

/** The mark printed on food packets in India: a green dot, or a brown triangle. */
export function VegMark({ type }: { type: VegType }) {
  return (
    <svg className={`mark mark-${type}`} viewBox="0 0 16 16" role="img" aria-label={LABEL[type]}>
      <rect x="1" y="1" width="14" height="14" rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.6" />
      {type === "veg" && <circle cx="8" cy="8" r="3.6" fill="currentColor" />}
      {type === "egg" && <ellipse cx="8" cy="8.300" rx="3" ry="3.900" fill="currentColor" />}
      {type === "nonveg" && <path d="M8 4.200 12 11.600H4Z" fill="currentColor" />}
    </svg>
  );
}

export function Spice({ level }: { level: number }) {
  if (level < 3) return null;
  return <span className="spice">{level === 5 ? "Very spicy" : "Spicy"}</span>;
}
