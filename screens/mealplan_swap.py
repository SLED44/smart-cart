"""
Swap screen — replace one slot in the pending lineup.

Entry: ``st.session_state.mealplan_swap_slot_index`` is set by the propose
screen before navigating here. Filters (cuisine / protein / name) live in
session_state too so they survive reruns when the user hits "Give me 5 new".

Library-first; falls back to Spoonacular when both cuisine + protein are
specified and the library has fewer than 5 eligible candidates (PRD §10.2).

A 🎯 slot (``target_cut`` — "use up this protein") shows only recipes using
that cut, library only, and "Give me 5 new options" pages through the rest of
them. Unticking "Only <cut>" drops back to the normal protein filter.

Replacing a slow-cooker meal works the same way: "🍲 Only slow-cooker
recipes" (on by default) lists other slow-cooker recipes, any protein.

The 🔎 search box looks through the whole library by title / cuisine /
ingredient and ignores every filter above it, rule-breakers included (with a
warning) — you typed a name, so you get that recipe.

``mealplan_swap_target`` says which plan is being edited: "pending" (the
propose screen, default), or "current" / "next" (a confirmed week, from the
plan screen — see mealplan/weeks.py).
"""

from datetime import datetime, timezone

import streamlit as st

from mealplan import library, weeks
from mealplan.event_log import (
    EVT_RECIPE_NEVER_AGAIN,
    EVT_SLOT_SWAPPED,
    log_event,
)
from mealplan.rules import _VALID_PROTEINS, default_rules, load_rules, save_rules
from mealplan.swap import (
    get_swap_candidates,
    mark_never_again,
    search_recipes,
    uses_equipment,
)
from applog import get_logger

_log = get_logger(__name__)
from supabase_kv import kv_get, kv_put

from screens._shared import go
from screens import _recipe_view
from sc_design import reason_chips, planner_card
from recipe_units import format_minutes


def _meta_line(recipe: dict) -> str:
    """'Greek · chicken · 35 min' meta line for a candidate card."""
    bits = []
    if recipe.get("cuisines"):
        bits.append(", ".join(c.title() for c in recipe["cuisines"]))
    if recipe.get("proteins"):
        bits.append("/".join(recipe["proteins"]))
    if recipe.get("ready_in_minutes"):
        bits.append(format_minutes(recipe["ready_in_minutes"]))
    return " · ".join(bits)


def _status_chip(recipe: dict) -> tuple[str, str]:
    """Lead chip on a candidate card: rating stars if rated, else how many
    times it's been cooked (handoff candidate-card status chip)."""
    if recipe.get("rating"):
        return (_recipe_view.star_str(recipe["rating"]), "amber")
    n = int(recipe.get("times_cooked") or 0)
    return (f"Cooked {n}×" if n else "Never cooked", "sky")

KEY_PENDING_LINEUP = "pending_lineup"
KEY_HISTORY = "meal_plan_history"

_SLOT_KEY = "mealplan_swap_slot_index"
_CUISINE_KEY = "mealplan_swap_cuisine"
_PROTEIN_KEY = "mealplan_swap_protein"
_NAME_KEY = "mealplan_swap_name_search"
_SEEN_KEY = "mealplan_swap_seen_ids"
_INIT_KEY = "mealplan_swap_initialized_for"  # slot the filters were seeded for
_CUT_ONLY_KEY = "mealplan_swap_cut_only"     # 🎯 slot: restrict to its cut
_SC_ONLY_KEY = "mealplan_swap_sc_only"       # slow-cooker slot: restrict to slow cooker
_SEARCH_KEY = "mealplan_swap_search"         # whole-library search text
_TARGET_KEY = "mealplan_swap_target"         # "pending" | "current" | "next"
_PENDING = "pending"
_SLOW_COOKER = "slow_cooker"

# Selectbox/text widget keys — cleared between slots so the seeded protein
# isn't shadowed by a value the widget persisted from a previous slot.
_WIDGET_KEYS = ("mp_swap_cui_input", "mp_swap_pro_input", "mp_swap_name_input",
                "mp_swap_cut_only_input", "mp_swap_sc_only_input", "mp_swap_search_input")

