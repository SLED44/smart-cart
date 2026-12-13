"""
mealplan/_tests.py
------------------
Synthetic-library tests for rules + planner. No Supabase, no LLM, no network.

Run with:  python3 -m mealplan._tests
"""

import sys
import traceback

from mealplan.rules import (
    Evaluation,
    bump_state_after_confirm,
    default_rules,
    evaluate_candidate,
    relaxation_label,
    validate_rules,
)
from mealplan.planner import (
    LineupResult,
    NoCandidatesError,
    generate_lineup,
    lineup_meta,
    regenerate_lineup,
)


# ---------------------------------------------------------------------------
# Synthetic recipe factory + library
# ---------------------------------------------------------------------------

def R(
    id: str,
    title: str = "",
    cuisines=None,
    proteins=None,
    carbs=None,
    status: str = "active",
    last_cooked_at: str | None = None,
    equipment=None,
) -> dict:
    return {
        "id":             id,
        "title":          title or id.replace("_", " ").title(),
        "cuisines":       cuisines or [],
        "proteins":       proteins or [],
        "carbs":          carbs or [],
        "status":         status,
        "last_cooked_at": last_cooked_at,
        "equipment":      equipment or [],
    }


def synthetic_library() -> list[dict]:
    """A small but diverse library covering most rules engine paths."""
    return [
        # American (beef × 2 — testing absolute ceiling)
        R("burger_classic",       cuisines=["american"], proteins=["beef"],    carbs=["bread"]),
        R("burger_blue_cheese",   cuisines=["american"], proteins=["beef"],    carbs=["bread"]),
        R("meatloaf",             cuisines=["american"], proteins=["beef"],    carbs=["potato"]),
        # Italian
        R("chicken_parmesan",     cuisines=["italian"],  proteins=["chicken"], carbs=["pasta"]),
        R("salmon_lemon_pasta",   cuisines=["italian"],  proteins=["fish"],    carbs=["pasta"]),
        # Mexican
        R("chicken_tacos",        cuisines=["mexican"],  proteins=["chicken"], carbs=["bread"]),
        R("pork_carnitas",        cuisines=["mexican"],  proteins=["pork"],    carbs=["rice"]),
        # Japanese
        R("chicken_katsu",        cuisines=["japanese"], proteins=["chicken"], carbs=["rice"]),
        R("miso_glazed_salmon",   cuisines=["japanese"], proteins=["fish"],    carbs=["pasta"]),
        # Greek
        R("lamb_meatballs",       cuisines=["greek"],    proteins=["lamb"],    carbs=["bread"]),
        # Moroccan
        R("moroccan_pork",        cuisines=["moroccan"], proteins=["pork"],    carbs=["grain"]),
        # Vietnamese (vegetarian)
        R("tofu_banh_mi",         cuisines=["vietnamese"], proteins=["plant"], carbs=["pasta"]),
        # Shrimp
        R("shrimp_scampi",        cuisines=["italian"],  proteins=["shrimp"],  carbs=["pasta"]),
        # Spicy (should be filtered for mild households)
        R("spicy_thai_basil",     cuisines=["thai"],     proteins=["chicken"], carbs=["rice"],
          title="Spicy Thai Basil"),
        # Never again
        R("honey_garlic_salmon",  cuisines=["american"], proteins=["fish"],    carbs=["rice"],
          status="never_again"),
        # Salad
        R("greek_salad_bowl",     cuisines=["greek"],    proteins=["chicken"], carbs=["salad"]),
    ]


# ---------------------------------------------------------------------------
# Test framework — tiny so the test file is self-contained
# ---------------------------------------------------------------------------

class _T:
    """Mini test harness — green dot per pass, traceback per fail, summary."""
    def __init__(self):
        self.passes = 0
        self.failures: list[tuple[str, str]] = []

    def case(self, name: str):
        def deco(fn):
            try:
                fn()
                self.passes += 1
                print(f"  ✓ {name}")
            except Exception as e:
                self.failures.append((name, traceback.format_exc()))
                print(f"  ✗ {name}: {e}")
            return fn
        return deco

    def summary(self) -> int:
        total = self.passes + len(self.failures)
        print()
        print(f"--- {self.passes}/{total} passed ---")
        if self.failures:
            print()
            for name, tb in self.failures:
                print(f"FAIL: {name}")
                print(tb)
            return 1
        return 0


# ---------------------------------------------------------------------------
# Rules engine tests
# ---------------------------------------------------------------------------

