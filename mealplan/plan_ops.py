"""
mealplan/plan_ops.py
--------------------
Confirming a pending lineup into a week — shared by the Propose screen's
"Confirm" button and the chat connector's ``confirm_plan`` tool, so both make
exactly the same writes:

    1. the plan goes to ``current_plan`` (or ``next_plan`` — see weeks.py)
    2. it is appended to ``meal_plan_history`` (capped)
    3. rules state is bumped (week counter, shrimp cadence, favorites)
    4. ``pending_lineup`` is cleared
    5. a ``plan_confirmed`` event is logged

Moved out of ``screens/mealplan_propose.py`` in Dec 2026.
"""

from datetime import datetime, timezone

from mealplan import library, weeks
from mealplan.event_log import EVT_PLAN_CONFIRMED, log_event
from mealplan.rules import bump_state_after_confirm, save_rules
from supabase_kv import kv_delete, kv_get, kv_put

KEY_PENDING_LINEUP = "pending_lineup"
KEY_HISTORY = "meal_plan_history"
HISTORY_CAP = 26  # 6 months of weekly plans


class MissingRecipeError(ValueError):
    """A slot points at a recipe id the library doesn't have."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def confirm_lineup(meals: list[dict], rules: dict, include_sc: bool = True,
                   target: str = weeks.CURRENT, by: str | None = None) -> tuple[str, dict]:
    """Confirm ``meals`` (pending-lineup slots) as a week's plan.

    ``target`` is where the user asked for it (``weeks.CURRENT`` or
    ``weeks.NEXT``); "next" falls back to this week when this week is empty.
    ``by`` records who confirmed it (the chat connector passes the person's
    name; the app leaves it None).

    Returns ``(week_it_landed_in, plan)``. Raises MissingRecipeError, before
    writing anything, when a slot names a recipe that isn't in the library.
    """
    lib = library.get_all()  # one fetch; reused for recipes + telemetry titles
    recipes = [lib.get(m.get("recipe_id")) for m in meals if m.get("recipe_id")]
    recipes = [r for r in recipes if r]
    if not meals or len(recipes) != len(meals):
        raise MissingRecipeError("Some slots reference missing recipes.")

    week_number = int(((rules.get("state") or {}).get("current_week")) or 1)
    confirmed_at = _now_iso()

    plan = {
        "week_number":              week_number,
        "confirmed_at":             confirmed_at,
        "meals": [
            {"recipe_id": m["recipe_id"], "added_via": m.get("added_via", "proposal")}
            for m in meals
        ],
        "include_slow_cooker":       include_sc,
        "grocery_list_generated_at": None,
    }
    if by:
        plan["confirmed_by"] = by
    # "Plan next week" queues behind this week's plan (if there still is one);
    # otherwise the plan replaces this week, as before.
    if target == weeks.NEXT:
        target = weeks.confirm_target(weeks.load(weeks.CURRENT))
    kv_put(weeks.key_for(target), plan)

    history = kv_get(KEY_HISTORY, []) or []
    history.append(plan)
    kv_put(KEY_HISTORY, history[-HISTORY_CAP:])

    save_rules(bump_state_after_confirm(rules, recipes))
    kv_delete(KEY_PENDING_LINEUP)

    # summarize_for_dietitian correlates this with the most-recent
    # plan_proposed by week.
    data = {
        "week_number": week_number,
        "meals": [
            {"recipe_id": m["recipe_id"],
             "title":     (lib.get(m["recipe_id"]) or {}).get("title", ""),
             "added_via": m.get("added_via", "proposal")}
            for m in meals
        ],
    }
    if by:
        data["by"] = by
    log_event(EVT_PLAN_CONFIRMED, data, week=week_number)
    return target, plan
