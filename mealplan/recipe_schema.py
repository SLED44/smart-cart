"""
mealplan/recipe_schema.py
-------------------------
The one check every new recipe goes through before it is saved, whoever wrote
it: the Paste-recipe screen (JSON from a chat) and the chat connector
(``mcp_server``, where Claude or ChatGPT writes the recipe and calls a tool).

Moved out of ``screens/mealplan_paste_recipe.py`` (Dec 2026) so the connector
can use it without importing Streamlit. Schema per PRD §7.2.
"""

import re

PROTEINS = ("beef", "pork", "chicken", "turkey", "fish", "lamb", "shrimp", "plant")
CARBS = ("rice", "pasta", "bread", "tortilla", "grain", "potato", "salad")


def validate_recipe(r: dict) -> list[str]:
    """Return a list of problems (empty list = valid)."""
    errs: list[str] = []
    if not isinstance(r, dict):
        return ["Top-level value must be a JSON object."]
    if not r.get("title") or not isinstance(r["title"], str):
        errs.append("`title` is required (non-empty string).")
    if not isinstance(r.get("servings_original"), int) or r["servings_original"] < 1:
        errs.append("`servings_original` must be a positive integer.")
    if not isinstance(r.get("ready_in_minutes"), int) or r["ready_in_minutes"] < 0:
        errs.append("`ready_in_minutes` must be a non-negative integer.")
    for k in ("cuisines", "proteins", "carbs", "dish_types", "diet_tags", "equipment"):
        v = r.get(k)
        if v is not None and (not isinstance(v, list) or
                              not all(isinstance(x, str) for x in v)):
            errs.append(f"`{k}` must be an array of strings.")
    for p in (r.get("proteins") or []):
        if p not in PROTEINS:
            errs.append(f"`proteins` contains unknown value {p!r}; must be one of {PROTEINS}.")
    for c in (r.get("carbs") or []):
        if c not in CARBS:
            errs.append(f"`carbs` contains unknown value {c!r}; must be one of {CARBS}.")

    ings = r.get("ingredients")
    if not isinstance(ings, list) or not ings:
        errs.append("`ingredients` must be a non-empty array.")
    else:
        for i, ing in enumerate(ings):
            if not isinstance(ing, dict):
                errs.append(f"`ingredients[{i}]` must be an object.")
                continue
            if not ing.get("name"):
                errs.append(f"`ingredients[{i}].name` is required.")
            amt = ing.get("amount")
            if isinstance(amt, bool) or not isinstance(amt, (int, float)) or amt < 0:
                errs.append(f"`ingredients[{i}].amount` must be a non-negative number.")
            if not isinstance(ing.get("unit", ""), str):
                errs.append(f"`ingredients[{i}].unit` must be a string (use \"\" for none).")
            if not isinstance(ing.get("aisle", ""), str):
                errs.append(f"`ingredients[{i}].aisle` must be a string.")
            if not isinstance(ing.get("group", ""), str):
                errs.append(f"`ingredients[{i}].group` must be a string (use \"\" for ungrouped).")

    steps = r.get("instructions")
    if not isinstance(steps, list) or not steps:
        errs.append("`instructions` must be a non-empty array.")
    else:
        for i, s in enumerate(steps):
            if not isinstance(s, dict):
                errs.append(f"`instructions[{i}]` must be an object.")
                continue
            if not isinstance(s.get("step_number"), int):
                errs.append(f"`instructions[{i}].step_number` must be an integer.")
            if not s.get("text"):
                errs.append(f"`instructions[{i}].text` is required.")
    return errs


def with_defaults(r: dict, source: str = "claude_chat") -> dict:
    """Fill the optional fields library.save expects, without overwriting."""
    out = dict(r)
    out.setdefault("source", source)
    out.setdefault("dish_types", ["main course"])
    out.setdefault("diet_tags", [])
    out.setdefault("equipment", [])
    out.setdefault("source_url", "")
    out.setdefault("image_url", "")
    return out


# ---------------------------------------------------------------------------
# Standardization (Dec 2026) — for recipes written in a chat
# ---------------------------------------------------------------------------
# The grocery list (mealplan/grocery.py) merges ingredients across the week by
# (canonical name, unit) and files each line under a store category from its
# aisle. A recipe whose units or names drift ("cups" vs "cup", "green onion"
# vs "green onions") still saves, but its lines stop merging with the rest of
# the week. Older library recipes carry some of that drift; new chat-written
# recipes go through standardize() first so they don't add more.

# Every spelling we accept → the one we store.
_UNIT_ALIASES = {
    "lb": "lb", "lbs": "lb", "pound": "lb", "pounds": "lb",
    "oz": "oz", "ounce": "oz", "ounces": "oz",
    "fl oz": "fl oz", "fl. oz": "fl oz", "fluid ounce": "fl oz", "fluid ounces": "fl oz",
    "g": "g", "gram": "g", "grams": "g", "kg": "kg",
    "ml": "ml", "milliliter": "ml", "milliliters": "ml", "l": "l", "liter": "l", "liters": "l",
    "cup": "cup", "cups": "cup",
    "tbsp": "tbsp", "tbsps": "tbsp", "tb": "tbsp", "tablespoon": "tbsp", "tablespoons": "tbsp",
    "tsp": "tsp", "tsps": "tsp", "teaspoon": "tsp", "teaspoons": "tsp",
    "count": "count", "": "count", "each": "count", "whole": "count",
    "clove": "clove", "cloves": "clove",
    "can": "can", "cans": "can", "jar": "jar", "jars": "jar", "bottle": "bottle", "bottles": "bottle",
    "bag": "bag", "bags": "bag", "box": "box", "boxes": "box",
    "package": "package", "packages": "package", "pkg": "package", "packet": "package", "packets": "package",
    "bunch": "bunch", "bunches": "bunch", "head": "head", "heads": "head",
    "slice": "slice", "slices": "slice", "stalk": "stalk", "stalks": "stalk",
    "sprig": "sprig", "sprigs": "sprig", "pinch": "pinch",
    "tub": "tub", "tubs": "tub", "container": "container", "containers": "container",
    "loaf": "loaf", "loaves": "loaf", "ear": "ear", "ears": "ear",
    # amountless rows: kept on the recipe, left off the grocery list, offered
    # as optional add-ons (grocery.collect_optional_addons)
    "servings": "servings", "serving": "servings", "to taste": "servings", "optional": "servings",
}
STANDARD_UNITS = tuple(sorted(set(_UNIT_ALIASES.values())))

