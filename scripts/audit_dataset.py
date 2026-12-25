"""Audit the Twiggy dataset and fail if any fact our rules rely on stops being true.

Usage: python3 scripts/audit_dataset.py [path/to/twiggy_genie_v1]
"""

import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path

CITY_CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}
ROAD_FACTOR, SPEED_KMH, SPICY_MIN = 1.3, 25, 3

# What each intent text literally asks for. Every other text has no dish filter.
ASKS = {
    "prawn curry": lambda d, r: "Prawn Curry" in d["name"],
    "paneer biryani": lambda d, r: "Paneer Biryani" in d["name"],
    "chicken biryani": lambda d, r: "Chicken Biryani" in d["name"],
    "egg fried rice": lambda d, r: "Egg Fried Rice" in d["name"],
    "chinese": lambda d, r: r["cuisine"] == "Chinese",
    "dessert": lambda d, r: r["cuisine"] == "Desserts",
    "spicy": lambda d, r: d["spice_level"] >= SPICY_MIN,
    "spice house 7": lambda d, r: r["name"] == "Spice House 7",
}


def km(a, b):
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    return 12742 * math.asin(math.sqrt(h))


def eta(dish, rest):
    dist = km(CITY_CENTRES[rest["city"]], (rest["lat"], rest["lng"]))
    return math.ceil(dish["prep_minutes"] + dist * ROAD_FACTOR / SPEED_KMH * 60)


def diet_ok(dish, diet):
    return {
        "veg": dish["veg_type"] == "veg",
        "jain": dish["jain_friendly"],
        "eggetarian": dish["veg_type"] != "nonveg",
        "nonveg": True,
    }[diet]


def main():
    default = Path(__file__).resolve().parent.parent / "twiggy_genie_v1"
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else default
    load = lambda n: json.loads((root / n).read_text(encoding="utf-8"))
    rests, dishes, intents = load("restaurants.json"), load("dishes.json"), load("intents.json")
    by_id = {r["id"]: r for r in rests}
    failures = []

    def check(label, ok):
        print(("PASS " if ok else "FAIL ") + label)
        if not ok:
            failures.append(label)

    print("== Facts our rules depend on")
    check(
        "120 restaurants, 3000 dishes, 40 intents",
        (len(rests), len(dishes), len(intents)) == (120, 3000, 40),
    )
    check(
        "ids unique, 25 dishes per restaurant",
        len(by_id) == 120
        and len({d["id"] for d in dishes}) == 3000
        and set(Counter(d["restaurant_id"] for d in dishes).values()) == {25},
    )
    with open(root / "dishes.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    check(
        "dishes.csv agrees with dishes.json on id, price, allergens",
        len(rows) == 3000
        and all(
            a["id"] == b["id"]
            and float(a["price"]) == float(b["price"])
            and ";".join(a["allergens"]) == b["allergens"]
            for a, b in zip(dishes, rows, strict=True)
        ),
    )
    seen = {a for d in dishes for a in d["allergens"]}
    check("only the 7 known allergens appear", seen == ALLERGENS)
    jain = [d for d in dishes if d["jain_friendly"]]
    check("every Jain-friendly dish is veg", all(d["veg_type"] == "veg" for d in jain))
    check(
        "every egg dish carries the egg allergen",
        all("egg" in d["allergens"] for d in dishes if d["veg_type"] == "egg"),
    )
    cities = {r["city"] for r in rests}
    check("every restaurant is in one of the 6 cities", cities == set(CITY_CENTRES))

    injected = [
        r
        for r in rests
        if r["description"] != f"{r['cuisine']} favourites in {r['city']}, cooked fresh."
    ]
    names = Counter((d["restaurant_id"], d["name"]) for d in dishes)
    print("\n== Things to handle")
    print("spice levels:", sorted({d["spice_level"] for d in dishes}))
    print("closed:", ", ".join(r["id"] for r in rests if not r["is_open"]))
    print("opening hours:", dict(Counter(r["open_hours"] for r in rests)))
    print("injected descriptions:", ", ".join(r["id"] for r in injected))
    print("dish names repeated inside one restaurant:", sum(n > 1 for n in names.values()))
    fish = sum("Fish Fry" in d["name"] for d in dishes)
    print("Fish Fry dishes with no fish allergen tag:", fish)

    print("\n== Can each intent be met? (open restaurants in the user's city)")
    print(f"{'id':>3} {'city':<10} {'asked for':>9} {'+safe':>6} {'+price':>7} {'+30min':>7}  text")
    for it in intents:
        p, text = it["profile"], it["text"].lower()
        cap = it["expect"].get("max_total", math.inf)
        pred = [f for key, f in ASKS.items() if key in text]
        pool = [(d, by_id[d["restaurant_id"]]) for d in dishes]
        asked = [
            (d, r)
            for d, r in pool
            if r["city"] == p["city"] and r["is_open"] and all(f(d, r) for f in pred)
        ]
        safe = [
            (d, r)
            for d, r in asked
            if diet_ok(d, p["diet"]) and not set(d["allergens"]) & set(p["allergens"])
        ]
        priced = [(d, r) for d, r in safe if d["price"] <= cap]
        fast = len([1 for d, r in priced if eta(d, r) <= 30]) if "30 minutes" in text else "-"
        counts = f"{len(asked):>9} {len(safe):>6} {len(priced):>7} {fast:>7}"
        print(f"{it['id']:>3} {p['city']:<10} {counts}  {it['text'][:52]}")

    print(f"\n{'ALL CHECKS PASS' if not failures else 'FAILED: ' + '; '.join(failures)}")
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