_ANY = "any"


def _match_protein(recipe: dict | None) -> str:
    """The protein to pre-filter swap candidates by, so replacements match the
    meal being replaced (chicken→chicken, vegetarian→vegetarian). A meatless
    dish (proteins == ['plant']) matches 'plant'; a mixed dish matches its first
    real protein. Empty/unknown → 'any'."""
    proteins = [p.lower() for p in (recipe or {}).get("proteins", []) if p]
    if not proteins:
        return _ANY
    if set(proteins) <= {"plant"}:
        return "plant"
    for p in proteins:
        if p in _VALID_PROTEINS and p != "plant":
            return p
    return proteins[0] if proteins[0] in _VALID_PROTEINS else _ANY


def _target() -> str:
    return st.session_state.get(_TARGET_KEY) or _PENDING


def _load_plan(target: str) -> dict | None:
    if target == _PENDING:
        return kv_get(KEY_PENDING_LINEUP, None)
    return weeks.load(target)


def _back_screen(target: str) -> str:
    return "mealplan_propose" if target == _PENDING else "mealplan_active"


def _go_back(target: str):
    if target != _PENDING:
        st.session_state.mealplan_active_week = target
    _clear_session()
    go(_back_screen(target))


def render():
    target = _target()
    pending = _load_plan(target)
    slot_index = st.session_state.get(_SLOT_KEY)
    if not pending or slot_index is None:
        st.warning("No slot to swap. Open a plan from the meal-planner home first.")
        if st.button("← Back to meal-plan home", key="mp_swap_back_lost"):
            _clear_session()
            go("mealplan_home")
        return

    meals = pending.get("meals") or []
    if slot_index >= len(meals):
        st.warning("Slot is out of range. Returning to the plan.")
        _go_back(target)
        return

    # One library fetch for the whole render — library.get() is a full KV
    # round-trip, and this screen resolves recipes for the current pick, the
    # lineup, and every candidate card's reason chips.
    lib = library.get_all()
    current_slot = meals[slot_index]
    current_recipe = lib.get(current_slot.get("recipe_id")) if current_slot.get("recipe_id") else None

    if target == _PENDING:
        st.title(f"🔁 Replace slot {slot_index + 1}")
    else:
        which = "next week" if target == weeks.NEXT else "this week"
        st.title(f"🔁 Replace meal {slot_index + 1} · {which}")
    if current_recipe:
        st.caption(f"Currently: **{current_recipe.get('title','(untitled)')}** — "
                   f"{'/'.join(current_recipe.get('proteins') or []) or 'no proteins'}, "
                   f"{', '.join(current_recipe.get('cuisines') or []) or 'no cuisine'}")
    else:
        st.caption("Slot is empty — pick anything that fits.")

    rules = load_rules()
    history = kv_get(KEY_HISTORY, []) or []

    # Seed the protein filter from the meal being replaced on first entry for
    # this slot, so the default list matches it (chicken→chicken, veg→veg).
    # Only seeds once per slot — a user override (incl. "Any protein") sticks.
    init_for = (target, slot_index)
    if st.session_state.get(_INIT_KEY) != init_for:
        st.session_state[_PROTEIN_KEY] = _match_protein(current_recipe)
        st.session_state[_CUT_ONLY_KEY] = True
        st.session_state[_SC_ONLY_KEY] = True
        st.session_state[_INIT_KEY] = init_for

    target_cut = current_slot.get("target_cut")
    protein_req = pending.get("protein_request")

    # 🔎 Whole-library search — overrides every filter below when non-empty.
    search = _render_search_box()
    if search:
        _render_search_results(search, slot_index, meals, pending, rules, lib, target)
        return

    if target_cut:
        cut_only = st.checkbox(f"🎯 Only {target_cut} recipes",
                               value=bool(st.session_state.get(_CUT_ONLY_KEY, True)),
                               key="mp_swap_cut_only_input")
        if cut_only != st.session_state.get(_CUT_ONLY_KEY, True):
            st.session_state[_CUT_ONLY_KEY] = cut_only
            st.session_state[_SEEN_KEY] = []
            st.rerun()
    cut = target_cut if target_cut and st.session_state.get(_CUT_ONLY_KEY, True) else None

    # Slow-cooker meal → offer other slow-cooker recipes (any protein).
    equipment = None
    if not cut and uses_equipment(current_recipe, _SLOW_COOKER):
        sc_only = st.checkbox("🍲 Only slow-cooker recipes",
                              value=bool(st.session_state.get(_SC_ONLY_KEY, True)),
                              key="mp_swap_sc_only_input")
        if sc_only != st.session_state.get(_SC_ONLY_KEY, True):
            st.session_state[_SC_ONLY_KEY] = sc_only
            st.session_state[_SEEN_KEY] = []
            st.rerun()
        if st.session_state.get(_SC_ONLY_KEY, True):
            equipment = _SLOW_COOKER

    _render_filter_bar(rules, protein_disabled=bool(cut or equipment))

    cuisine = st.session_state.get(_CUISINE_KEY, _ANY)
    protein = st.session_state.get(_PROTEIN_KEY, _ANY)
    name_search = st.session_state.get(_NAME_KEY, "")

    if cut:
        have = (protein_req or {}).get("text") or cut
        st.caption(f"Using up **{have}** — showing only {cut} recipes from your "
                   f"library. “Give me 5 new options” pages through the rest.")
    elif equipment:
        st.caption("Showing other **slow-cooker** recipes (any protein). Untick "
                   "“Only slow-cooker recipes” to pick something else.")
    elif protein != _ANY:
        st.caption(f"Showing **{protein}** options to match this meal — "
                   f"change the Protein filter to broaden.")

    cuisine_arg = None if cuisine == _ANY else cuisine
    protein_arg = None if protein == _ANY else protein
    name_arg = name_search.strip() or None
    seen_ids = set(st.session_state.get(_SEEN_KEY, []))

    current_lineup = []
    for m in meals:
        rid = m.get("recipe_id")
        r = lib.get(rid) if rid else None
        current_lineup.append(r if r else {})

    with st.spinner("Finding candidates…"):
        result = get_swap_candidates(
            slot_index=slot_index,
            current_lineup=current_lineup,
            rules=rules,
            history=history,
            cuisine=cuisine_arg,
            protein=protein_arg,
            name_search=name_arg,
            seen_ids=seen_ids,
            cut=cut,
            equipment=equipment,
        )

    st.divider()
    _render_action_bar(result, target)

    if result.note:
        st.info(result.note)
    if result.spoonacular_attempted:
        if result.spoonacular_error:
            st.warning(f"Spoonacular query failed: {result.spoonacular_error}")
        else:
            st.caption(f"💡 Pulled fresh from Spoonacular to fill the gap "
                       f"(only happens when library has <5 hits for this filter combo).")

    st.divider()
    if not result.candidates and cut:
        if cuisine_arg or name_arg:
            st.warning(f"No more {cut} recipes match these filters. Clear the "
                       f"Cuisine filter to see the rest.")
        elif seen_ids:
            st.warning(f"You've seen every {cut} recipe in your library. "
                       f"**↻ Reset filters** starts the list over, or untick "
                       f"“Only {cut} recipes” to pick from any protein.")
        else:
            st.warning(f"No {cut} recipes in your library fit your rules. Untick "
                       f"“Only {cut} recipes” to pick from any protein, or add one "
                       f"via 📝 Paste a recipe.")
        return
    if not result.candidates and equipment:
        if seen_ids:
            st.warning("You've seen every slow-cooker recipe that fits. **↻ Reset "
                       "filters** starts the list over, or untick “Only slow-cooker "
                       "recipes”.")
        else:
            st.warning("No other slow-cooker recipes fit these filters. Clear the "
                       "Cuisine filter, or untick “Only slow-cooker recipes”.")
        return
    if not result.candidates:
        st.warning("No candidates after filtering. Try loosening the filter, or pick "
                   "different cuisine + protein for a Spoonacular fallback.")
        return

    # Trace + stash the alternatives presented so the eventual pick can record
    # what was shown vs. what was passed over.
    shown = [{"recipe_id": c.recipe.get("id"),
              "title":     c.recipe.get("title"),
              "score":     c.score,
              "source":    c.source}
             for c in result.candidates]
    st.session_state["mp_swap_shown"] = shown
    _log.info("SWAP slot %d: showing %d alternative(s): %s",
              slot_index + 1, len(shown),
              ", ".join(f"{s['title']}({s['score']:.0f})" for s in shown))

    for cand in result.candidates:
        _render_candidate_card(cand, slot_index, meals, pending, rules, lib, target, cut)


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