def rules_tests(t: _T):
    print("\n== rules engine ==")

    @t.case("validate_rules: defaults are valid")
    def _():
        assert validate_rules(default_rules()) == []

    @t.case("tortilla is its own carb, uncapped by default")
    def _():
        from mealplan.rules import _merge_with_defaults
        from mealplan.spoonacular import infer_carbs
        rules = default_rules()
        assert rules["carb_limits"]["tortilla"] is None
        # A tortilla meal doesn't use up the once-a-week bread cap.
        lineup = [R("burger", proteins=["beef"], carbs=["bread"])]
        ev = evaluate_candidate(R("tacos", proteins=["pork"], carbs=["tortilla"]),
                                rules, lineup, [], 0)
        assert not any("soft cap" in r for r in ev.reasons), ev.reasons
        # Rules saved before the tortilla category existed still validate.
        old = default_rules()
        del old["carb_limits"]["tortilla"]
        assert validate_rules(_merge_with_defaults(old)) == []
        # Spoonacular imports tag tortillas (and chips) as tortilla, not bread.
        assert infer_carbs([{"name": "corn tortillas"}]) == ["tortilla"]
        assert infer_carbs([{"name": "tortilla chips"}]) == ["tortilla"]
        assert infer_carbs([{"name": "hamburger bun"}]) == ["bread"]

    @t.case("validate_rules: catches missing fields")
    def _():
        bad = default_rules()
        del bad["household"]["spice"]
        errs = validate_rules(bad)
        assert any("spice" in e for e in errs), errs

    @t.case("hard: exclusion list rejects")
    def _():
        rules = default_rules()
        rules["exclusions"] = ["burger_classic"]
        ev = evaluate_candidate(R("burger_classic", proteins=["beef"]), rules, [], [])
        assert not ev.eligible
        assert "exclusion" in ev.rejection_reason

    @t.case("hard: never_again status rejects")
    def _():
        ev = evaluate_candidate(R("x", status="never_again"), default_rules(), [], [])
        assert not ev.eligible

    @t.case("hard: pair-exclusion fires only when partner present")
    def _():
        rules = default_rules()
        rules["pair_exclusions"] = [["a", "b"]]
        a = R("a", proteins=["chicken"])
        b = R("b", proteins=["beef"])
        # b alone: a should be rejected when b is in lineup
        ev = evaluate_candidate(a, rules, [b], [])
        assert not ev.eligible
        # a alone (no b): should be eligible
        ev2 = evaluate_candidate(a, rules, [], [])
        assert ev2.eligible

    @t.case("hard: absolute protein ceiling never relaxed")
    def _():
        rules = default_rules()
        # Default: beef ceiling = 2. Two beef already in lineup, third rejected.
        lineup = [R("a", proteins=["beef"]), R("b", proteins=["beef"])]
        for level in range(5):
            ev = evaluate_candidate(R("c", proteins=["beef"]), rules, lineup, [], level)
            assert not ev.eligible, f"L{level} should still reject"

    @t.case("hard: vegetarian cap never relaxed")
    def _():
        # Make the test independent of the default ceiling value — pin
        # ceiling=1 explicitly so this case verifies the mechanism, not
        # the specific dietitian-default value.
        rules = default_rules()
        rules["protein_limits"]["plant"]["absolute_ceiling"] = 1
        lineup = [R("tofu", proteins=["plant"])]
        for level in range(5):
            ev = evaluate_candidate(R("lentil", proteins=["plant"]), rules, lineup, [], level)
            assert not ev.eligible, f"L{level} should reject second plant"

    @t.case("hard: shrimp cadence rejects when too recent")
    def _():
        rules = default_rules()
        rules["state"]["current_week"] = 5
        for entry in rules["protein_cadences"]:
            if entry["protein"] == "shrimp":
                entry["last_used_week"] = 3  # 2 weeks ago, cadence is 4
        for level in range(5):
            ev = evaluate_candidate(R("scampi", proteins=["shrimp"]), rules, [], [], level)
            assert not ev.eligible

    @t.case("hard: shrimp cadence passes when far enough back")
    def _():
        rules = default_rules()
        rules["state"]["current_week"] = 10
        for entry in rules["protein_cadences"]:
            if entry["protein"] == "shrimp":
                entry["last_used_week"] = 3
        ev = evaluate_candidate(R("scampi", proteins=["shrimp"]), rules, [], [], 0)
        assert ev.eligible

    @t.case("hard: spicy title rejected when household=mild")
    def _():
        ev = evaluate_candidate(
            R("spicy_thai", title="Spicy Thai Basil", proteins=["chicken"]),
            default_rules(), [], [], 0)
        assert not ev.eligible
        # Setting spice=hot lets it through
        rules = default_rules()
        rules["household"]["spice"] = "hot"
        ev2 = evaluate_candidate(
            R("spicy_thai", title="Spicy Thai Basil", proteins=["chicken"]),
            rules, [], [], 0)
        assert ev2.eligible

    @t.case("soft: variety penalty -20 cuisine, -15 protein, -15 carb")
    def _():
        rules = default_rules()
        lineup = [R("a", cuisines=["italian"], proteins=["chicken"], carbs=["pasta"])]
        # New italian/chicken/pasta candidate should take -50 vs base 100
        cand = R("b", cuisines=["italian"], proteins=["chicken"], carbs=["pasta"])
        ev = evaluate_candidate(cand, rules, lineup, [], 0)
        assert ev.eligible
        # No cap penalty since chicken has no max_per_week; no favorites bonus.
        # Recent-history off (empty history). Just variety: 100 - 20 - 15 - 15 = 50
        assert ev.score == 50, ev.score

    @t.case("soft: must-include cuisine adds +20")
    def _():
        rules = default_rules()
        # American is must-include; chicken has no caps.
        cand = R("burger", cuisines=["american"], proteins=["chicken"], carbs=["bread"])
        ev = evaluate_candidate(cand, rules, [], [], 0)
        assert ev.score == 120, ev.score

    @t.case("soft: favorite due cadence_weeks[0] adds +30")
    def _():
        rules = default_rules()
        rules["state"]["current_week"] = 5
        rules["favorites"] = [{
            "recipe_id":     "burger_classic",
            "cadence_weeks": [4, 6],
            "last_used_week": 1,   # 4 weeks ago → due
        }]
        cand = R("burger_classic", cuisines=["american"], proteins=["beef"], carbs=["bread"])
        ev = evaluate_candidate(cand, rules, [], [], 0)
        # 100 base + 30 favorite due + 20 must-include = 150
        assert ev.score == 150, ev.score

    @t.case("soft: favorite force window (cadence_weeks[1]) totals +50")
    def _():
        rules = default_rules()
        rules["state"]["current_week"] = 7
        rules["favorites"] = [{
            "recipe_id": "burger_classic", "cadence_weeks": [4, 6], "last_used_week": 1,
        }]
        cand = R("burger_classic", cuisines=["american"], proteins=["beef"], carbs=["bread"])
        ev = evaluate_candidate(cand, rules, [], [], 0)
        # 100 + 50 favorite (force) + 20 must-include = 170
        assert ev.score == 170, ev.score

    @t.case("soft: soft cap penalty -30 when beef max_per_week=1 exceeded")
    def _():
        rules = default_rules()
        lineup = [R("a", proteins=["beef"])]
        # Default beef.max_per_week=1, ceiling=2. Second beef is soft-cap breach.
        cand = R("b", proteins=["beef"], cuisines=["american"])
        ev = evaluate_candidate(cand, rules, lineup, [], 0)
        assert ev.eligible, "still eligible since under ceiling"
        # 100 base - 15 protein-variety + 20 must-include - 30 soft-cap = 75
        assert ev.score == 75, ev.score

    @t.case("soft: appliance bonus +10 when recipe matches default_appliance")
    def _():
        rules = default_rules()  # default_appliance = "air_fryer"
        cand_air = R("a", cuisines=["italian"], proteins=["chicken"],
                     carbs=["pasta"], equipment=["air_fryer", "sheet_pan"])
        cand_stove = R("b", cuisines=["italian"], proteins=["chicken"],
                       carbs=["pasta"], equipment=["stovetop"])
        ev_air = evaluate_candidate(cand_air, rules, [], [], 0)
        ev_stove = evaluate_candidate(cand_stove, rules, [], [], 0)
        # Same base (100, no must-include since italian's not must-include),
        # air-fryer recipe gets +10.
        assert ev_air.score - ev_stove.score == 10, (ev_air.score, ev_stove.score)

    @t.case("soft: recently cooked -40 from history")
    def _():
        rules = default_rules()
        rules["state"]["current_week"] = 5
        history = [
            {"week_number": 4, "meals": [{"recipe_id": "burger_classic"}]},
        ]
        cand = R("burger_classic", cuisines=["american"], proteins=["beef"], carbs=["bread"])
        ev = evaluate_candidate(cand, rules, [], history, 0)
        # 100 + 20 must-include - 40 recent = 80
        assert ev.score == 80, ev.score

    @t.case("L1: variety penalties lifted")
    def _():
        rules = default_rules()
        lineup = [R("a", cuisines=["italian"], proteins=["chicken"], carbs=["pasta"])]
        cand = R("b", cuisines=["italian"], proteins=["chicken"], carbs=["pasta"])
        ev0 = evaluate_candidate(cand, rules, lineup, [], 0)
        ev1 = evaluate_candidate(cand, rules, lineup, [], 1)
        assert ev1.score - ev0.score == 50, (ev0.score, ev1.score)
        assert any("variety" in r for r in ev1.relaxations_applied)

    @t.case("L2: favorites cadence bonus lifted")
    def _():
        rules = default_rules()
        rules["state"]["current_week"] = 7
        rules["favorites"] = [{
            "recipe_id": "burger_classic", "cadence_weeks": [4, 6], "last_used_week": 1,
        }]
        cand = R("burger_classic", cuisines=["american"], proteins=["beef"], carbs=["bread"])
        ev0 = evaluate_candidate(cand, rules, [], [], 0)
        ev2 = evaluate_candidate(cand, rules, [], [], 2)
        assert ev0.score - ev2.score == 50, (ev0.score, ev2.score)

    @t.case("L3: must-include cuisine bonus lifted")
    def _():
        rules = default_rules()
        cand = R("burger", cuisines=["american"], proteins=["chicken"], carbs=["bread"])
        ev0 = evaluate_candidate(cand, rules, [], [], 0)
        ev3 = evaluate_candidate(cand, rules, [], [], 3)
        assert ev0.score - ev3.score == 20, (ev0.score, ev3.score)

    @t.case("L4: soft caps no longer penalised — compared to L3 (only diff)")
    def _():
        # Compare L3 vs L4 to isolate the soft-cap relaxation. Comparing L0 vs L4
        # would conflate variety + must-include + soft-cap (all lifted by L4).
        rules = default_rules()
        lineup = [R("a", proteins=["beef"])]
        cand = R("b", proteins=["beef"], cuisines=["american"])
        ev3 = evaluate_candidate(cand, rules, lineup, [], 3)
        ev4 = evaluate_candidate(cand, rules, lineup, [], 4)
        # L3: variety+must-include both lifted, soft cap still -30 → base 100 - 30 = 70
        # L4: soft cap also lifted → base 100
        assert ev4.score - ev3.score == 30, (ev3.score, ev4.score)
        # Third beef still rejected (ceiling=2) even at L4
        lineup2 = [R("a", proteins=["beef"]), R("b", proteins=["beef"])]
        ev5 = evaluate_candidate(R("c", proteins=["beef"]), rules, lineup2, [], 4)
        assert not ev5.eligible

    @t.case("bump_state: increments week, stamps favorites + shrimp")
    def _():
        rules = default_rules()
        rules["state"]["current_week"] = 6
        rules["favorites"] = [{
            "recipe_id": "burger_classic", "cadence_weeks": [4, 6], "last_used_week": 2,
        }]
        confirmed = [
            R("burger_classic", proteins=["beef"]),
            R("shrimp_scampi",  proteins=["shrimp"]),
        ]
        new_rules = bump_state_after_confirm(rules, confirmed)
        assert new_rules["state"]["current_week"] == 7
        assert new_rules["state"]["shrimp_counter"] == 0
        # Favorites stamp
        fav = next(f for f in new_rules["favorites"] if f["recipe_id"] == "burger_classic")
        assert fav["last_used_week"] == 6
        # Shrimp cadence stamp
        sh = next(e for e in new_rules["protein_cadences"] if e["protein"] == "shrimp")
        assert sh["last_used_week"] == 6
        # last_plan_confirmed_at set
        assert new_rules["state"]["last_plan_confirmed_at"]

    @t.case("bump_state: shrimp_counter increments when no shrimp")
    def _():
        rules = default_rules()
        rules["state"]["current_week"] = 6
        rules["state"]["shrimp_counter"] = 2
        new_rules = bump_state_after_confirm(rules, [R("burger", proteins=["beef"])])
        assert new_rules["state"]["shrimp_counter"] == 3


