"""
apply_cook_notes_2026_12_13.py — fold the five pending cook notes into their
recipes, and replace bean sprouts everywhere in the library.

Usage:
    PYTHONPATH=. python3 scripts/archive/apply_cook_notes_2026_12_13.py           # dry run
    PYTHONPATH=. python3 scripts/archive/apply_cook_notes_2026_12_13.py --apply   # backup + write

Cook notes (each recipe gets `notes_applied_at`):
    sp_1096250  Pho          "Make sure beef is cut super thin and the broth is boiling..."
    sp_1098350  Greek orzo   "Lacked 'flavor' in general. Very vanilla."
    gen_chicken_parmesan     "Remove the 'air fryer' option. It cooks the chicken too slowly."
    nyt_bean_cheese_burritos "Needs a veggie side. Broccoli or similar."
    gen_teriyaki_salmon_bowls "Would be nice to make the cucumbers pickled in the future."

Bean sprouts aren't reliably at the store, so each recipe that used them gets
a substitute chosen for that dish (not one swap everywhere):
    Pho (raw topping)              -> shredded napa cabbage
    Chicken Pad Thai (stir-fried)  -> matchstick carrots
    Thai Sausage Salad (retired)   -> red bell pepper matchsticks
    Vietnamese Beef-Noodle (retired, already has bok choy + snow peas) -> radishes

The sprout line is replaced at the same index; new ingredients are appended
(the cook pane keys ingredient checkmarks by index).
"""

import importlib.util
import json
import sys
from datetime import datetime, timezone

from mealplan import library


def _find(r, name):
    hits = [i for i, ing in enumerate(r["ingredients"]) if ing["name"] == name]
    assert len(hits) == 1, f"{r['id']}: expected one '{name}', found {len(hits)}"
    return hits[0]


def _step(r, i, must_contain):
    s = r["instructions"][i]
    assert must_contain in s["text"], f"{r['id']} step {i} moved: {s['text'][:60]}"
    return s


def _renumber(r):
    for n, s in enumerate(r["instructions"], 1):
        s["step_number"] = n


# --- cook notes ------------------------------------------------------------

def pho(r):
    # Note: beef super thin + broth boiling when it hits the beef.
    # Sprouts: raw crunchy topping -> raw shredded napa cabbage.
    r["ingredients"][_find(r, "bean sprouts")] = {
        "name": "napa cabbage", "amount": 2.0, "unit": "cup", "aisle": "Produce",
        "original_text": "2 cups napa cabbage, shredded very thin (raw, for crunch)"}
    _step(r, 0, "freezer")["text"] = (
        "Put the sirloin in the freezer for 20-30 minutes, until firm at the edges "
        "but not frozen through. Firm beef is what lets you slice it paper-thin.")
    _step(r, 4, "slice it into thin strips")["text"] = (
        "Slice the beef as thin as you possibly can, about 1/16 inch, against the "
        "grain. Thicker slices won't cook in the broth. Lay the slices in a single "
        "layer over the zoodles in the serving bowls.")
    _step(r, 5, "pour the hot broth")["text"] = (
        "Right before serving, bring the broth back to a full rolling boil. Ladle it "
        "straight over the beef while it's still boiling, which is what cooks the beef, "
        "and stir the slices into the broth. Any slice still red after a minute: dip it "
        "in the simmering pot for 15-30 seconds.")
    _step(r, 6, "bean sprouts")["text"] = (
        "Top the pho with shredded napa cabbage, fresh herbs, sliced jalapeño and green "
        "onion, drizzle with Sriracha and/or hoisin, squeeze some lime juice in it and "
        "slurp up!")


