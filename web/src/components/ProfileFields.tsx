import type { Diet, Profile } from "../types";
import { VegMark } from "./marks";

const CITIES = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];
const DIETS: { value: Diet; label: string; mark: "veg" | "egg" | "nonveg" }[] = [
  { value: "veg", label: "Veg", mark: "veg" },
  { value: "jain", label: "Jain", mark: "veg" },
  { value: "eggetarian", label: "Eggetarian", mark: "egg" },
  { value: "nonveg", label: "Non-veg", mark: "nonveg" },
];
const ALLERGENS: [string, string][] = [
  ["peanut", "Peanut"],
  ["tree_nut", "Tree nuts"],
  ["dairy", "Dairy"],
  ["gluten", "Gluten"],
  ["soy", "Soy"],
  ["egg", "Egg"],
  ["shellfish", "Shellfish"],
];
const TRACKED = new Set(ALLERGENS.map(([value]) => value));

/** Name, address, diet, allergens and budget, shared by signup and the profile. */
export function ProfileFields({ profile }: { profile?: Profile }) {
  const other = profile?.allergens.filter((a) => !TRACKED.has(a)).join(", ");
  return (
    <>
      <label>
        Your name
        <input name="name" required maxLength={80} autoComplete="name" defaultValue={profile?.name} />
      </label>
      <div className="pair">
        <label>
          City
          <select name="city" required defaultValue={profile?.city ?? "Bengaluru"}>
            {CITIES.map((city) => (
              <option key={city}>{city}</option>
            ))}
          </select>
        </label>
        <label>
          Usual budget in ₹ (optional)
          <input
            name="default_budget"
            type="number"
            min={1}
            max={1000000}
            inputMode="numeric"
            defaultValue={profile?.default_budget ?? ""}
          />
        </label>
      </div>
      <label>
        Delivery address
        <input
          name="address"
          required
          minLength={3}
          maxLength={200}
          autoComplete="street-address"
          defaultValue={profile?.address}
        />
      </label>
      <fieldset>
        <legend>What do you eat?</legend>
        <div className="choices">
          {DIETS.map(({ value, label, mark }) => (
            <label key={value} className="choice">
              <input
                type="radio"
                name="diet"
                value={value}
                required
                defaultChecked={(profile?.diet ?? "veg") === value}
              />
              <VegMark type={mark} />
              {label}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>What must Genie always avoid?</legend>
        <div className="choices">
          {ALLERGENS.map(([value, label]) => (
            <label key={value} className="choice">
              <input
                type="checkbox"
                name="allergens"
                value={value}
                defaultChecked={profile?.allergens.includes(value)}
              />
              {label}
            </label>
          ))}
        </div>
        <label className="other">
          Anything else, separated by commas
          <input name="other_allergens" maxLength={200} placeholder="fish, sesame" defaultValue={other} />
        </label>
      </fieldset>
    </>
  );
}

export function readProfile(form: FormData) {
  const text = (name: string) => String(form.get(name) ?? "").trim();
  const other = text("other_allergens").split(",").map((a) => a.trim()).filter(Boolean);
  return {
    name: text("name"),
    location: { city: text("city"), address: text("address") },
    diet: text("diet"),
    allergens: [...form.getAll("allergens").map(String), ...other],
    default_budget: text("default_budget") ? Number(text("default_budget")) : null,
  };
}