def _render_search_box() -> str:
    cur = st.session_state.get(_SEARCH_KEY, "")
    text = st.text_input(
        "🔎 Search all recipes", value=cur, key="mp_swap_search_input",
        placeholder="Type a recipe name or ingredient — e.g. katsu, salmon, chili",
        help="Searches your whole library and ignores the filters below.")
    if text != cur:
        st.session_state[_SEARCH_KEY] = text
        st.rerun()
    return text.strip()


def _render_search_results(query: str, slot_index: int, meals: list[dict], pending: dict,
                           rules: dict, lib: dict, target: str):
    history = kv_get(KEY_HISTORY, []) or []
    lineup = [lib.get(m.get("recipe_id")) or {} for m in meals]
    result = search_recipes(query, slot_index, lineup, rules, history)

    col_back, col_clear = st.columns([1, 1])
    with col_back:
        if st.button(f"← Back to {'propose' if target == _PENDING else 'plan'}",
                     key="mp_swap_back_search"):
            _go_back(target)
    with col_clear:
        if st.button("✕ Clear search", key="mp_swap_search_clear"):
            st.session_state.pop(_SEARCH_KEY, None)
            st.session_state.pop("mp_swap_search_input", None)
            st.rerun()

    if not result.candidates:
        st.warning(f"Nothing in your library matches “{query}”. (Never-again and "
                   f"retired recipes, and meals already in this plan, are left out.)")
        return
    st.caption(f"{len(result.candidates)} match{'es' if len(result.candidates) != 1 else ''} "
               f"for “{query}” across your whole library — filters ignored.")
    if result.note:
        st.info(result.note)
    st.session_state["mp_swap_shown"] = [
        {"recipe_id": c.recipe.get("id"), "title": c.recipe.get("title"),
         "score": c.score, "source": c.source} for c in result.candidates]
    for cand in result.candidates:
        _render_candidate_card(cand, slot_index, meals, pending, rules, lib, target)