def greek_orzo(r):
    # Note: "Lacked 'flavor' in general. Very vanilla." More aromatics, lemon zest,
    # proper salting, feta to finish.
    g = r["ingredients"][_find(r, "garlic")]
    g.update(amount=5.0, original_text="5 garlic cloves, minced")
    s = r["ingredients"][_find(r, "kosher salt")]
    s.update(amount=2.0, original_text="2 tsp kosher salt (to taste) + plenty of black pepper")
    r["ingredients"].append({"name": "dried oregano", "amount": 1.0, "unit": "tsp",
                             "aisle": "Spices and Seasonings", "group": "Soup",
                             "original_text": "1 tsp dried oregano"})
    r["ingredients"].append({"name": "bay leaves", "amount": 2.0, "unit": "count",
                             "aisle": "Spices and Seasonings", "group": "Soup",
                             "original_text": "2 bay leaves"})
    r["ingredients"].append({"name": "feta cheese", "amount": 4.0, "unit": "oz",
                             "aisle": "Cheese", "group": "To finish",
                             "original_text": "4 oz feta, crumbled, for serving"})
    _step(r, 0, "Heat 2 tbsp olive oil")["text"] = (
        "Heat 2 tbsp olive oil in a dutch oven over medium. Cook onion, carrots and "
        "celery with a big pinch of salt 5-6 minutes until softening; add the garlic "
        "and 1 tsp oregano, 1 minute.")
    _step(r, 1, "Add 8 cups broth")["text"] = (
        "Add 8 cups broth, 2 bay leaves and the whole chicken breasts. Simmer gently "
        "15 minutes until the chicken reads 165°F.")
    _step(r, 2, "Remove the chicken")["text"] = (
        "Remove the chicken to a plate and fish out the bay leaves. Add the orzo to the "
        "pot and simmer 8-9 minutes until al dente. Shred the chicken with two forks.")
    _step(r, 3, "Avgolemono")["text"] = (
        "Avgolemono: zest one lemon, then juice both. Whisk 2 eggs with the lemon juice "
        "and zest. Whisking constantly, drizzle in a ladle of hot broth, then a second, "
        "tempering so the eggs thicken instead of scramble.")
    _step(r, 5, "Season with 1 tsp salt")["text"] = (
        "Season hard: start with 1 tsp salt, taste, and keep adding until the lemon "
        "tastes bright rather than flat (an under-salted pot is what makes this soup "
        "bland). Finish with dill, lots of black pepper, and crumbled feta on each bowl. "
        "The orzo keeps drinking broth, so leftovers may need a splash of water.")


def chicken_parm(r):
    # Note: "Remove the 'air fryer' option. It cooks the chicken too slowly."
    _step(r, 2, "Or air-fry")["text"] = (
        "Brown the cutlets in 3 tbsp oil in an oven-safe skillet over medium-high, "
        "2-3 minutes per side, until golden (they won't be cooked through yet).")
    r["equipment"] = [e for e in r["equipment"] if e != "air_fryer"]


def burritos(r):
    # Note: "Needs a veggie side. Broccoli or similar." Chili-lime roasted broccoli.
    oil = r["ingredients"][_find(r, "canola oil")]
    oil.update(amount=5.0, original_text="5 tbsp canola oil (1 for the broccoli)")
    r["ingredients"].append({"name": "broccoli", "amount": 1.5, "unit": "lb",
                             "aisle": "Produce", "group": "",
                             "original_text": "1.5 lb broccoli, cut into florets"})
    r["ingredients"].append({"name": "chili powder", "amount": 0.5, "unit": "tsp",
                             "aisle": "Spices", "group": "",
                             "original_text": "1/2 tsp chili powder (for the broccoli)"})
    r["ingredients"].append({"name": "lime", "amount": 1.0, "unit": "count",
                             "aisle": "Produce", "group": "",
                             "original_text": "1 lime, for the broccoli"})
    r["instructions"].insert(0, {"step_number": 1, "text": (
        "Side first: heat the oven to 425°F. Toss the broccoli with 1 tbsp oil, the "
        "chili powder and a pinch of salt; roast 18-20 minutes while you make the "
        "burritos. Squeeze the lime over it right before serving.")})
    _renumber(r)


def teriyaki_salmon(r):
    # Note: "Would be nice to make the cucumbers pickled in the future."
    c = r["ingredients"][_find(r, "cucumber")]
    c["original_text"] = "1 cucumber, sliced thin (quick-pickled)"
    salt = r["ingredients"][_find(r, "kosher salt")]
    salt.update(amount=1.0, original_text="1 tsp kosher salt (half for the pickles)")
    r["ingredients"].append({"name": "rice vinegar", "amount": 0.33, "unit": "cup",
                             "aisle": "Oil, Vinegar, Salad Dressing", "group": "Bowls",
                             "original_text": "1/3 cup rice vinegar (for the pickles)"})
    r["ingredients"].append({"name": "sugar", "amount": 1.0, "unit": "tsp",
                             "aisle": "Baking", "group": "Bowls",
                             "original_text": "1 tsp sugar (for the pickles)"})
    r["instructions"].insert(0, {"step_number": 1, "text": (
        "Quick-pickle the cucumber first: slice it thin and toss with 1/3 cup rice "
        "vinegar, 1 tsp sugar and 1/2 tsp salt. Let it sit while everything else "
        "cooks (15+ minutes), then drain.")})
    _step(r, 5, "Build bowls")["text"] = (
        "Build bowls: rice, salmon, broccoli, pickled cucumber and avocado. Drizzle "
        "with the warm sauce and finish with sesame seeds and scallions.")
    _renumber(r)