# ---------------------------------------------------------------------------
# Planner tests
# ---------------------------------------------------------------------------

def planner_tests(t: _T):
    print("\n== planner ==")

    @t.case("generate_lineup: produces N unique recipes from a diverse library")
    def _():
        lib = synthetic_library()
        result = generate_lineup(5, default_rules(), lib)
        assert len(result) == 5
        ids = [s.recipe["id"] for s in result.slots]
        assert len(set(ids)) == 5, f"duplicate slot: {ids}"
        # never_again skipped
        assert "honey_garlic_salmon" not in ids
        # spicy_thai_basil should be filtered (household=mild)
        assert "spicy_thai_basil" not in ids

    @t.case("generate_lineup: respects must-include cuisines preference")
    def _():
        lib = synthetic_library()
        result = generate_lineup(5, default_rules(), lib)
        cuisines = set()
        for s in result.slots:
            cuisines.update(c.lower() for c in s.recipe.get("cuisines", []))
        # American, italian, or mexican must appear given the library + bonus.
        assert {"american", "italian", "mexican"} & cuisines

    @t.case("generate_lineup: hits absolute beef ceiling on all-beef library")
    def _():
        # Library is 4 beef recipes only; ceiling is 2. Asking for 3 must fail.
        lib = [
            R("a", proteins=["beef"]), R("b", proteins=["beef"]),
            R("c", proteins=["beef"]), R("d", proteins=["beef"]),
        ]
        try:
            generate_lineup(3, default_rules(), lib)
            raise AssertionError("expected NoCandidatesError on slot 3")
        except NoCandidatesError as e:
            assert e.slot_index == 2
            assert len(e.partial) == 2

    @t.case("identical-library fills all slots at L0 (variety penalty is soft)")
    def _():
        # PRD §8.2 design choice: variety penalties are scoring-only, not
        # eligibility-affecting. With 3 identical chicken-pasta-italian
        # recipes, slot 1+ gets -50 score but stays eligible → all 3 fill
        # at L0. Relaxation NEVER escalates under this PRD interpretation
        # except when hard rules zero out eligibility (in which case
        # relaxation can't help either — see the all-beef test).
        lib = [
            R("a", cuisines=["italian"], proteins=["chicken"], carbs=["pasta"]),
            R("b", cuisines=["italian"], proteins=["chicken"], carbs=["pasta"]),
            R("c", cuisines=["italian"], proteins=["chicken"], carbs=["pasta"]),
        ]
        result = generate_lineup(3, default_rules(), lib)
        assert len(result) == 3
        assert max(result.relaxations_used) == 0, result.relaxations_used
        # First slot scores highest (no variety penalty, must-include +20).
        # Subsequent slots eat the full -50 variety penalty.
        assert result.slots[0].score > result.slots[1].score

    @t.case("generate_lineup: forces favorites in once due")
    def _():
        rules = default_rules()
        rules["state"]["current_week"] = 10
        rules["favorites"] = [{
            "recipe_id": "lamb_meatballs", "cadence_weeks": [4, 6], "last_used_week": 1,
        }]
        result = generate_lineup(3, rules, synthetic_library())
        ids = {s.recipe["id"] for s in result.slots}
        assert "lamb_meatballs" in ids

    @t.case("regenerate_lineup: avoids prior set when alternates exist")
    def _():
        lib = synthetic_library()
        first = generate_lineup(3, default_rules(), lib)
        second = regenerate_lineup(3, default_rules(), lib,
                                   history=[], prior_lineup=first.recipes)
        first_ids = {s.recipe["id"] for s in first.slots}
        second_ids = {s.recipe["id"] for s in second.slots}
        # Library has > 3 eligible recipes — at least one slot should differ.
        assert first_ids != second_ids, (first_ids, second_ids)

    @t.case("recent-history penalty steers away from last week's meals")
    def _():
        rules = default_rules()
        rules["state"]["current_week"] = 5
        lib = synthetic_library()
        history = [
            {"week_number": 4, "meals": [
                {"recipe_id": "burger_classic"},
                {"recipe_id": "chicken_parmesan"},
            ]},
        ]
        result = generate_lineup(3, rules, lib, history=history)
        ids = {s.recipe["id"] for s in result.slots}
        # Library has chicken_tacos / chicken_katsu / katsu etc. — burger_classic
        # and chicken_parmesan should be deprioritised. Not absolute, but
        # extremely unlikely to be top scorers.
        assert "burger_classic" not in ids or "chicken_parmesan" not in ids, ids

    @t.case("extend_lineup grows a plan without disturbing or duplicating picks")
    def _():
        from mealplan.planner import extend_lineup
        lib = synthetic_library()
        base = generate_lineup(3, default_rules(), lib)
        existing = base.recipes
        extra = extend_lineup(existing, 2, default_rules(), lib)
        assert len(extra) == 2, len(extra)
        all_ids = [r["id"] for r in existing] + [s.recipe["id"] for s in extra]
        assert len(all_ids) == len(set(all_ids)), all_ids  # no dupes

    @t.case("extend_lineup stops cleanly when the pool can't fill the request")
    def _():
        from mealplan.planner import extend_lineup
        lib = synthetic_library()
        existing = generate_lineup(3, default_rules(), lib).recipes
        # ask for far more than the library can supply → fewer returned, no raise
        extra = extend_lineup(existing, 999, default_rules(), lib)
        got = {r["id"] for r in existing} | {s.recipe["id"] for s in extra}
        assert len(got) <= len(lib)

    @t.case("lineup_meta surfaces protein/cuisine/relaxation summary")
    def _():
        lib = synthetic_library()
        result = generate_lineup(4, default_rules(), lib)
        meta = lineup_meta(result, default_rules())
        assert sum(meta["protein_counts"].values()) >= 4
        assert sum(meta["cuisine_counts"].values()) >= 4
        assert "relaxation_summary" in meta

    @t.case("relaxation_label maps integer levels to readable strings")
    def _():
        assert "no relaxation" in relaxation_label(0)
        assert "variety" in relaxation_label(1)
        assert "favorites" in relaxation_label(2)
        assert "cuisine" in relaxation_label(3)
        assert "soft caps" in relaxation_label(4)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Ingredient rendering / scaling tests (screens/_recipe_view.py)
# ---------------------------------------------------------------------------