# ---------------------------------------------------------------------------
# Filter bar + action bar
# ---------------------------------------------------------------------------

def _render_filter_bar(rules: dict, protein_disabled: bool = False):
    cuisines_all = (rules.get("cuisines") or {}).get("rotation_set") \
        or default_rules()["cuisines"]["rotation_set"]

    col_cui, col_pro = st.columns(2)
    with col_cui:
        cur = st.session_state.get(_CUISINE_KEY, _ANY)
        options = [_ANY] + sorted(cuisines_all)
        if cur not in options:
            cur = _ANY
        choice = st.selectbox(
            "Cuisine", options, index=options.index(cur),
            key=f"mp_swap_cui_input",
            format_func=lambda v: "Any cuisine" if v == _ANY else v.title())
        if choice != cur:
            st.session_state[_CUISINE_KEY] = choice
            st.session_state[_SEEN_KEY] = []  # reset paging on filter change
            st.rerun()
    with col_pro:
        cur = st.session_state.get(_PROTEIN_KEY, _ANY)
        options = [_ANY] + list(_VALID_PROTEINS)
        if cur not in options:
            cur = _ANY
        choice = st.selectbox(
            "Protein", options, index=options.index(cur),
            key=f"mp_swap_pro_input", disabled=protein_disabled,
            format_func=lambda v: "Any protein" if v == _ANY else v.title())
        if choice != cur:
            st.session_state[_PROTEIN_KEY] = choice
            st.session_state[_SEEN_KEY] = []
            st.rerun()