# --- bean sprouts only ------------------------------------------------------

def pad_thai(r):
    # Stir-fried for crunch -> matchstick carrots (bagged, always stocked).
    r["ingredients"][_find(r, "bean sprouts")] = {
        "name": "matchstick carrots", "amount": 2.0, "unit": "cup", "aisle": "Produce",
        "group": "Stir-fry", "original_text": "2 cups matchstick (julienned) carrots"}
    _step(r, 5, "bean sprouts")["text"] = (
        "Add the matchstick carrots and green onions; toss 1-2 minutes until the "
        "carrots are just tender-crisp.")


def thai_sausage_salad(r):
    # Raw salad with cucumber -> red bell pepper for crunch and colour.
    r["ingredients"][_find(r, "bean sprouts")] = {
        "name": "red bell pepper", "amount": 1.0, "unit": "count", "aisle": "Produce",
        "original_text": "1 red bell pepper, cut into thin matchsticks"}
    _step(r, 4, "bean sprouts")["text"] = (
        "Add the bell pepper, cooked sausage and the dressing. Lightly toss and serve "
        "on plates with jasmine rice on the same plate.")


def viet_beef_noodle(r):
    # Raw topping on a soup that already has bok choy + snow peas -> radishes.
    r["ingredients"][_find(r, "bean sprouts")] = {
        "name": "radishes", "amount": 4.0, "unit": "count", "aisle": "Produce",
        "original_text": "4 radishes, sliced paper-thin"}
    _step(r, 11, "bean sprouts")["text"] = (
        "Ladle about 1 2/3 cups hot soup over each serving (broth will cook beef). Top "
        "each serving with sliced radishes, 1 tablespoon basil, and 1 tablespoon mint.")


EDITS = {
    "sp_1096250": pho,
    "sp_1098350": greek_orzo,
    "gen_chicken_parmesan": chicken_parm,
    "nyt_bean_cheese_burritos": burritos,
    "gen_teriyaki_salmon_bowls": teriyaki_salmon,
    "gen_pad_thai": pad_thai,
    "sp_663149": thai_sausage_salad,
    "sp_664830": viet_beef_noodle,
}
NOTED = ("sp_1096250", "sp_1098350", "gen_chicken_parmesan",
         "nyt_bean_cheese_burritos", "gen_teriyaki_salmon_bowls")


def main():
    apply = "--apply" in sys.argv
    spec = importlib.util.spec_from_file_location("paste", "screens/mealplan_paste_recipe.py")
    paste = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(paste)

    lib = library.get_all()
    now = datetime.now(timezone.utc).isoformat()
    failed = False
    for rid, edit in EDITS.items():
        r = lib[rid]
        if rid in NOTED and r.get("notes_applied_at"):
            sys.exit(f"{rid} already has notes_applied_at — already applied?")
        edit(r)
        for ing in r["ingredients"]:          # validator wants "" not null
            if ing.get("group") is None:
                ing["group"] = ""
        if rid in NOTED:
            r["notes_applied_at"] = now
        errs = paste._validate_recipe(r)
        print(("✗ " if errs else "✓ ") + f"{rid} — {r['title']}: "
              f"{len(r['ingredients'])} ingredients, {len(r['instructions'])} steps")
        for e in errs:
            print("    " + e)
        failed |= bool(errs)

    left = [r["id"] for r in lib.values() if "bean sprout" in json.dumps(r).lower()]
    if left:
        print(f"✗ bean sprouts still in: {left}")
        failed = True

    if failed:
        sys.exit("validation failed — nothing written")
    if not apply:
        print("\nDry run. Re-run with --apply to write.")
        return
    backup = f"lib_backup_{datetime.now():%Y%m%d_%H%M%S}.json"
    with open(backup, "w") as f:
        json.dump(library.get_all(), f, indent=1)
    library._put_all(lib)
    print(f"\nWrote {len(EDITS)} recipes. Backup: {backup}")


if __name__ == "__main__":
    main()