def recipe_view_tests(t: _T):
    from screens._recipe_view import format_ingredient_line

    can_tomato = {
        "amount": 1, "unit": "count", "name": "whole peeled tomatoes",
        "original_text": "1 (28-oz) can",
    }
    cans_beans = {
        "amount": 2, "unit": "count", "name": "cannellini beans",
        "original_text": "2 (15-oz) cans, drained",
    }
    cloves = {
        "amount": 4, "unit": "count", "name": "garlic",
        "original_text": "4 garlic cloves, thinly sliced",
    }

    @t.case("scaling down a can never shows a fractional can")
    def _():
        # 0.8x is the live household case (size 4 / serves 5).
        line = format_ingredient_line(can_tomato, 0.8)
        assert "0.8" not in line and "count" not in line, line
        # original phrasing (with size + 'can') survives, name re-attached
        assert "can" in line and "tomatoes" in line, line

    @t.case("scaling down rounds whole-item count back to original, not a fraction")
    def _():
        line = format_ingredient_line(cans_beans, 0.8)
        assert "1.6" not in line, line
        assert "2 (15-oz) cans" in line and "cannellini beans" in line, line

    @t.case("scaling up multiplies discrete units to a whole number")
    def _():
        assert format_ingredient_line(cans_beans, 2.0).strip() == "**4** cannellini beans"
        assert format_ingredient_line(can_tomato, 3.0).strip() == "**3** whole peeled tomatoes"

    @t.case("'count' placeholder unit is never shown to the cook")
    def _():
        # 4 cloves * 0.8 = 3.2 -> 3 (count changed, so no original fallback)
        line = format_ingredient_line(cloves, 0.8)
        assert line.strip() == "**3** garlic", line

    @t.case("recipes are cooked in whole batches — never scaled down")
    def _():
        from recipe_units import batch_scale
        assert batch_scale(4, 6) == 1      # serves-6 chili: full batch, leftovers
        assert batch_scale(4, 5) == 1      # the old ×0.8 pasta e fagioli case
        assert batch_scale(4, 4) == 1
        assert batch_scale(4, 2) == 2      # serves-2 pho: doubled
        assert batch_scale(4, 3) == 2      # never ×1.33 — that splits cans
        assert batch_scale(4, None) == 1   # missing yield defaults to 4

    @t.case("non-discrete units still scale with kitchen fractions")
    def _():
        broth = {"amount": 4, "unit": "cup", "name": "chicken broth",
                 "original_text": "4 cup chicken broth"}
        assert format_ingredient_line(broth, 0.5).strip() == "**2** cup chicken broth"

    @t.case("scaled amounts snap to nice increments, never ugly decimals")
    def _():
        def line(amt, unit, scale):
            return format_ingredient_line(
                {"amount": amt, "unit": unit, "name": "x", "original_text": ""},
                scale,
            )
        # 0.8x is the live household case. None of these may show a raw decimal.
        assert line(4, "cup", 0.8).startswith("**3¼**"), line(4, "cup", 0.8)      # 3.2 -> 3¼
        assert line(0.25, "tsp", 0.8).startswith("**¼**"), line(0.25, "tsp", 0.8)  # 0.2 -> ¼
        assert line(1, "tsp", 0.8).startswith("**¾**"), line(1, "tsp", 0.8)        # 0.8 -> ¾
        assert line(4, "oz", 0.8).startswith("**3**"), line(4, "oz", 0.8)          # 3.2 -> 3 (whole oz)
        for bad in (".2", "3.2", "0.8", "6⅜"):
            assert bad not in line(4, "cup", 0.8)

    @t.case("weights snap to half-pound increments — no 1.25 lb")
    def _():
        def lb(amt, scale):
            return format_ingredient_line(
                {"amount": amt, "unit": "lb", "name": "beef", "original_text": ""},
                scale,
            )
        assert lb(1.25, 1.0).strip() == "**1½** lb beef", lb(1.25, 1.0)
        assert lb(1.75, 1.0).strip() == "**2** lb beef", lb(1.75, 1.0)
        assert lb(0.3, 1.0).strip() == "**½** lb beef", lb(0.3, 1.0)   # floor, never 0

    @t.case("floor keeps a real ingredient from rounding away to zero")
    def _():
        tiny = {"amount": 0.25, "unit": "tsp", "name": "cayenne", "original_text": ""}
        assert format_ingredient_line(tiny, 0.1).strip() == "**¼** tsp cayenne"

    @t.case("unscaled recipe shows original_text, re-attaching a missing name")
    def _():
        # name absent from original_text → prefixed; present → shown verbatim
        assert format_ingredient_line(can_tomato, 1.0) == \
            "whole peeled tomatoes — 1 (28-oz) can"
        assert format_ingredient_line(cloves, 1.0) == \
            "4 garlic cloves, thinly sliced"

    @t.case("name-less original_text fragments never render alone")
    def _():
        # Live bug (Sticky Miso Salmon Bowls, 2026-07): pasted recipes carried
        # fragments like "zest + 1 tbsp juice" / "sliced, for serving" with the
        # food only in `name` — the cook screen showed the fragment by itself.
        zest = {"amount": 1, "unit": "tbsp", "name": "grapefruit",
                "original_text": "zest + 1 tbsp juice"}
        assert format_ingredient_line(zest, 1.0) == \
            "grapefruit — zest + 1 tbsp juice"
        cuke = {"amount": 1, "unit": "count", "name": "cucumber",
                "original_text": "sliced, for serving"}
        assert format_ingredient_line(cuke, 1.0) == \
            "cucumber — sliced, for serving"
        # discrete path at ≠1× keeps the name too (count unchanged → original)
        assert format_ingredient_line(cuke, 0.8) == \
            "cucumber — sliced, for serving"
        # amountless 'servings' placeholder rows get the same treatment
        lime = {"amount": 0, "unit": "servings", "name": "lime",
                "original_text": "wedges, for serving"}
        assert format_ingredient_line(lime, 1.0) == \
            "lime — wedges, for serving"

    @t.case("whole produce with a blank unit never renders as a fraction")
    def _():
        # "1 bell pepper" at 0.67x must not become "¾ bell pepper".
        pep = {"amount": 1, "unit": "", "name": "bell pepper",
               "original_text": "1 red bell pepper, diced"}
        line = format_ingredient_line(pep, 0.67)
        for bad in ("¾", "0.75", "0.67", ".67"):
            assert bad not in line, line
        onion = {"amount": 2, "unit": "", "name": "onion", "original_text": "2 onions"}
        assert format_ingredient_line(onion, 0.5).strip() == "**1** onion", \
            format_ingredient_line(onion, 0.5)

    @t.case("canned goods measured in oz show the can, not scaled ounces")
    def _():
        crushed = {"amount": 15, "unit": "oz", "name": "crushed tomatoes",
                   "original_text": "1 can (15 oz) crushed tomatoes"}
        line = format_ingredient_line(crushed, 0.67)
        assert "can" in line and "10" not in line, line

    @t.case("measured spices and eggplant-vs-egg are handled correctly")
    def _():
        pepper = {"amount": 1, "unit": "tsp", "name": "black pepper",
                  "original_text": "1 tsp black pepper"}
        assert "tsp" in format_ingredient_line(pepper, 0.5)  # stays measured
        egg = {"amount": 2, "unit": "", "name": "eggplant", "original_text": "2 eggplants"}
        assert format_ingredient_line(egg, 0.5).strip() == "**1** eggplant", \
            format_ingredient_line(egg, 0.5)  # eggplant is whole, not via 'egg'


# ---------------------------------------------------------------------------
# Grocery optional-add-on tests (mealplan/grocery.py)
# ---------------------------------------------------------------------------

def grocery_addon_tests(t: _T):
    from mealplan import grocery

    class _Lib:
        def __init__(self, recipes): self._r = {r["id"]: r for r in recipes}
        def get(self, rid): return self._r.get(rid)

    def ing(name, unit, original="", aisle=""):
        return {"name": name, "unit": unit, "original_text": original or name,
                "aisle": aisle, "amount": 0}

    recipe = {
        "id": "r1", "title": "Test Dish", "servings_original": 4,
        "ingredients": [
            ing("chicken", "lb", "1 lb chicken", "Meat"),          # real, not an addon
            ing("side salad", "serving", "Salad", "Produce"),       # offer
            ing("thyme leaves", "serving", "Fresh thyme leaves for garnish", "Produce"),
            ing("salt and pepper", "serving", "salt and pepper"),   # noise
            ing("olive oil", "serving", "Olive oil"),               # noise (staple+modifier)
            ing("a brush", "serving", "A brush"),                   # noise (equipment)
        ],
    }
    lib = _Lib([recipe])

    @t.case("addon collector offers sides/garnishes, drops staples + equipment")
    def _():
        addons = grocery.collect_optional_addons(["r1"], 4, library=lib)
        names = {a["name"] for a in addons}
        assert names == {"side salad", "thyme leaves"}, names

    @t.case("real-unit ingredients never appear as add-ons")
    def _():
        addons = grocery.collect_optional_addons(["r1"], 4, library=lib)
        assert all(a["name"] != "chicken" for a in addons)

    @t.case("addon collector de-duplicates across recipes")
    def _():
        r2 = dict(recipe, id="r2", title="Other")
        addons = grocery.collect_optional_addons(["r1", "r2"], 4, library=_Lib([recipe, r2]))
        assert sum(a["name"] == "side salad" for a in addons) == 1

    @t.case("addon display re-attaches a name missing from original_text")
    def _():
        r3 = {
            "id": "r3", "title": "Fragments", "servings_original": 4,
            "ingredients": [
                ing("lime", "serving", "wedges, for serving", "Produce"),
                ing("thyme leaves", "serving",
                    "Fresh thyme leaves for garnish", "Produce"),
            ],
        }
        addons = grocery.collect_optional_addons(["r3"], 4, library=_Lib([r3]))
        by_name = {a["name"]: a["display"] for a in addons}
        assert by_name["lime"] == "lime — wedges, for serving", by_name
        # name already present → verbatim
        assert by_name["thyme leaves"] == "Fresh thyme leaves for garnish", by_name

    @t.case("addon_to_item produces a hand-off-ready SmartCart Item")
    def _():
        addons = grocery.collect_optional_addons(["r1"], 4, library=lib)
        salad = next(a for a in addons if a["name"] == "side salad")
        item = grocery.addon_to_item(salad)
        assert item["item_name"] == "side salad"
        assert item["quantity"] == 1 and item["unit"] == ""
        assert item["category"] == "Produce" and item["source"] == "meal_plan"


