"""
mcp_server/tools.py
-------------------
What each chat-connector tool actually does, as plain functions that return
Markdown text. ``server.py`` registers them with MCP; the tests call them
directly against an in-memory copy of the kv table.

Nothing here re-implements meal-planning logic. Every tool is a thin adapter
over the modules the Streamlit app already uses:

    planner.extend_lineup / generate_lineup   pick meals that fit the rules
    swap.get_swap_candidates / search_recipes ranked replacements for one slot
    rules.evaluate_candidate / lineup_meta    the hard rules and the weekly mix
    plan_ops.confirm_lineup                   the app's "Confirm plan" button
    weeks.save                                edits to a confirmed week
    library.save + recipe_schema              the app's Paste-recipe screen
    grocery.aggregate_grocery_list            the app's grocery hand-off

The household is the unit: one meal plan, one recipe library, one set of
rules. ``by`` is the name of the person whose connector link made the call,
recorded on what they change so the household can see who did what.

Week names used throughout: "draft" (pending_lineup — not cooking it yet),
"this" (current_plan) and "next" (next_plan).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from mealplan import library, plan_ops, weeks
from mealplan import grocery
from mealplan.event_log import EVT_PLAN_PROPOSED, EVT_SLOT_SWAPPED, log_event
from mealplan.planner import LineupResult, SlotResult, extend_lineup, generate_lineup, lineup_meta
from mealplan.protein_match import parse_request
from mealplan.recipe_schema import CARBS, PROTEINS, ingredient_key, standardize, validate_recipe, with_defaults
from mealplan.rules import MAX_RELAXATION_LEVEL, evaluate_candidate, load_rules, with_equipment_target
from mealplan import swap as swap_mod
from recipe_units import batch_scale, format_minutes, round_quantity
from supabase_kv import kv_get, kv_put

KEY_PENDING = plan_ops.KEY_PENDING_LINEUP
KEY_HISTORY = plan_ops.KEY_HISTORY

WEEKS = ("draft", "this", "next")
_WEEK_LABEL = {"draft": "Draft (not confirmed yet)", "this": "This week", "next": "Next week"}
_TO_STORE = {"this": weeks.CURRENT, "next": weeks.NEXT}
_FROM_STORE = {weeks.CURRENT: "this", weeks.NEXT: "next"}

# Household cooking rules that live in CLAUDE.md, not in meal_plan_rules.
# The chat writes recipes, so it has to know them.
HOUSE_COOKING_NOTES = """\
- Spice: mild. Kids eat everything. No "spicy / hot / fire / ghost / habanero" in a title; chili flakes or hot sauce go on the side.
- Air fryer is the default appliance (rewrite "bake at 400°F for 20 min" as "air fry at 400°F for ~16 min" when adapting).
- Sauces: make the easy ones from pantry staples (whisk-and-go). Buy the fiddly ones (teriyaki and similar) and salad dressings. When unsure, ask.
- No bean sprouts (the store doesn't reliably have them). Pick a substitute that fits the dish.
- Tacos, burritos, quesadillas, enchiladas, flautas and chilaquiles are carb "tortilla", not "bread". The household loves enchiladas.
- Recipes cook in whole batches, never scaled down: a serves-6 chili is a full batch with leftovers.
- Steps a home cook can follow without re-reading the ingredient list: repeat quantities in the step, give temperatures, times and doneness cues ("until golden and 165°F inside"), start long-lead items first. 6 to 10 steps for a typical main."""


class ToolError(ValueError):
    """A problem the chat should read and fix (bad id, empty draft...)."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _week(week: str) -> str:
    w = (week or "").strip().lower()
    w = {"current": "this", "this week": "this", "next week": "next",
         "pending": "draft", "proposal": "draft"}.get(w, w)
    if w not in WEEKS:
        raise ToolError(f'week must be one of "draft", "this" or "next" (got {week!r}).')
    return w


# ---------------------------------------------------------------------------
# Reading the household's state
# ---------------------------------------------------------------------------

def _load_week(week: str) -> dict | None:
    if week == "draft":
        p = kv_get(KEY_PENDING, None)
        return p if p and p.get("meals") else None
    return weeks.load(_TO_STORE[week])


def _save_week(week: str, plan: dict, by: str) -> None:
    plan["last_edited_by"] = by
    if week == "draft":
        plan["updated_at"] = _now_iso()
        kv_put(KEY_PENDING, plan)
    else:
        weeks.save(_TO_STORE[week], plan, meals_changed=True)


def _household_size(rules: dict) -> int:
    return int((rules.get("household") or {}).get("size") or 4)


def _meta(r: dict) -> str:
    bits = []
    if r.get("cuisines"):
        bits.append(", ".join(r["cuisines"]))
    if r.get("proteins"):
        bits.append("/".join(r["proteins"]))
    if r.get("carbs"):
        bits.append("/".join(r["carbs"]))
    if r.get("ready_in_minutes"):
        bits.append(format_minutes(r["ready_in_minutes"]))
    if "slow_cooker" in (r.get("equipment") or []):
        bits.append("slow cooker")
    return " · ".join(bits)


def _recipe_line(r: dict) -> str:
    extra = []
    if r.get("rating"):
        extra.append(f"{r['rating']}★")
    if r.get("times_cooked"):
        extra.append(f"cooked {r['times_cooked']}×")
    if r.get("status") == "favorite":
        extra.append("favorite")
    tail = f" ({', '.join(extra)})" if extra else ""
    return f"**{r.get('title', r.get('id'))}** — {_meta(r)}{tail} · id `{r.get('id')}`"


def _plan_text(week: str, plan: dict | None, lib: dict) -> str:
    if not plan:
        return f"### {_WEEK_LABEL[week]}\nNothing planned."
    lines = [f"### {_WEEK_LABEL[week]}"]
    if plan.get("week_number"):
        lines[0] += f" (week {plan['week_number']})"
    for i, m in enumerate(plan.get("meals") or [], start=1):
        r = lib.get(m.get("recipe_id")) or {"id": m.get("recipe_id"), "title": "(missing recipe)"}
        done = " ✓ cooked" if m.get("cooked_at") else ""
        lines.append(f"{i}. {_recipe_line(r)}{done}")
    who = plan.get("last_edited_by") or plan.get("created_by") or plan.get("confirmed_by")
    if who:
        lines.append(f"_Last changed by {who}._")
    return "\n".join(lines)


def _hard_rule_problem(recipe: dict, others: list[dict], rules: dict, history: list) -> str:
    """The hard rule ``recipe`` breaks next to ``others``, or "" if none.
    Guardrails warn, they don't wall (same as the app's search)."""
    ev = evaluate_candidate(recipe, rules, others, history,
                            relaxation_level=MAX_RELAXATION_LEVEL, feedback={})
    return "" if ev.eligible else (ev.rejection_reason or "outside your rules")


def _mix_summary(recipes: list[dict], rules: dict) -> str:
    meta = lineup_meta(LineupResult(slots=[SlotResult(recipe=r, score=0, relaxation_level=0)
                                           for r in recipes]), rules)
    out = []
    pc = ", ".join(f"{k} {v}" for k, v in sorted(meta["protein_counts"].items()))
    if pc:
        out.append(f"Proteins: {pc}.")
    over = []
    for p, n in meta["protein_counts"].items():
        cap = ((rules.get("protein_limits") or {}).get(p) or {}).get("max_per_week")
        if cap is not None and n > cap:
            over.append(f"{p} {n} (usual max {cap})")
    for c, n in meta["carb_counts"].items():
        cap = (rules.get("carb_limits") or {}).get(c)
        if cap is not None and n > cap:
            over.append(f"{c} {n} (usual max {cap})")
    if over:
        out.append("Over the usual weekly limits: " + ", ".join(over) + ".")
    if meta["must_include_missing"] and not meta["must_include_covered"]:
        out.append("Missing a kid-anchor cuisine (one of "
                   + ", ".join(meta["must_include_missing"]) + ").")
    return " ".join(out)


# ---------------------------------------------------------------------------
# 1. start_meal_planning
# ---------------------------------------------------------------------------

HOW_IT_WORKS = """\
## How this chat works
You are helping a family plan the week's dinners in Smart Cart, their meal-planning app. Everyone in the household shares one plan, so what you change here is what they all see in the app.

- **Plan a week:** `plan_week` builds a draft with the app's own planner, which follows the household rules below. Put any meals the person asked for in `must_include`, and the planner fills the rest. A draft changes nothing until it's confirmed.
- **Change a meal:** `suggest_swaps` lists ranked replacements for one slot; `change_plan` replaces, adds or removes a meal in the draft, this week or next week. Show the person the options and let them pick.
- **Find or show a recipe:** `search_recipes` searches the library; `get_recipe` returns the full recipe, scaled to the household, to show in the chat.
- **A meal that isn't in the library:** write the recipe yourself in the schema `add_recipe` describes, following the household cooking notes below, and save it with `add_recipe`. It can go straight into a week.
- **Lock it in:** `confirm_plan` confirms the draft as this week or next week, exactly like the app's Confirm button. Only confirm when the person says so.
- **Shopping:** `grocery_list` lists what to buy for a week. Sending it to the store cart still happens in the Smart Cart app.

Make changes one call at a time, not in parallel, because each write reads and rewrites the plan. Rule warnings are heads-ups, not blocks: tell the person and let them decide. Refer to meals by name, never by id."""


def start_meal_planning(by: str) -> str:
    rules = load_rules()
    lib = library.get_all()
    hh = rules.get("household") or {}
    state = rules.get("state") or {}
    cw = int(state.get("current_week") or 1)

    lines = [f"# Smart Cart meal planning — signed in as {by}", "", HOW_IT_WORKS, "",
             "## The household rules (from the app's Rules screen)",
             f"- Household of {hh.get('size', 4)}, usually {hh.get('meals_per_week_default', 5)} dinners a week, "
             f"spice: {hh.get('spice', 'mild')}, default appliance: {hh.get('default_appliance', 'air_fryer')}."]
    caps = []
    for p, lim in (rules.get("protein_limits") or {}).items():
        lim = lim or {}
        if lim.get("max_per_week") is not None or lim.get("absolute_ceiling") is not None:
            caps.append(f"{p} usually ≤{lim.get('max_per_week', '–')}, never >{lim.get('absolute_ceiling', '–')}")
    if caps:
        lines.append("- Proteins per week: " + "; ".join(caps) + ". \"plant\" = vegetarian.")
    for c in rules.get("protein_cadences") or []:
        lu = c.get("last_used_week")
        since = f"last used week {lu}, now week {cw}" if lu is not None else "not used yet"
        lines.append(f"- {c.get('protein')}: at most once every {c.get('cadence_weeks')} weeks ({since}).")
    carbs = [f"{k} ≤{v}" for k, v in (rules.get("carb_limits") or {}).items() if v is not None]
    if carbs:
        lines.append("- Carbs per week: " + ", ".join(carbs) + ".")
    cu = rules.get("cuisines") or {}
    if cu.get("must_include_one_of_per_week"):
        lines.append("- Every week includes one of: " + ", ".join(cu["must_include_one_of_per_week"]) + ".")
    if cu.get("forbid_back_to_back_same_cuisine"):
        lines.append("- No two nights in a row from the same cuisine.")
    favs = []
    for f in rules.get("favorites") or []:
        r = lib.get(f.get("recipe_id"))
        if not r:
            continue
        lu = f.get("last_used_week")
        gap = f"{cw - lu} weeks ago" if isinstance(lu, int) else "not yet"
        favs.append(f"{r.get('title')} (last planned {gap})")
    if favs:
        lines.append("- Favorites the planner brings back every few weeks: " + "; ".join(favs) + ".")
    if rules.get("exclusions"):
        lines.append(f"- {len(rules['exclusions'])} recipes are marked never again and never get planned.")
    lines += ["", "## Household cooking notes (for recipes you write)", HOUSE_COOKING_NOTES, ""]

    active = sum(1 for r in lib.values() if r.get("status") not in ("never_again", "retired"))
    lines.append(f"## Where things stand (week {cw}; {active} recipes in the library)")
    for w in ("this", "next", "draft"):
        plan = _load_week(w)
        if plan or w != "draft":
            lines.append(_plan_text(w, plan, lib))
    draft = _load_week("draft")
    if draft:
        tgt = _FROM_STORE.get(draft.get("target") or weeks.CURRENT, "this")
        lines.append(f"_The draft is for {tgt} week._")

    recent = []
    for h in (kv_get(KEY_HISTORY, []) or [])[-3:]:
        for m in h.get("meals") or []:
            r = lib.get(m.get("recipe_id"))
            if r:
                recent.append(r.get("title"))
    if recent:
        lines += ["", "Planned in the last few weeks (the planner avoids repeats): " + ", ".join(recent) + "."]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 2. search_recipes / 3. get_recipe
# ---------------------------------------------------------------------------

def search_recipes(query: str = "", protein: str = "", cuisine: str = "", carb: str = "",
                   max_minutes: int | None = None, slow_cooker: bool | None = None,
                   include_retired: bool = False, limit: int = 15) -> str:
    words = [w for w in (query or "").lower().split() if w]
    hits = []
    for r in library.get_all().values():
        if not include_retired and r.get("status") in ("never_again", "retired"):
            continue
        if protein and protein.lower() not in [p.lower() for p in r.get("proteins") or []]:
            continue
        if cuisine and cuisine.lower() not in [c.lower() for c in r.get("cuisines") or []]:
            continue
        if carb and carb.lower() not in [c.lower() for c in r.get("carbs") or []]:
            continue
        if max_minutes and (r.get("ready_in_minutes") or 0) > max_minutes:
            continue
        sc = "slow_cooker" in (r.get("equipment") or [])
        if slow_cooker is not None and sc != slow_cooker:
            continue
        title = (r.get("title") or "").lower()
        rest = " ".join([*(r.get("cuisines") or []), *(r.get("proteins") or []),
                         *((i.get("name") or "") for i in r.get("ingredients") or [])]).lower()
        if words and not all(w in title or w in rest for w in words):
            continue
        title_hit = bool(words) and all(w in title for w in words)
        hits.append((not title_hit, -(r.get("rating") or 0), -(r.get("times_cooked") or 0),
                     title, r))
    hits.sort(key=lambda h: h[:4])
    limit = max(1, min(int(limit or 15), 40))
    if not hits:
        return ("No recipes in the library match that. You can write a new one and save it "
                "with add_recipe.")
    out = [f"{len(hits)} match{'es' if len(hits) != 1 else ''}"
           + (f", showing the first {limit}:" if len(hits) > limit else ":")]
    out += [f"- {_recipe_line(h[4])}" for h in hits[:limit]]
    return "\n".join(out)


def _fmt_amount(x: float) -> str:
    if not x:
        return ""
    whole = int(x)
    frac = round(x - whole, 2)
    fracs = {0.25: "¼", 0.33: "⅓", 0.5: "½", 0.67: "⅔", 0.75: "¾"}
    if frac in fracs:
        return (f"{whole} " if whole else "") + fracs[frac]
    return f"{x:g}"


def get_recipe(recipe_id: str) -> str:
    r = library.get(recipe_id)
    if not r:
        raise ToolError(f"No recipe with id {recipe_id!r}. Use search_recipes to find it.")
    rules = load_rules()
    hh = _household_size(rules)
    scale = batch_scale(hh, r.get("servings_original"))
    lines = [f"# {r.get('title')}", _meta(r)]
    serv = r.get("servings_original") or "?"
    if scale > 1:
        lines.append(f"Recipe serves {serv}; for {hh} people it's doubled up to ×{scale}. "
                     "Amounts below are already multiplied.")
    else:
        lines.append(f"Serves {serv}. Cooked as a full batch (no scaling down).")
    facts = []
    if r.get("rating"):
        facts.append(f"rated {r['rating']}★")
    if r.get("times_cooked"):
        facts.append(f"cooked {r['times_cooked']}×")
    if r.get("last_cooked_at"):
        facts.append(f"last cooked {str(r['last_cooked_at'])[:10]}")
    if facts:
        lines.append(", ".join(facts).capitalize() + ".")

    lines += ["", "## Ingredients"]
    group = None
    for ing in r.get("ingredients") or []:
        g = (ing.get("group") or "").strip()
        if g != group and g:
            lines.append(f"**{g}**")
        group = g
        unit = (ing.get("unit") or "").strip()
        if unit.lower() in ("serving", "servings"):
            lines.append(f"- {ing.get('name')}")
            continue
        if scale == 1 and ing.get("original_text"):
            lines.append(f"- {ing['original_text']}")
            continue
        amt = float(ing.get("amount") or 0) * scale
        if scale > 1:
            amt = round_quantity(amt, unit, ing.get("name") or "")
        txt = " ".join(x for x in (_fmt_amount(amt), unit if unit != "count" else "",
                                   ing.get("name") or "") if x)
        lines.append(f"- {txt}")
    lines += ["", "## Steps"]
    for s in sorted(r.get("instructions") or [], key=lambda s: s.get("step_number") or 0):
        lines.append(f"{s.get('step_number')}. {s.get('text')}")
    if (r.get("user_notes") or "").strip():
        lines += ["", "## Family's notes from cooking it", r["user_notes"].strip()]
    if r.get("source_url"):
        lines += ["", f"Source: {r['source_url']}"]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 4. plan_week
# ---------------------------------------------------------------------------

def _active_pool(include_sc: bool) -> list[dict]:
    pool = library.all_active()
    if include_sc:
        return pool
    return [r for r in pool if "slow_cooker" not in {(e or "").lower() for e in r.get("equipment") or []}]


def _slot(i: int, s: SlotResult, added_via: str | None = None, cut: str | None = None) -> dict:
    d = {"slot": i, "recipe_id": s.recipe.get("id"), "added_via": added_via or s.added_via,
         "score": s.score, "relaxation_level": s.relaxation_level,
         "reasons": list(s.reasons), "relaxations": list(s.relaxations_applied)}
    if cut and d["added_via"] == "protein_target":
        d["target_cut"] = cut
    return d


def plan_week(by: str, week: str = "this", meals: int | None = None,
              must_include: list[str] | None = None, use_up: str = "",
              avoid: list[str] | None = None, slow_cooker: bool | None = None) -> str:
    week = _week(week)
    if week == "draft":
        raise ToolError('plan_week makes a draft for "this" or "next" week.')
    rules = load_rules()
    hh = rules.get("household") or {}
    n = int(meals or hh.get("meals_per_week_default") or 5)
    if not 1 <= n <= 7:
        raise ToolError("meals must be between 1 and 7.")
    include_sc = bool(hh.get("slow_cooker_default", True)) if slow_cooker is None else bool(slow_cooker)
    eff_rules = with_equipment_target(rules, "slow_cooker", include_sc)
    lib = library.get_all()
    history = kv_get(KEY_HISTORY, []) or []

    pinned = []
    for rid in must_include or []:
        r = lib.get(rid)
        if not r:
            raise ToolError(f"No recipe with id {rid!r}. Find it with search_recipes, or add it with add_recipe first.")
        pinned.append(r)
    if len(pinned) > n:
        raise ToolError(f"{len(pinned)} meals in must_include but only {n} meals planned.")
    avoid_ids = set(avoid or []) | {r["id"] for r in pinned}
    pool = [r for r in _active_pool(include_sc) if r.get("id") not in avoid_ids]

    slots: list[dict] = [{"slot": i, "recipe_id": r["id"], "added_via": "chat_pick",
                          "score": 0.0, "relaxation_level": 0, "reasons": ["asked for in chat"],
                          "relaxations": []} for i, r in enumerate(pinned)]
    chosen = list(pinned)
    notes = []
    req = parse_request(use_up) if use_up else None
    if req and len(chosen) < n:
        try:
            res = generate_lineup(1, eff_rules, pool, history=history, target_cut=req["cut"],
                                  target_library=[r for r in library.all_active()
                                                  if r.get("id") not in avoid_ids])
        except Exception:
            res = LineupResult()
        if res.target_note:
            notes.append(res.target_note)
        for s in res.slots:
            if s.added_via == "protein_target":
                slots.append(_slot(len(slots), s, cut=req["cut"]))
                chosen.append(s.recipe)
    extra = extend_lineup(chosen, n - len(chosen), eff_rules, pool, history=history)
    for s in extra:
        slots.append(_slot(len(slots), s))
        chosen.append(s.recipe)
    if len(slots) < n:
        notes.append(f"Only found {len(slots)} meals that fit the rules; the library ran short.")

    previous = kv_get(KEY_PENDING, None)
    pending = {"n": len(slots), "meals": slots, "updated_at": _now_iso(),
               "include_slow_cooker": include_sc, "target": _TO_STORE[week],
               "created_by": by, "last_edited_by": by}
    if req:
        pending["protein_request"] = req
    kv_put(KEY_PENDING, pending)
    log_event(EVT_PLAN_PROPOSED, {
        "n": len(slots), "is_regenerate": False, "protein_request": req, "by": by, "via": "chat",
        "meals": [{"recipe_id": r.get("id"), "title": r.get("title"),
                   "added_via": s["added_via"], "cuisines": r.get("cuisines") or [],
                   "proteins": r.get("proteins") or [], "carbs": r.get("carbs") or []}
                  for s, r in zip(slots, chosen)],
    })

    lib = library.get_all() if extra or pinned else lib
    out = [f"Draft for {week} week saved ({len(slots)} dinners). Nothing is confirmed yet."]
    if previous and previous.get("meals"):
        out.append(f"(This replaced the earlier draft{' by ' + previous['created_by'] if previous.get('created_by') else ''}.)")
    out.append(_plan_text("draft", pending, {r["id"]: r for r in chosen}))
    mix = _mix_summary(chosen, rules)
    if mix:
        out.append(mix)
    for i, r in enumerate(pinned):
        prob = _hard_rule_problem(r, [c for c in chosen if c is not r], rules, history)
        if prob:
            notes.append(f"Heads-up: {r.get('title')} breaks a household rule ({prob}).")
    out += notes
    out.append("Next: change any meal with suggest_swaps / change_plan, or confirm_plan when they're happy.")
    return "\n\n".join(out)


# ---------------------------------------------------------------------------
# 5. suggest_swaps / 6. change_plan
# ---------------------------------------------------------------------------

def _lineup(plan: dict, lib: dict) -> list[dict]:
    return [lib.get(m.get("recipe_id")) or {"id": m.get("recipe_id")} for m in plan.get("meals") or []]


def suggest_swaps(week: str, slot: int, protein: str = "", cuisine: str = "",
                  query: str = "", slow_cooker_only: bool = False, count: int = 5) -> str:
    week = _week(week)
    plan = _load_week(week)
    if not plan:
        raise ToolError(f"There's no {week} plan yet.")
    meals = plan.get("meals") or []
    if not 1 <= slot <= len(meals):
        raise ToolError(f"slot must be between 1 and {len(meals)}.")
    lib = library.get_all()
    lineup = _lineup(plan, lib)
    rules = load_rules()
    history = kv_get(KEY_HISTORY, []) or []
    idx = slot - 1
    current = lineup[idx]
    n = max(1, min(int(count or 5), 10))

    if query:
        res = swap_mod.search_recipes(query, idx, lineup, rules, history, n=n)
    else:
        res = swap_mod.get_swap_candidates(
            idx, lineup, rules, history,
            # cuisine + protein together would make the swap module fetch
            # from Spoonacular (paid points); filter cuisine afterwards instead.
            cuisine=None if protein else (cuisine or None),
            protein=protein or None,
            cut=meals[idx].get("target_cut"),
            equipment="slow_cooker" if slow_cooker_only else None,
            n=n * 2 if (protein and cuisine) else n)
        if protein and cuisine:
            res.candidates = [c for c in res.candidates
                              if cuisine.lower() in [x.lower() for x in c.recipe.get("cuisines") or []]][:n]
    if not res.candidates:
        return (f"No good replacements for {current.get('title')} with those filters. "
                "Try other filters, a search word, or write a new recipe with add_recipe.")
    out = [f"Options to replace {current.get('title')} ({_WEEK_LABEL[week].lower()}, meal {slot}), best first:"]
    for c in res.candidates:
        warn = f" ⚠ {c.warning}" if c.warning else ""
        why = f" — {'; '.join(c.reasons[:2])}" if c.reasons else ""
        out.append(f"- {_recipe_line(c.recipe)}{why}{warn}")
    if res.note:
        out.append(res.note)
    out.append("Use change_plan with action \"replace\" to make the swap.")
    return "\n".join(out)


def change_plan(by: str, week: str, action: str, slot: int | None = None,
                recipe_id: str = "") -> str:
    week = _week(week)
    action = (action or "").lower().strip()
    if action not in ("replace", "add", "remove"):
        raise ToolError('action must be "replace", "add" or "remove".')
    plan = _load_week(week)
    if not plan:
        raise ToolError(f"There's no {week} plan yet. Use plan_week to start one.")
    meals = plan.get("meals") or []
    lib = library.get_all()
    rules = load_rules()
    history = kv_get(KEY_HISTORY, []) or []

    new_recipe = None
    if action in ("replace", "add"):
        new_recipe = lib.get(recipe_id)
        if not new_recipe:
            raise ToolError(f"No recipe with id {recipe_id!r}.")
        if any(m.get("recipe_id") == recipe_id for m in meals):
            raise ToolError(f"{new_recipe.get('title')} is already in this plan.")
    if action in ("replace", "remove"):
        if slot is None or not 1 <= int(slot) <= len(meals):
            raise ToolError(f"slot must be between 1 and {len(meals)}.")
        idx = int(slot) - 1
        if meals[idx].get("cooked_at"):
            raise ToolError(f"Meal {slot} is already marked cooked, so it stays.")
    else:
        idx = len(meals)
        if len(meals) >= 7:
            raise ToolError("That week already has 7 dinners.")

    old_id = meals[idx].get("recipe_id") if action != "add" else None
    old_title = (lib.get(old_id) or {}).get("title", old_id) if old_id else None
    entry = {"recipe_id": recipe_id, "added_via": "chat", "added_by": by}
    if action == "replace":
        if week == "draft":
            entry.update(slot=idx)
        meals[idx] = entry
    elif action == "add":
        if week == "draft":
            entry.update(slot=idx)
        meals.append(entry)
    else:
        meals.pop(idx)
        if not meals:
            raise ToolError("That would leave the week empty. Replace the meal instead.")
    if week == "draft":
        for i, m in enumerate(meals):
            m["slot"] = i
        plan["n"] = len(meals)
    plan["meals"] = meals
    _save_week(week, plan, by)

    if action == "replace":
        log_event(EVT_SLOT_SWAPPED, {"slot": idx, "old_recipe_id": old_id, "new_recipe_id": recipe_id,
                                     "week_target": week, "by": by, "via": "chat"})
    done = {"replace": f"Swapped {old_title} for {new_recipe.get('title') if new_recipe else ''}.",
            "add": f"Added {new_recipe.get('title') if new_recipe else ''}.",
            "remove": f"Removed {old_title}."}[action]
    out = [done]
    lineup = _lineup(plan, lib)
    if new_recipe:
        prob = _hard_rule_problem(new_recipe, [r for r in lineup if r.get("id") != recipe_id], rules, history)
        if prob and week == "draft":
            out.append(f"Heads-up: it breaks a household rule ({prob}).")
    out.append(_plan_text(week, plan, lib))
    if week != "draft":
        out.append("The grocery list for this week will rebuild from the new meals.")
    mix = _mix_summary([r for r in lineup if r.get("title")], rules)
    if mix:
        out.append(mix)
    return "\n\n".join(out)


# ---------------------------------------------------------------------------
# 7. confirm_plan
# ---------------------------------------------------------------------------

def confirm_plan(by: str, week: str = "") -> str:
    pending = kv_get(KEY_PENDING, None)
    if not pending or not pending.get("meals"):
        raise ToolError("There's no draft to confirm. Use plan_week to make one.")
    target = _TO_STORE[_week(week)] if week else (pending.get("target") or weeks.CURRENT)
    if target not in (weeks.CURRENT, weeks.NEXT):
        raise ToolError('week must be "this" or "next".')
    rules = load_rules()
    try:
        landed, plan = plan_ops.confirm_lineup(
            pending["meals"], rules, bool(pending.get("include_slow_cooker", True)), target, by=by)
    except plan_ops.MissingRecipeError:
        raise ToolError("A meal in the draft points at a recipe that's no longer in the library. Replace it first.")
    lib = library.get_all()
    label = _FROM_STORE[landed]
    out = [f"Confirmed as {label} week (week {plan['week_number']})."]
    if target == weeks.NEXT and landed == weeks.CURRENT:
        out.append("This week was empty, so it became this week's plan.")
    out.append(_plan_text(label, plan, lib))
    out.append("Use grocery_list to see what to buy.")
    return "\n\n".join(out)


# ---------------------------------------------------------------------------
# 8. add_recipe
# ---------------------------------------------------------------------------

def _slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (t or "").lower()).strip("_")


