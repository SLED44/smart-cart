"""
mealplan/weeks.py
-----------------
This week's plan and next week's plan, side by side.

KV keys:
    current_plan  — the week you're cooking now
    next_plan     — a confirmed plan waiting its turn (optional)

Each plan is ``{week_number, confirmed_at, meals: [{recipe_id, added_via,
cooked_at?}], include_slow_cooker, grocery_list_generated_at}``. A slot's
``cooked_at`` is stamped by the cook screen's "Made it" (or the ✓ toggle on
the plan screen); when every slot has one, the week is complete and the home
screen offers "Move on to next week", which promotes ``next_plan`` to
``current_plan``. Nothing flips on its own — the button is the only way.

Plans are also appended to ``meal_plan_history`` at confirm time; edits here
(swap / add / remove) rewrite that history entry too, so the recently-cooked
penalty and variety math see the meals actually planned.
"""

from datetime import datetime, timezone

from supabase_kv import kv_delete, kv_get, kv_put

KEY_CURRENT_PLAN = "current_plan"
KEY_NEXT_PLAN = "next_plan"
KEY_HISTORY = "meal_plan_history"

CURRENT = "current"
NEXT = "next"
_KEYS = {CURRENT: KEY_CURRENT_PLAN, NEXT: KEY_NEXT_PLAN}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def key_for(week: str) -> str:
    return _KEYS[week]


def load(week: str) -> dict | None:
    plan = kv_get(key_for(week), None)
    return plan if plan and plan.get("meals") else None


def progress(plan: dict | None) -> tuple[int, int]:
    """(meals cooked, meals planned)."""
    meals = (plan or {}).get("meals") or []
    return sum(1 for m in meals if m.get("cooked_at")), len(meals)


def is_complete(plan: dict | None) -> bool:
    done, total = progress(plan)
    return total > 0 and done == total


def save(week: str, plan: dict, *, meals_changed: bool = False) -> None:
    """Persist ``plan`` under ``week``. ``meals_changed`` marks the grocery
    list stale and syncs the matching history entry."""
    plan["updated_at"] = _now_iso()
    if meals_changed:
        plan["grocery_list_generated_at"] = None
        _sync_history(plan)
    kv_put(key_for(week), plan)


def _sync_history(plan: dict) -> None:
    """Rewrite the history entry for this plan (matched on confirmed_at)."""
    stamp = plan.get("confirmed_at")
    if not stamp:
        return
    history = kv_get(KEY_HISTORY, []) or []
    for i, h in enumerate(history):
        if h.get("confirmed_at") == stamp:
            history[i] = {**h, "meals": [
                {"recipe_id": m.get("recipe_id"), "added_via": m.get("added_via", "proposal")}
                for m in plan.get("meals") or []]}
            kv_put(KEY_HISTORY, history)
            return


def set_cooked(week: str, index: int, cooked: bool) -> bool:
    plan = load(week)
    meals = (plan or {}).get("meals") or []
    if not (0 <= index < len(meals)):
        return False
    if cooked:
        meals[index]["cooked_at"] = meals[index].get("cooked_at") or _now_iso()
    else:
        meals[index].pop("cooked_at", None)
    save(week, plan)
    return True


def find_uncooked(plan: dict | None, recipe_id: str) -> int | None:
    for i, m in enumerate((plan or {}).get("meals") or []):
        if m.get("recipe_id") == recipe_id and not m.get("cooked_at"):
            return i
    return None


def mark_cooked(recipe_id: str) -> str | None:
    """Stamp the first not-yet-cooked slot holding ``recipe_id`` — this
    week's plan first, then next week's (cooking a meal early counts).
    Returns the week it landed in, or None if neither plan has it."""
    for week in (CURRENT, NEXT):
        plan = load(week)
        in_plan = any(m.get("recipe_id") == recipe_id for m in (plan or {}).get("meals") or [])
        if not in_plan:
            continue
        i = find_uncooked(plan, recipe_id)
        if i is not None:
            plan["meals"][i]["cooked_at"] = _now_iso()
            save(week, plan)
        # A second Made it / notes save on a meal this week already ticked
        # stays here — it must not tick next week's copy of the same recipe.
        return week
    return None


def advance() -> dict | None:
    """Move next week's plan into this week. Returns the new current plan,
    or None when there's no next plan (this week is left alone)."""
    nxt = load(NEXT)
    if not nxt:
        return None
    nxt["started_at"] = _now_iso()
    kv_put(KEY_CURRENT_PLAN, nxt)
    kv_delete(KEY_NEXT_PLAN)
    return nxt


def confirm_target(current: dict | None) -> str:
    """Where a newly confirmed plan goes when the user asked for next week:
    next_plan while this week still has meals, otherwise straight to
    current_plan (nothing to queue behind)."""
    return NEXT if current and current.get("meals") else CURRENT