def recipe_context_tests(t: _T):
    from mealplan import grocery
    from sc_design import recipe_context_card

    class _Lib:
        def __init__(self, recipes): self._r = {r["id"]: r for r in recipes}
        def get(self, rid): return self._r.get(rid)

    def ing(name, original):
        return {"name": name, "unit": "", "original_text": original, "amount": 1}

    lib = _Lib([
        {"id": "a", "title": "Beef & Broccoli", "ingredients": [
            ing("garlic", "3 garlic cloves, minced"),
            ing("garlic", "2 cloves garlic, for the sauce"),
            ing("green onions", "4 green onions, sliced"),
        ]},
        {"id": "b", "title": "Chili", "ingredients": [
            ing("garlic", "▢ 4 cloves garlic"),
            ing("tomatoes (canned)", "1 can diced tomatoes"),
        ]},
    ])

    @t.case("context_key ignores case, plurals, parens, prep and portion words")
    def _():
        k = grocery.context_key
        assert k("Cloves Garlic") == k("garlic") == "garlic"
        assert k("green onion") == k("Green Onions")
        assert k("tomatoes (canned)") == k("Tomato")
        assert k("fresh parsley") == k("parsley")
        # Parser output seen in run_log vs. the library's ingredient names.
        assert k("Canned Cannellini Bean") == k("cannellini beans (15 oz)")
        assert k("Shredded Carrot") == k("carrots, shredded")
        assert k("bell pepper") != k("pepper")

    @t.case("recipe_context nests each recipe's own lines under its title")
    def _():
        ctx = grocery.recipe_context(["a", "b"], library=lib)
        garlic = ctx[grocery.context_key("garlic")]
        assert [e["recipe"] for e in garlic] == ["Beef & Broccoli", "Chili"], garlic
        assert garlic[0]["lines"] == ["3 garlic cloves, minced",
                                      "2 cloves garlic, for the sauce"]
        assert garlic[1]["lines"] == ["4 cloves garlic"]   # bullet stripped
        assert len(ctx[grocery.context_key("green onions")]) == 1

    @t.case("recipe_context_card escapes text and is empty with no entries")
    def _():
        html = recipe_context_card([{"recipe": "Mac & <Cheese>", "lines": ["1 cup milk"]}])
        assert "Mac &amp; &lt;Cheese&gt;" in html and "1 cup milk" in html
        assert recipe_context_card([]) == ""


# ---------------------------------------------------------------------------
# Swap matching tests (mealplan/swap.py)
# ---------------------------------------------------------------------------

def swap_tests(t: _T):
    from mealplan import swap as _swap
    from mealplan import library as _libmod
    from mealplan import event_log as _evt

    # Synthetic library spanning several proteins. plant_beef is a meat dish
    # that merely *includes* a plant protein (the pasta-e-fagioli case).
    recipes = [
        R("chk_a", cuisines=["american"], proteins=["chicken"], carbs=["rice"]),
        R("chk_b", cuisines=["italian"],  proteins=["chicken"], carbs=["pasta"]),
        R("chk_c", cuisines=["greek"],    proteins=["chicken"], carbs=["potato"]),
        R("chk_d", cuisines=["thai"],     proteins=["chicken"], carbs=["rice"]),
        R("veg_a", cuisines=["mexican"],  proteins=["plant"],   carbs=["tortilla"]),
        R("veg_b", cuisines=["indian"],   proteins=["plant"],   carbs=["rice"]),
        R("veg_c", cuisines=["italian"],  proteins=["plant"],   carbs=["pasta"]),
        R("plant_beef", cuisines=["italian"], proteins=["plant", "beef"], carbs=["pasta"]),
        R("lamb_a", cuisines=["greek"],   proteins=["lamb"],    carbs=["rice"]),
        R("beef_a", cuisines=["american"], proteins=["beef"],   carbs=["bread"]),
        R("fish_a", cuisines=["american"], proteins=["fish"],   carbs=["potato"]),
    ]
    by_id = {r["id"]: r for r in recipes}

    def fake_filter(cuisine=None, protein=None, status=None, name_search=None):
        def keep(r):
            if protein and protein.lower() not in [p.lower() for p in r.get("proteins", [])]:
                return False
            if cuisine and cuisine.lower() not in [c.lower() for c in r.get("cuisines", [])]:
                return False
            return True
        return [r for r in recipes if keep(r)]

    # Patch the module-level surfaces get_swap_candidates touches.
    orig_filter, orig_get, orig_fb = _libmod.filter, _libmod.get, _evt.feedback_signals
    _libmod.filter = fake_filter
    _libmod.get = lambda rid: by_id.get(rid)
    _evt.feedback_signals = lambda *a, **k: {}
    try:
        rules = default_rules()

        @t.case("replacing a chicken meal returns >=3 chicken matches")
        def _():
            res = _swap.get_swap_candidates(0, [by_id["chk_a"]], rules, protein="chicken")
            matched = [c for c in res.candidates if c.protein_match]
            assert len(matched) >= 3, len(matched)
            assert all("chicken" in c.recipe["proteins"] for c in matched)

        @t.case("vegetarian match excludes dishes that also contain meat")
        def _():
            res = _swap.get_swap_candidates(0, [by_id["veg_a"]], rules, protein="plant")
            ids = {c.recipe["id"] for c in res.candidates if c.protein_match}
            assert "plant_beef" not in ids, ids
            assert ids == {"veg_b", "veg_c"} or "veg_b" in ids  # veg_a is the slot

        @t.case("thin protein (lamb) tops up with flagged fillers ranked last")
        def _():
            res = _swap.get_swap_candidates(0, [by_id["lamb_a"]], rules,
                                            protein="lamb", min_match=3)
            assert len(res.candidates) >= 3, len(res.candidates)
            # the only other lamb dish is the slot itself (excluded) → 0 real
            # matches, so all shown are fillers, and a note explains it.
            assert all(not c.protein_match for c in res.candidates)
            assert "lamb" in res.note.lower()

        @t.case("matches always rank ahead of fillers")
        def _():
            # beef has one other dish (beef_a); should lead, fillers follow.
            res = _swap.get_swap_candidates(0, [R("beef_x", proteins=["beef"])],
                                            rules, protein="beef", min_match=3)
            if any(c.protein_match for c in res.candidates):
                first_filler = next((i for i, c in enumerate(res.candidates)
                                     if not c.protein_match), len(res.candidates))
                last_match = max((i for i, c in enumerate(res.candidates)
                                  if c.protein_match), default=-1)
                assert last_match < first_filler
    finally:
        _libmod.filter, _libmod.get, _evt.feedback_signals = orig_filter, orig_get, orig_fb


# ---------------------------------------------------------------------------
# Weekly slow-cooker target (rules.equipment.include_one_of_per_week)
# ---------------------------------------------------------------------------