def _render_action_bar(result, target: str):
    col_back, col_reset, col_new = st.columns([1, 1, 2])
    with col_back:
        if st.button(f"← Back to {'propose' if target == _PENDING else 'plan'}",
                     key="mp_swap_back"):
            _go_back(target)
    with col_reset:
        if st.button("↻ Reset filters", key="mp_swap_reset"):
            # Clearing _INIT_KEY (and the widgets) → render re-seeds protein to
            # match the meal again.
            for k in (_CUISINE_KEY, _PROTEIN_KEY, _NAME_KEY, _SEEN_KEY, _INIT_KEY,
                      _CUT_ONLY_KEY, _SC_ONLY_KEY, *_WIDGET_KEYS):
                st.session_state.pop(k, None)
            st.rerun()
    with col_new:
        if st.button("🔄 Give me 5 new options", key="mp_swap_new",
                     use_container_width=True):
            # Add current ids to seen_ids → next render pulls a fresh page.
            seen = set(st.session_state.get(_SEEN_KEY, []))
            for cand in result.candidates:
                rid = cand.recipe.get("id")
                if rid:
                    seen.add(rid)
            st.session_state[_SEEN_KEY] = sorted(seen)
            st.rerun()


# ---------------------------------------------------------------------------
# Candidate card
# ---------------------------------------------------------------------------

def _render_candidate_card(cand, slot_index: int, meals: list[dict], pending: dict, rules: dict,
                           lib: dict, target: str = _PENDING, cut: str | None = None):
    recipe = cand.recipe
    rid = recipe.get("id", "")

    with st.container(border=True):
        col_body, col_actions = st.columns([5, 1])
        with col_body:
            # Status chip (rating stars if rated, else cooked-count) leads the
            # chip row, followed by the fit reasons vs. the rest of the lineup.
            others = [lib.get(m.get("recipe_id")) for i, m in enumerate(meals)
                      if i != slot_index and m.get("recipe_id")]
            others = [r for r in others if r]
            chip_items = [_status_chip(recipe)]
            chip_items += _recipe_view.recipe_reasons(recipe, others, rules)
            if cand.source == "spoonacular":
                chip_items.append(("✨ Fresh from Spoonacular", "neutral"))
            st.html(planner_card(
                recipe=recipe,
                label=(recipe.get("cuisines") or [""])[0].title() or "Candidate",
                title=recipe.get("title", "(untitled)"),
                meta=_meta_line(recipe),
                chips_html=reason_chips(chip_items),
                favorite=_recipe_view.is_favorite(recipe, rules),
            ))
            if cand.warning:
                st.caption(f"⚠ Outside your rules ({cand.warning}) — you can still pick it.")
            if cut:
                note = _recipe_view.cut_amount_note(recipe, cut,
                                                    pending.get("protein_request"), rules)
                if note:
                    st.caption(f"🎯 {note}")
            if recipe.get("user_notes"):
                st.caption(f"📝 _{recipe['user_notes'][:120]}_")
            with st.expander(f"Scoring detail · {cand.score:.0f}"):
                for r in cand.reasons:
                    st.caption(f"• {r}")
                for r in (cand.relaxations_applied or []):
                    st.caption(f"⚙ {r}")
        with col_actions:
            if st.button("Preview", key=f"mp_swap_preview_{rid}",
                         use_container_width=True):
                _recipe_view.open_preview(recipe, _recipe_view.compute_scale(recipe, rules))
            if st.button("Pick", type="primary", key=f"mp_swap_pick_{rid}",
                         use_container_width=True):
                _apply_pick(rid, slot_index, meals, pending, source=cand.source,
                            target=target, cut=cut)
                return
            if st.button("🚫 Never make", key=f"mp_swap_never_{rid}",
                         use_container_width=True):
                new_rules = mark_never_again(rid, rules)
                save_rules(new_rules)
                log_event(EVT_RECIPE_NEVER_AGAIN, {
                    "recipe_id": rid,
                    "title":     recipe.get("title", ""),
                    "via":       "swap_screen",
                })
                # Remove from seen_ids isn't necessary — it's never_again now,
                # so future evaluate_candidate calls reject it.
                st.rerun()


