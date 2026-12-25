export type VegType = "veg" | "egg" | "nonveg";
export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";

export interface Profile {
  id: string;
  email: string | null;
  name: string;
  city: string;
  address: string;
  diet: Diet;
  allergens: string[];
  default_budget: number | null;
}

export interface CartLine {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  spice_level: number;
  veg_type: VegType;
}

export interface Cart {
  restaurant_id: string | null;
  restaurant_name: string | null;
  items: CartLine[];
  total: number;
  eta_minutes: number | null;
  limits: { diet: Diet; allergens: string[]; max_total: number | null; budget: number | null };
  problems: string[];
}

export interface Preview {
  restaurant_name: string;
  items: CartLine[];
  total: number;
  address: string;
  eta_minutes: number;
  needs_second_confirmation: boolean;
  reasons: string[];
  unverified_allergens: string[];
}

export type Status =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export interface Order {
  order_id: string;
  status: Status;
  restaurant_name: string;
  items: { dish_id: string; name: string; quantity: number; unit_price: number }[];
  total: number;
  address: string;
  eta_minutes: number;
  placed_at: string;
  can_cancel: boolean;
}

export interface Trace {
  id: string;
  name: string;
  args: Record<string, unknown>;
  status: "running" | "ok" | "refused";
  summary?: string;
  ms?: number;
}

export interface Entry {
  role: "user" | "assistant";
  text: string;
  trace: Trace[];
  preview?: Preview;
  order?: Order;
  error?: string;
}

export interface Suggestions {
  greeting: string;
  usuals: { dish_id: string; name: string; price: number; restaurant_name: string }[];
  prompts: string[];
}

export interface GroupDish {
  id: string;
  name: string;
  price: number;
  spice_level: number;
  veg_type: VegType;
  allergens: string[];
  rating: number;
}

export interface Group {
  group_id: string;
  is_open: boolean;
  host_name: string;
  restaurant: { id: string; name: string; description: string; rating: number };
  items: { guest_name: string; dish_name: string; quantity: number }[];
  dishes: GroupDish[];
}

export interface McpToken {
  id: string;
  label: string;
  created_at: string;
  expires_at: string;
}

export type ChatEvent =
  | { type: "text"; delta: string }
  | ({ type: "tool" } & Trace)
  | { type: "cart"; cart: Cart }
  | { type: "preview"; preview: Preview }
  | { type: "order"; order: Order }
  | { type: "error"; message: string }
  | { type: "done"; stats: Record<string, unknown> };