def equipment_target_tests(t: _T):
    from mealplan.rules import (
        evaluate_candidate, default_rules, validate_rules, with_equipment_target,
    )

    sc = R("sc1", cuisines=["thai"], proteins=["pork"], carbs=["rice"],
           equipment=["slow_cooker"])
    on = with_equipment_target(default_rules(), "slow_cooker", True)

    @t.case("slow-cooker is NOT forced by default rules (it's a per-plan option)")
    def _():
        ev = evaluate_candidate(sc, default_rules(), [], [], relaxation_level=0)
        assert not any("slow_cooker target" in r for r in ev.reasons), ev.reasons

    @t.case("with the option on, a slow-cooker recipe is boosted when none in lineup")
    def _():
        ev = evaluate_candidate(sc, on, [], [], relaxation_level=0)
        assert ev.eligible and any("slow_cooker target" in r for r in ev.reasons), ev.reasons

    @t.case("the boost stops once a slow-cooker meal is already in the lineup")
    def _():
        already = R("sc0", cuisines=["greek"], proteins=["beef"], carbs=["grain"],
                    equipment=["slow_cooker"])
        ev = evaluate_candidate(sc, on, [already], [], relaxation_level=0)
        assert not any("slow_cooker target" in r for r in ev.reasons), ev.reasons

    @t.case("the boost is relaxed away at level 3")
    def _():
        ev = evaluate_candidate(sc, on, [], [], relaxation_level=3)
        assert not any("slow_cooker target" in r for r in ev.reasons), ev.reasons

    @t.case("with the option on, a generated plan includes a slow-cooker meal")
    def _():
        lib = synthetic_library() + [
            R("sc_a", cuisines=["american"], proteins=["beef"], carbs=["potato"],
              equipment=["slow_cooker"]),
            R("sc_b", cuisines=["mexican"], proteins=["pork"], carbs=["rice"],
              equipment=["slow_cooker"]),
        ]
        res = generate_lineup(5, on, lib, history=[])
        n_sc = sum(1 for s in res.slots if "slow_cooker" in (s.recipe.get("equipment") or []))
        assert n_sc >= 1, n_sc

    @t.case("with_equipment_target toggles the target without mutating the original")
    def _():
        base = default_rules()
        added = with_equipment_target(base, "slow_cooker", True)
        assert "slow_cooker" in added["equipment"]["include_one_of_per_week"]
        assert "slow_cooker" not in base["equipment"]["include_one_of_per_week"]  # unmutated
        removed = with_equipment_target(added, "slow_cooker", False)
        assert "slow_cooker" not in removed["equipment"]["include_one_of_per_week"]

    @t.case("validate_rules accepts the equipment block, rejects a non-list")
    def _():
        assert validate_rules(default_rules()) == []
        bad = default_rules()
        bad["equipment"]["include_one_of_per_week"] = "slow_cooker"
        assert any("include_one_of_per_week" in e for e in validate_rules(bad))


def time_format_tests(t: "_T") -> None:
    """format_minutes — slow-cooker recipes carry real 400-500 minute totals,
    and "500 min" reads as broken to a cook."""
    from recipe_units import format_minutes

    @t.case("under an hour stays in minutes")
    def _():
        assert format_minutes(45) == "45 min"
        assert format_minutes(45, short=True) == "45m"

    @t.case("an exact hour drops the minutes")
    def _():
        assert format_minutes(60) == "1 hr"
        assert format_minutes(480, short=True) == "8h"

    @t.case("a slow-cooker total reads as hours + minutes, never '500 min'")
    def _():
        assert format_minutes(500) == "8 hr 20 min"
        assert format_minutes(500, short=True) == "8h 20m"
        assert format_minutes(75) == "1 hr 15 min"

    @t.case("missing / zero / junk times render as nothing, not '0 min'")
    def _():
        for bad in (0, None, "", "soon", -5):
            assert format_minutes(bad) == "", f"{bad!r} -> {format_minutes(bad)!r}"


def protein_target_tests(t: "_T") -> None:
    """"Use up this protein" — cut-level matching, the 🎯 planner slot, and
    cut-only swap paging (library only, never other proteins)."""
    from mealplan.protein_match import (
        amount_note, ingredient_lb, matching_ingredient, parse_request, recipe_matches,
    )
    from mealplan import swap as _swap
    from mealplan import library as _libmod
    from mealplan import event_log as _evt

    def ing(name, amount=1.0, unit="lb"):
        return {"name": name, "amount": amount, "unit": unit}

    def C(id, meat, proteins, cuisines=("american",), equipment=None, amount=2.0):
        r = R(id, cuisines=list(cuisines), proteins=list(proteins), carbs=["rice"],
              equipment=equipment)
        r["ingredients"] = [ing(meat, amount), ing("chicken broth", 2, "cup")]
        return r

    @t.case("parse_request reads amount + unit + cut")
    def _():
        assert parse_request("1.5 lbs pork shoulder") == \
            {"text": "1.5 lbs pork shoulder", "cut": "pork shoulder", "amount_lb": 1.5}
        assert parse_request("2lbs pork loin")["amount_lb"] == 2.0
        assert parse_request("1 1/2 lb pork butt")["amount_lb"] == 1.5
        assert parse_request("12 oz ground pork")["amount_lb"] == 0.75
        assert parse_request("pork shoulder")["amount_lb"] is None

    @t.case("a bare count is not a weight; blank input is no request")
    def _():
        r = parse_request("2 pork chops")
        assert r["cut"] == "pork chops" and r["amount_lb"] is None, r
        assert parse_request("") is None and parse_request("   ") is None

    @t.case("cuts match on whole words: pork loin is not pork tenderloin")
    def _():
        tl = C("tl", "pork tenderloin", ["pork"])
        loin = C("loin", "boneless pork loin roast", ["pork"])
        assert not recipe_matches(tl, "pork loin")
        assert recipe_matches(loin, "pork loin")

    @t.case("butt == shoulder; plurals and descriptors don't matter")
    def _():
        assert recipe_matches(C("a", "Boston pork butt", ["pork"]), "pork shoulder")
        assert recipe_matches(C("b", "boneless skinless chicken thighs", ["chicken"]),
                              "chicken thigh")

    @t.case("broth and sauces never count as the protein")
    def _():
        veg = R("v", proteins=["plant"])
        veg["ingredients"] = [ing("chicken broth", 4, "cup"), ing("fish sauce", 1, "tbsp")]
        assert matching_ingredient(veg, "chicken") is None
        assert matching_ingredient(veg, "fish") is None

    @t.case("a bare animal name falls back to the protein tag (fish -> salmon)")
    def _():
        salmon = C("s", "salmon fillets", ["fish"])
        assert recipe_matches(salmon, "fish")
        assert not recipe_matches(salmon, "pork")

    @t.case("amount note converts to lb and compares to what you have")
    def _():
        assert ingredient_lb(ing("x", 24, "oz")) == 1.5
        assert ingredient_lb(ing("x", 2, "")) is None
        assert amount_note(1.5, 3.0) == "uses 3 lb — you have 1.5 lb"
        assert amount_note(None, 2.5) == "uses 2.5 lb"
        assert amount_note(1.5, None) == ""

    lib = synthetic_library() + [
        C("pork_sh_a", "pork shoulder", ["pork"], cuisines=["mexican"], equipment=["slow_cooker"]),
        C("pork_sh_b", "pork shoulder", ["pork"], cuisines=["american"]),
        C("pork_chop", "pork chops", ["pork"]),
    ]
    rules = default_rules()

    @t.case("target cut fills slot 1 with a matching recipe, flagged protein_target")
    def _():
        res = generate_lineup(4, rules, lib, history=[], feedback={}, target_cut="pork shoulder")
        s0 = res.slots[0]
        assert s0.recipe["id"] in ("pork_sh_a", "pork_sh_b"), s0.recipe["id"]
        assert s0.added_via == "protein_target"
        assert res.target_note == ""
        assert all(s.added_via != "protein_target" for s in res.slots[1:])

    @t.case("target_library finds the cut even when the main pool dropped it")
    def _():
        no_sc = [r for r in lib if r["id"] != "pork_sh_a"
                 and r["id"] != "pork_sh_b"]  # e.g. slow-cooker option off
        res = generate_lineup(3, rules, no_sc, history=[], feedback={},
                              target_cut="pork shoulder", target_library=lib)
        assert res.slots[0].recipe["id"] in ("pork_sh_a", "pork_sh_b")

    @t.case("no match in the library -> normal plan plus a note, never a crash")
    def _():
        res = generate_lineup(3, rules, lib, history=[], feedback={}, target_cut="pork loin")
        assert len(res.slots) == 3
        assert "No pork loin recipes" in res.target_note, res.target_note
        assert all(s.added_via != "protein_target" for s in res.slots)

    @t.case("matches all excluded by rules -> note says so, plan still fills")
    def _():
        r2 = default_rules()
        r2["exclusions"] = ["pork_sh_a", "pork_sh_b"]
        res = generate_lineup(3, r2, lib, history=[], feedback={}, target_cut="pork shoulder")
        assert len(res.slots) == 3
        assert "exclude all of them" in res.target_note, res.target_note

    # --- swap: cut-only paging --------------------------------------------
    extra = [C(f"sh_{i}", "pork shoulder", ["pork"], cuisines=["mexican"]) for i in range(6)]
    swap_lib = lib + extra
    by_id = {r["id"]: r for r in swap_lib}

    def fake_filter(cuisine=None, protein=None, status=None, name_search=None):
        return [r for r in swap_lib
                if (not protein or protein in r.get("proteins", []))
                and (not cuisine or cuisine in r.get("cuisines", []))]

    orig = (_libmod.filter, _libmod.get, _evt.feedback_signals)
    _libmod.filter = fake_filter
    _libmod.get = lambda rid: by_id.get(rid)
    _evt.feedback_signals = lambda *a, **k: {}
    try:
        lineup = [by_id["pork_sh_a"], lib[0]]

        @t.case("cut-only swap shows 5 of that cut, never other proteins")
        def _():
            res = _swap.get_swap_candidates(0, lineup, rules, protein="chicken",
                                            cut="pork shoulder")
            ids = [c.recipe["id"] for c in res.candidates]
            assert len(ids) == 5, ids
            assert all(recipe_matches(by_id[i], "pork shoulder") for i in ids), ids
            assert "pork_sh_a" not in ids  # the slot's current pick
            assert not res.spoonacular_attempted

        @t.case("'5 more' pages through the rest, then comes back empty")
        def _():
            first = _swap.get_swap_candidates(0, lineup, rules, cut="pork shoulder")
            seen = {c.recipe["id"] for c in first.candidates}
            second = _swap.get_swap_candidates(0, lineup, rules, cut="pork shoulder",
                                               seen_ids=seen)
            ids2 = {c.recipe["id"] for c in second.candidates}
            assert ids2 and not (ids2 & seen), (seen, ids2)
            assert len(ids2) == 2, ids2  # 7 other shoulder recipes: 5 + 2
            assert "No more pork shoulder" in second.note, second.note
            third = _swap.get_swap_candidates(0, lineup, rules, cut="pork shoulder",
                                              seen_ids=seen | ids2)
            assert third.candidates == [], [c.recipe["id"] for c in third.candidates]

        @t.case("with a cuisine filter the note blames the filter, not the library")
        def _():
            res = _swap.get_swap_candidates(0, lineup, rules, cut="pork shoulder",
                                            cuisine="american")
            assert "match these filters" in res.note, res.note
    finally:
        _libmod.filter, _libmod.get, _evt.feedback_signals = orig