# The aisle names the library already uses (Spoonacular's), which
# grocery.map_aisle_to_category turns into store sections.
STANDARD_AISLES = (
    "Produce", "Meat", "Seafood", "Dairy", "Cheese", "Milk, Eggs, Other Dairy", "Eggs",
    "Refrigerated", "Frozen", "Bakery/Bread", "Pasta and Rice", "Canned and Jarred",
    "Spices and Seasonings", "Oil, Vinegar, Salad Dressing", "Condiments", "Baking",
    "Ethnic Foods", "Nuts", "Nut butters, Jams, and Honey", "Beverages", "Pantry",
)
_AISLE_LOOKUP = {a.lower(): a for a in STANDARD_AISLES}
_AISLE_LOOKUP.update({"spices": "Spices and Seasonings", "bakery": "Bakery/Bread",
                      "bread": "Bakery/Bread", "canned": "Canned and Jarred",
                      "international": "Ethnic Foods", "condiment": "Condiments"})


def ingredient_key(name: str) -> str:
    """The name the grocery list merges on (grocery.canonicalize_name):
    lower-case, parentheticals dropped."""
    s = re.sub(r"\s*\([^)]*\)", "", name or "").strip().lower()
    return re.sub(r"\s+", " ", s)


def _fmt(x: float) -> str:
    return f"{x:g}"


def standardize(recipe: dict, known_names: dict[str, int] | None = None,
                saved_products: dict | None = None) -> dict:
    """Clean one recipe's ingredients into the library's standard form.

    Args:
        recipe:          a recipe that passed validate_recipe()
        known_names:     ingredient_key → how many library recipes use it
                         (the household's de facto ingredient vocabulary)
        saved_products:  the app's saved store products (kv ``preferences``),
                         keyed by preference_store.normalise_item_key

    Returns {
        "recipe":       the cleaned copy (units/aisles/names standardized,
                        original_text filled in),
        "errors":       problems that stop the save (unknown unit or aisle,
                        a zero amount on something to buy),
        "near_misses":  [{"name", "suggest", "uses"}] — a new ingredient name
                        that is one small step from one the library already
                        uses, so the two wouldn't merge on the grocery list,
        "store_matches": [(name, product_name)] — ingredients that already map
                        to a saved City Market product,
        "new_items":    names the store hasn't seen (matched at cart time,
                        like any recipe today),
    }
    """
    import difflib

    known_names = known_names or {}
    saved_products = saved_products or {}
    out = dict(recipe)
    errors: list[str] = []
    near: list[dict] = []
    store: list[tuple[str, str]] = []
    new_items: list[str] = []
    ings = []
    for i, ing in enumerate(recipe.get("ingredients") or []):
        ing = dict(ing)
        name = re.sub(r"\s+", " ", (ing.get("name") or "").strip()).lower()
        ing["name"] = name
        raw_unit = (ing.get("unit") or "").strip().lower().rstrip(".")
        unit = _UNIT_ALIASES.get(raw_unit)
        if unit is None:
            errors.append(f"`ingredients[{i}]` ({name}): unit {ing.get('unit')!r} isn't one the "
                          f"grocery list understands. Use one of: {', '.join(STANDARD_UNITS)}.")
            unit = raw_unit
        ing["unit"] = unit
        aisle_in = (ing.get("aisle") or "").strip()
        aisle = _AISLE_LOOKUP.get(aisle_in.lower())
        if aisle is None:
            errors.append(f"`ingredients[{i}]` ({name}): aisle {aisle_in!r} isn't a standard aisle. "
                          f"Use one of: {', '.join(STANDARD_AISLES)}.")
            aisle = aisle_in
        ing["aisle"] = aisle
        amt = ing.get("amount")
        if unit != "servings" and isinstance(amt, (int, float)) and amt <= 0:
            errors.append(f"`ingredients[{i}]` ({name}): amount is 0, so it would never be "
                          "bought. Give an amount, or use unit \"servings\" for to-taste or "
                          "optional items.")
        if unit == "servings":
            ing["amount"] = amt or 0
        if not (ing.get("original_text") or "").strip():
            ing["original_text"] = (name if unit == "servings" else
                                    " ".join(x for x in (_fmt(float(amt or 0)),
                                                         "" if unit == "count" else unit, name) if x))
        ing.setdefault("group", "")
        ings.append(ing)

        if unit == "servings":
            continue
        key = ingredient_key(name)
        pref_key = re.sub(r"[^a-z0-9]+", "_", key).strip("_")
        if pref_key in saved_products:
            store.append((name, (saved_products[pref_key] or {}).get("product_name") or pref_key))
        elif key not in known_names:
            close = difflib.get_close_matches(key, list(known_names), n=1, cutoff=0.86)
            if close:
                near.append({"name": name, "suggest": close[0], "uses": known_names[close[0]]})
            else:
                new_items.append(name)
    out["ingredients"] = ings
    return {"recipe": out, "errors": errors, "near_misses": near,
            "store_matches": store, "new_items": new_items}