# ---------------------------------------------------------------------------
# Apply pick
# ---------------------------------------------------------------------------

def _apply_pick(rid: str, slot_index: int, meals: list[dict], pending: dict, source: str,
                target: str = _PENDING, cut: str | None = None):
    cuisine = st.session_state.get(_CUISINE_KEY, _ANY)
    protein = st.session_state.get(_PROTEIN_KEY, _ANY)
    name_search = st.session_state.get(_NAME_KEY, "")
    search = (st.session_state.get(_SEARCH_KEY) or "").strip()
    if search:
        cut = None  # search ignores the cut filter, so the pick isn't a 🎯 match
        added_via = "search"
    elif cut:
        added_via = "protein_target"
    elif name_search:
        added_via = "manual_search"
    elif cuisine != _ANY or protein != _ANY:
        added_via = "swap_filtered"
    else:
        added_via = "swap_unfiltered"

    # Telemetry — capture the swap with old + new + filters so summary
    # can spot persistently-swapped recipes (candidates for rule changes).
    old_meal = meals[slot_index] if slot_index < len(meals) else {}
    old_rid = old_meal.get("recipe_id")
    old_recipe = library.get(old_rid) if old_rid else None
    new_recipe = library.get(rid)
    shown = st.session_state.get("mp_swap_shown") or []
    passed_over = [s for s in shown if s.get("recipe_id") != rid]
    _log.info("SWAP slot %d: picked %r over %d other(s): %s",
              slot_index + 1, (new_recipe or {}).get("title", rid),
              len(passed_over),
              ", ".join(f"{s['title']}({s['score']:.0f})" for s in passed_over))

    log_event(EVT_SLOT_SWAPPED, {
        "slot":           slot_index,
        "old_recipe_id":  old_rid,
        "old_title":      (old_recipe or {}).get("title", ""),
        "new_recipe_id":  rid,
        "new_title":      (new_recipe or {}).get("title", ""),
        "cuisine_filter": None if cuisine == _ANY else cuisine,
        "protein_filter": None if protein == _ANY or cut else protein,
        "target_cut":     cut,
        "name_search":    name_search.strip() if name_search else "",
        "search":         search,
        "plan":           target,
        "source":         source,
        "added_via":      added_via,
        "alternatives_shown": shown,
        "passed_over":    passed_over,
    })

    if target != _PENDING:
        # Confirmed week: plain slot shape; the new meal hasn't been cooked.
        meals[slot_index] = {"recipe_id": rid, "added_via": added_via}
        pending["meals"] = meals
        weeks.save(target, pending, meals_changed=True)
        st.session_state["mealplan_active_flash"] = (
            f"Swapped in {(new_recipe or {}).get('title', 'the new meal')}. "
            f"Regenerate the grocery list if you already made one.")
        _go_back(target)
        return

    meals[slot_index] = {
        "slot":             slot_index,
        "recipe_id":        rid,
        "added_via":        added_via,
        # Reasons/score are not recomputed here; lineup_meta on the propose
        # screen recomputes against current_lineup anyway, so the per-slot
        # rationale for swapped recipes is intentionally light.
        "reasons":          [],
        "relaxations":      [],
        "score":            0,
        "relaxation_level": 0,
    }
    if cut:
        meals[slot_index]["target_cut"] = cut  # stays 🎯; Replace stays cut-only
    pending["meals"] = meals
    pending["updated_at"] = datetime.now(timezone.utc).isoformat()
    kv_put(KEY_PENDING_LINEUP, pending)

    _clear_session()
    go("mealplan_propose")


def _clear_session():
    for k in (_SLOT_KEY, _CUISINE_KEY, _PROTEIN_KEY, _NAME_KEY, _SEEN_KEY, _INIT_KEY,
              _CUT_ONLY_KEY, _SC_ONLY_KEY, _SEARCH_KEY, _TARGET_KEY, *_WIDGET_KEYS):
        st.session_state.pop(k, None)