def _beef_broccoli() -> dict:
    """Trimmed copy of the library's gen_chinese_beef_broccoli — the recipe
    whose rice step lit up all three sauces ("saucepan")."""
    names = ["flank steak", "cornstarch", "soy sauce", "low-sodium soy sauce",
             "oyster sauce", "chicken broth", "brown sugar", "toasted sesame oil",
             "cornstarch", "broccoli crowns", "garlic", "fresh ginger",
             "vegetable oil", "jasmine rice"]
    steps = [
        "Start the rice first: rinse 1.5 cups jasmine rice, cook in a rice "
        "cooker or saucepan (1.5 cups rice : 2.25 cups water, simmer covered "
        "12 min, rest 10).",
        "Toss the sliced flank steak with 1 tbsp cornstarch and 1 tbsp soy sauce.",
        "Stir the sauce together: 3 tbsp low-sodium soy, 2 tbsp oyster sauce, "
        "3/4 cup chicken broth, 1 tbsp brown sugar, 1 tsp sesame oil.",
        "Microwave the broccoli florets with 2 tbsp water.",
        "Lower to medium-high, add remaining oil, then garlic and ginger.",
        "Pour in the sauce and simmer ~1 minute.",
    ]
    return {"id": "bb", "ingredients": [{"name": n} for n in names],
            "instructions": [{"step_number": i + 1, "text": t}
                             for i, t in enumerate(steps)]}


def step_tag_tests(t: "_T") -> None:
    """Step → ingredient highlighting (mealplan/step_tags). Network-free: the
    Claude path is exercised through parse_response / stored maps only."""
    from mealplan import step_tags as stg

    def names(recipe, mapping, step):
        return [recipe["ingredients"][i]["name"] for i in mapping.get(str(step), [])]

    @t.case("keyword fallback: 'saucepan' doesn't light any sauce")
    def _():
        r = _beef_broccoli()
        assert names(r, stg.keyword_map(r), 1) == ["jasmine rice"], names(r, stg.keyword_map(r), 1)

    @t.case("keyword fallback: matches whole words only ('foil' isn't oil)")
    def _():
        r = {"ingredients": [{"name": "oil"}, {"name": "bread"}],
             "instructions": [{"text": "Line a pan with foil and scatter breadcrumbs."}]}
        assert stg.keyword_map(r) == {}

    @t.case("keyword fallback: a distinctive word matches ('chicken' -> chicken breasts)")
    def _():
        r = {"ingredients": [{"name": "chicken breasts"}, {"name": "ground beef (85/15)"}],
             "instructions": [{"text": "Cut chicken into strips."},
                              {"text": "Brown the beef."}]}
        m = stg.keyword_map(r)
        assert m == {"1": [0], "2": [1]}, m

    @t.case("keyword fallback: the longer phrase wins ('garlic powder' isn't garlic)")
    def _():
        r = {"ingredients": [{"name": "garlic"}, {"name": "garlic powder"}],
             "instructions": [{"text": "Season with garlic powder."}]}
        assert stg.keyword_map(r) == {"1": [1]}

    @t.case("keyword fallback: a generic word alone never matches ('the sauce')")
    def _():
        r = _beef_broccoli()
        assert names(r, stg.keyword_map(r), 6) == []

    @t.case("parse_response keeps only real steps and real ingredient rows")
    def _():
        text = ('Here you go:\n```json\n{"steps": {"1": [13, 13, 99, -1, true], '
                '"2": [0, 1, 2], "7": [3], "x": [1], "3": []}}\n```')
        assert stg.parse_response(text, n_steps=6, n_ings=14) == {"1": [13], "2": [0, 1, 2]}

    @t.case("parse_response rejects a reply with no steps object")
    def _():
        try:
            stg.parse_response("sorry, I can't", n_steps=3, n_ings=3)
        except stg.StepTagError:
            return
        raise AssertionError("expected StepTagError")

    @t.case("a stored map is used until the recipe text changes")
    def _():
        r = _beef_broccoli()
        r[stg.FIELD] = {"fp": stg.fingerprint(r), "map": {"1": [13]}}
        assert stg.ensure(r, allow_llm=False) == {"1": [13]}
        r["instructions"][0]["text"] += " Fluff with a fork."
        assert stg.stored_map(r) is None, "edited recipe must invalidate its tags"

    @t.case("the prompt numbers ingredients by index and includes groups")
    def _():
        r = _beef_broccoli()
        r["ingredients"][1]["group"] = "Beef"
        p = stg.build_prompt(r)
        assert "1: cornstarch | group: Beef" in p and "13: jasmine rice" in p
        assert "1. Start the rice first" in p

    @t.case("cook pane renders the supplied step map")
    def _():
        from screens._cook_pane import build_cook_pane
        html_doc = build_cook_pane(_beef_broccoli(), 1.0, step_map={"1": [13]})
        assert 'var HL = {"1": [13]};' in html_doc


# ---------------------------------------------------------------------------
# Slow-cooker swaps + whole-library search (mealplan/swap.py)
# ---------------------------------------------------------------------------