def _ingredient_vocab(lib: dict) -> dict[str, int]:
    """ingredient name the grocery list merges on → how many recipes use it."""
    counts: dict[str, int] = {}
    for r in lib.values():
        if r.get("status") == "retired":
            continue
        for k in {ingredient_key(i.get("name") or "") for i in r.get("ingredients") or []}:
            if k:
                counts[k] = counts.get(k, 0) + 1
    return counts


def add_recipe(by: str, recipe: dict, add_to_week: str = "", replace_slot: int | None = None,
               allow_duplicate: bool = False, keep_new_names: bool = False) -> str:
    """Validate → standardize → save, the same record shape as every other
    library recipe, so the grocery list treats it like any other."""
    recipe = {k: v for k, v in dict(recipe).items() if v is not None}
    for k in ("id", "status", "times_cooked", "last_cooked_at", "rating", "rated_at", "added_at"):
        recipe.pop(k, None)  # the app owns these
    errs = validate_recipe(recipe)
    if errs:
        raise ToolError("Not saved. Fix these and try again:\n- " + "\n- ".join(errs))
    lib = library.get_all()
    if not allow_duplicate:
        slug = _slug(recipe["title"])
        for r in lib.values():
            if _slug(r.get("title")) == slug and r.get("status") != "retired":
                raise ToolError(
                    f"Not saved: the library already has {r.get('title')} (id `{r.get('id')}`"
                    f"{', marked never again' if r.get('status') == 'never_again' else ''}). "
                    "Use that one, or call add_recipe again with allow_duplicate true if this is a different dish.")

    std = standardize(recipe, _ingredient_vocab(lib), kv_get("preferences", {}) or {})
    if std["errors"]:
        raise ToolError("Not saved. Fix these and try again:\n- " + "\n- ".join(std["errors"]))
    if std["near_misses"] and not keep_new_names:
        lines = [f"- \"{m['name']}\" — the library calls it \"{m['suggest']}\" "
                 f"(in {m['uses']} recipe{'s' if m['uses'] != 1 else ''})" for m in std["near_misses"]]
        raise ToolError(
            "Not saved yet. These ingredient names are close to ones the library already uses, and "
            "the grocery list only combines lines whose names match exactly:\n" + "\n".join(lines)
            + "\nUse the library's name, or, if it really is a different ingredient, ask the person and "
              "call add_recipe again with keep_new_names true.")

    rec = with_defaults(std["recipe"], source="claude_chat")
    rec["added_by"] = by
    rid = library.save(rec)
    out = [f"Saved {recipe['title']} to the recipe library (id `{rid}`). "
           "It's on the grocery list like any other recipe whenever it's planned."]
    if std["store_matches"]:
        out.append("Already linked to your saved store products: "
                   + ", ".join(f"{n} → {p}" for n, p in std["store_matches"]) + ".")
    if std["new_items"]:
        out.append("New to your shopping list (Smart Cart matches these at the store when you "
                   "build the cart, as it does today): " + ", ".join(std["new_items"]) + ".")
    if add_to_week:
        action = "replace" if replace_slot else "add"
        out.append(change_plan(by, add_to_week, action, replace_slot, rid))
    return "\n\n".join(out)