def swap_equipment_search_tests(t: "_T") -> None:
    from mealplan import swap as _swap
    from mealplan import library as _libmod
    from mealplan import event_log as _evt

    recipes = [
        R("sc_chili", cuisines=["american"], proteins=["turkey"], equipment=["slow_cooker"]),
        R("sc_carnitas", cuisines=["mexican"], proteins=["pork"], equipment=["slow_cooker"]),
        R("sc_butter_chk", cuisines=["indian"], proteins=["chicken"], equipment=["slow_cooker"]),
        R("sc_old", cuisines=["american"], proteins=["beef"], equipment=["slow_cooker"],
          status="retired"),
        R("chk_katsu", title="Chicken Katsu", cuisines=["japanese"], proteins=["chicken"]),
        R("chk_tacos", cuisines=["mexican"], proteins=["chicken"]),
        R("shrimp_scampi", title="Shrimp Scampi", cuisines=["italian"], proteins=["shrimp"]),
        R("bad_katsu", title="Pork Katsu", cuisines=["japanese"], proteins=["pork"],
          status="never_again"),
    ]
    recipes[4]["ingredients"] = [{"name": "panko breadcrumbs"}]
    by_id = {r["id"]: r for r in recipes}

    def fake_filter(cuisine=None, protein=None, status=None, name_search=None):
        return [r for r in recipes
                if (not cuisine or cuisine in r["cuisines"])
                and (not protein or protein in r["proteins"])]

    orig = (_libmod.filter, _libmod.get, _libmod.get_all, _evt.feedback_signals)
    _libmod.filter = fake_filter
    _libmod.get = lambda rid: by_id.get(rid)
    _libmod.get_all = lambda: dict(by_id)
    _evt.feedback_signals = lambda *a, **k: {}
    try:
        rules = default_rules()

        @t.case("slow-cooker swap lists only other slow-cooker recipes, any protein")
        def _():
            res = _swap.get_swap_candidates(0, [by_id["sc_chili"]], rules,
                                            protein="turkey", equipment="slow_cooker")
            ids = {c.recipe["id"] for c in res.candidates}
            assert ids == {"sc_carnitas", "sc_butter_chk"}, ids

        @t.case("without the slow-cooker filter the protein filter applies again")
        def _():
            res = _swap.get_swap_candidates(0, [by_id["sc_butter_chk"]], rules,
                                            protein="chicken", min_match=1)
            assert all("chicken" in c.recipe["proteins"] for c in res.candidates)

        @t.case("search matches title words, ignores protein, hides never-again")
        def _():
            res = _swap.search_recipes("katsu", 0, [by_id["sc_chili"]], rules)
            ids = [c.recipe["id"] for c in res.candidates]
            assert ids == ["chk_katsu"], ids

        @t.case("search matches ingredient names, title hits rank first")
        def _():
            by_id["chk_tacos"]["ingredients"] = [{"name": "panko"}]
            try:
                res = _swap.search_recipes("chicken", 0, [by_id["sc_chili"]], rules)
                ids = [c.recipe["id"] for c in res.candidates]
                assert set(ids) >= {"chk_katsu", "chk_tacos"}
                res = _swap.search_recipes("panko", 0, [by_id["sc_chili"]], rules)
                assert {c.recipe["id"] for c in res.candidates} == {"chk_katsu", "chk_tacos"}
            finally:
                by_id["chk_tacos"].pop("ingredients", None)

        @t.case("search leaves out meals already in the lineup")
        def _():
            res = _swap.search_recipes("katsu", 1, [by_id["chk_katsu"], by_id["sc_chili"]], rules)
            assert not res.candidates

        @t.case("search still shows a rule-breaker, with a warning")
        def _():
            r2 = default_rules()
            r2["state"] = {**(r2.get("state") or {}), "current_week": 10}
            for e in r2.get("protein_cadences") or []:
                if e.get("protein") == "shrimp":
                    e["last_used_week"] = 10
            res = _swap.search_recipes("scampi", 0, [by_id["sc_chili"]], r2)
            assert [c.recipe["id"] for c in res.candidates] == ["shrimp_scampi"]
            assert res.candidates[0].warning, "cadence-blocked pick should carry a warning"
    finally:
        _libmod.filter, _libmod.get, _libmod.get_all, _evt.feedback_signals = orig


# ---------------------------------------------------------------------------
# This week / next week (mealplan/weeks.py)
# ---------------------------------------------------------------------------

def weeks_tests(t: "_T") -> None:
    from mealplan import weeks as wk

    store: dict = {}
    orig = (wk.kv_get, wk.kv_put, wk.kv_delete)
    wk.kv_get = lambda k, d=None: store.get(k, d)
    wk.kv_put = lambda k, v: store.__setitem__(k, v)
    wk.kv_delete = lambda k: store.pop(k, None)

    def plan(ids, stamp):
        return {"week_number": 1, "confirmed_at": stamp,
                "meals": [{"recipe_id": i, "added_via": "proposal"} for i in ids],
                "grocery_list_generated_at": "x"}

    try:
        @t.case("Made it stamps this week's slot, then next week's")
        def _():
            store.clear()
            store["current_plan"] = plan(["a", "b"], "t1")
            store["next_plan"] = plan(["c"], "t2")
            assert wk.mark_cooked("a") == wk.CURRENT
            assert wk.progress(wk.load(wk.CURRENT)) == (1, 2)
            assert wk.mark_cooked("c") == wk.NEXT, "cooking next week's meal early counts"
            assert wk.mark_cooked("zzz") is None

        @t.case("re-logging a meal cooked this week leaves next week's copy alone")
        def _():
            store.clear()
            store["current_plan"] = plan(["a"], "t1")
            store["next_plan"] = plan(["a"], "t2")
            wk.mark_cooked("a")
            assert wk.mark_cooked("a") == wk.CURRENT
            assert wk.progress(wk.load(wk.NEXT)) == (0, 1)

        @t.case("a recipe twice in a week ticks one slot per Made it")
        def _():
            store.clear()
            store["current_plan"] = plan(["a", "a"], "t1")
            wk.mark_cooked("a")
            assert wk.progress(wk.load(wk.CURRENT)) == (1, 2)
            wk.mark_cooked("a")
            assert wk.is_complete(wk.load(wk.CURRENT))

        @t.case("advance promotes next week and clears next_plan")
        def _():
            store.clear()
            store["current_plan"] = plan(["a"], "t1")
            store["next_plan"] = plan(["c"], "t2")
            new = wk.advance()
            assert new["meals"][0]["recipe_id"] == "c"
            assert store["current_plan"]["meals"][0]["recipe_id"] == "c"
            assert "next_plan" not in store
            assert wk.advance() is None, "no next plan → nothing moves"
            assert store["current_plan"]["meals"][0]["recipe_id"] == "c"

        @t.case("plan-next confirm queues behind a live week, else replaces it")
        def _():
            assert wk.confirm_target(plan(["a"], "t1")) == wk.NEXT
            assert wk.confirm_target(None) == wk.CURRENT

        @t.case("a meal edit marks groceries stale and rewrites its history entry")
        def _():
            store.clear()
            p = plan(["a", "b"], "t9")
            store["meal_plan_history"] = [plan(["x"], "t0"), plan(["a", "b"], "t9")]
            p["meals"][1] = {"recipe_id": "z", "added_via": "search"}
            wk.save(wk.CURRENT, p, meals_changed=True)
            assert store["current_plan"]["grocery_list_generated_at"] is None
            hist = store["meal_plan_history"]
            assert [m["recipe_id"] for m in hist[1]["meals"]] == ["a", "z"]
            assert [m["recipe_id"] for m in hist[0]["meals"]] == ["x"]

        @t.case("✓ toggle sets and clears cooked")
        def _():
            store.clear()
            store["current_plan"] = plan(["a"], "t1")
            assert wk.set_cooked(wk.CURRENT, 0, True)
            assert wk.is_complete(wk.load(wk.CURRENT))
            wk.set_cooked(wk.CURRENT, 0, False)
            assert not wk.is_complete(wk.load(wk.CURRENT))
            assert not wk.set_cooked(wk.CURRENT, 5, True)
    finally:
        wk.kv_get, wk.kv_put, wk.kv_delete = orig


def main() -> int:
    t = _T()
    rules_tests(t)
    planner_tests(t)
    recipe_view_tests(t)
    grocery_addon_tests(t)
    recipe_context_tests(t)
    swap_tests(t)
    equipment_target_tests(t)
    time_format_tests(t)
    protein_target_tests(t)
    step_tag_tests(t)
    swap_equipment_search_tests(t)
    weeks_tests(t)
    return t.summary()


if __name__ == "__main__":
    sys.exit(main())