# ---------------------------------------------------------------------------
# 9. grocery_list
# ---------------------------------------------------------------------------

def grocery_list(week: str = "this", include_cooked: bool = False) -> str:
    week = _week(week)
    plan = _load_week(week)
    if not plan:
        raise ToolError(f"There's no {week} plan yet.")
    lib = library.get_all()
    meals = [m for m in plan.get("meals") or [] if include_cooked or not m.get("cooked_at")]
    ids = [m.get("recipe_id") for m in meals if m.get("recipe_id") in lib]
    if not ids:
        return "Every meal in that week is already cooked, so there's nothing left to buy."
    size = _household_size(load_rules())

    class _Lib:  # one library fetch for the whole aggregation
        @staticmethod
        def get(rid):
            return lib.get(rid)

    items = grocery.aggregate_grocery_list(ids, size, library=_Lib)
    out = [f"Shopping list for {', '.join(lib[i].get('title') for i in ids)} (household of {size}):"]
    cat = None
    for it in items:
        if it["category"] != cat:
            cat = it["category"]
            out.append(f"\n**{cat}**")
        qty = _fmt_amount(it["quantity"])
        unit = it["unit"] if it["unit"] not in ("count", "") else ""
        out.append(f"- {' '.join(x for x in (qty, unit, it['item_name']) if x)} _({it['notes']})_")
    out.append("\nPantry basics (salt, pepper, oil) are left off. To send this to the City Market "
               "cart, open Smart Cart → this week → Make grocery list.")
    return "\n".join(out)
