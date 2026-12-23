"""
mcp_server/_tests.py
--------------------
Network-free tests for the chat connector: every tool against an in-memory
copy of the kv table, then one end-to-end pass through the real web app with
the official MCP client (the same protocol Claude and ChatGPT speak).

Run with:  python3 -m mcp_server._tests
Needs:     pip install "mcp>=1.20,<2" uvicorn
"""

import asyncio
import copy
import sys
import threading
import time
import traceback

# --- In-memory kv, installed before any app module imports supabase_kv ------
import supabase_kv

_KV: dict = {}


def _get(key, default=None):
    return copy.deepcopy(_KV.get(key, default))


def _put(key, value):
    _KV[key] = copy.deepcopy(value)


def _delete(key):
    return _KV.pop(key, None) is not None


supabase_kv.kv_get, supabase_kv.kv_put, supabase_kv.kv_delete = _get, _put, _delete

from mealplan.rules import default_rules  # noqa: E402
from mcp_server import auth, tools  # noqa: E402
from mcp_server.tools import ToolError  # noqa: E402


def _recipe(rid, title, cuisines, proteins, carbs, ings, servings=4, minutes=30, equipment=None):
    return {
        "id": rid, "title": title, "cuisines": cuisines, "proteins": proteins, "carbs": carbs,
        "servings_original": servings, "ready_in_minutes": minutes, "equipment": equipment or [],
        "status": "active", "source": "user_manual", "times_cooked": 0,
        "ingredients": [{"name": n, "amount": a, "unit": u, "aisle": ai, "original_text": f"{a} {u} {n}"}
                        for n, a, u, ai in ings],
        "instructions": [{"step_number": 1, "text": f"Cook the {title.lower()}."}],
    }


def seed():
    _KV.clear()
    onion = ("yellow onion", 1, "count", "Produce")
    lib = [
        _recipe("burgers", "Smash Burgers", ["american"], ["beef"], ["bread"],
                [("ground beef", 1.5, "lb", "Meat"), onion, ("burger buns", 1, "package", "Bakery/Bread")]),
        _recipe("katsu", "Chicken Katsu", ["japanese"], ["chicken"], ["rice"],
                [("chicken breast", 1.5, "lb", "Meat"), ("panko", 1, "cup", "Baking"), ("green onions", 1, "bunch", "Produce")]),
        _recipe("tacos", "Chicken Tacos", ["mexican"], ["chicken"], ["tortilla"],
                [("chicken thighs", 1.5, "lb", "Meat"), onion, ("corn tortillas", 1, "package", "Bakery/Bread")]),
        _recipe("pasta", "Turkey Bolognese", ["italian"], ["turkey"], ["pasta"],
                [("ground turkey", 1, "lb", "Meat"), onion, ("crushed tomatoes", 1, "can", "Canned and Jarred")]),
        _recipe("salmon", "Miso Salmon", ["japanese"], ["fish"], ["rice"],
                [("salmon fillets", 1.5, "lb", "Seafood"), ("white miso", 2, "tbsp", "Ethnic Foods")]),
        _recipe("dal", "Red Lentil Dal", ["indian"], ["plant"], ["rice"],
                [("red lentils", 1.5, "cup", "Pasta and Rice"), onion], servings=2),
        _recipe("shrimp", "Shrimp Stir-Fry", ["chinese"], ["shrimp"], ["rice"],
                [("shrimp", 1, "lb", "Seafood")]),
        _recipe("pork", "Pork Shoulder Carnitas", ["mexican"], ["pork"], ["tortilla"],
                [("pork shoulder", 3, "lb", "Meat"), onion], minutes=480, equipment=["slow_cooker"]),
        _recipe("greek", "Greek Chicken Bowls", ["greek"], ["chicken"], ["grain"],
                [("chicken breast", 1.5, "lb", "Meat"), ("cucumber", 1, "count", "Produce")]),
        _recipe("pho", "Beef Pho", ["vietnamese"], ["beef"], ["rice"],
                [("flank steak", 1, "lb", "Meat"), ("rice noodles", 1, "package", "Pasta and Rice")]),
    ]
    _KV["recipe_library"] = {r["id"]: r for r in lib}
    _KV["meal_plan_rules"] = default_rules()
    _KV["preferences"] = {"ground_beef": {"product_name": "Simple Truth 85/15 Ground Beef"}}


NEW_RECIPE = {
    "title": "Sheet Pan Chicken Fajitas",
    "servings_original": 4, "ready_in_minutes": 35,
    "cuisines": ["mexican"], "proteins": ["chicken"], "carbs": ["tortilla"],
    "equipment": ["sheet_pan", "oven"],
    "ingredients": [
        {"name": "Chicken Thighs", "amount": 1.5, "unit": "lbs", "aisle": "meat"},
        {"name": "yellow onion", "amount": 1, "unit": "", "aisle": "Produce"},
        {"name": "flour tortillas", "amount": 1, "unit": "package", "aisle": "Bakery/Bread"},
        {"name": "lime", "amount": 2, "unit": "count", "aisle": "Produce"},
        {"name": "chili powder", "amount": 2, "unit": "tsps", "aisle": "Spices and Seasonings"},
        {"name": "salt", "amount": 0, "unit": "to taste", "aisle": "Spices and Seasonings"},
    ],
    "instructions": [{"step_number": 1, "text": "Heat the oven to 425°F."},
                     {"step_number": 2, "text": "Roast 20 minutes until the chicken reaches 165°F."}],
}


class _T:
    def __init__(self):
        self.passed = self.failed = 0

    def check(self, cond, label):
        if cond:
            self.passed += 1
        else:
            self.failed += 1
            print(f"  FAIL: {label}")

    def raises(self, fn, needle, label):
        try:
            fn()
        except ToolError as e:
            self.check(needle.lower() in str(e).lower(), f"{label} (message: {e})")
            return str(e)
        self.check(False, f"{label} (no error raised)")
        return ""


def auth_tests(t):
    tok_a, tok_b = "a" * 40, "b" * 40
    users = auth.parse_users(f"scott:{tok_a}, lauren:{tok_b}, short:abc, broken")
    t.check(users == {tok_a: "scott", tok_b: "lauren"}, "parse_users keeps only long tokens")
    t.check(auth.resolve_user(tok_b, users) == "lauren", "resolve_user finds the right person")
    t.check(auth.resolve_user("c" * 40, users) is None, "unknown token refused")
    t.check(auth.resolve_user(tok_a, {}) is None, "nobody configured = nobody gets in")


def flow_tests(t):
    seed()
    txt = tools.start_meal_planning("scott")
    t.check("signed in as scott" in txt and "How this chat works" in txt, "start shows who and how")
    t.check("Every week includes one of: american, italian, mexican" in txt, "start lists must-include rule")
    t.check("No bean sprouts" in txt, "start carries the household cooking notes")

    out = tools.plan_week("lauren", "this", meals=4, must_include=["katsu"], slow_cooker=False)
    pending = _KV["pending_lineup"]
    ids = [m["recipe_id"] for m in pending["meals"]]
    t.check(len(ids) == 4 and ids[0] == "katsu", f"draft has 4 meals, katsu first: {ids}")
    t.check("pork" not in ids, "slow_cooker false keeps slow-cooker meals out")
    t.check(pending["target"] == "current" and pending["created_by"] == "lauren", "draft records target + who")
    t.check("Nothing is confirmed yet" in out, "plan_week says it's a draft")
    t.raises(lambda: tools.plan_week("scott", "this", must_include=["nope"]), "No recipe", "unknown pin refused")

    sw = tools.suggest_swaps("draft", 2)
    t.check("Options to replace" in sw, "suggest_swaps lists options")
    free = [rid for rid in _KV["recipe_library"] if rid not in ids and rid != "pork"]
    out = tools.change_plan("scott", "draft", "replace", 2, free[0])
    t.check(_KV["pending_lineup"]["meals"][1]["recipe_id"] == free[0], "replace on draft")
    t.check(_KV["pending_lineup"]["last_edited_by"] == "scott", "draft records last editor")
    t.raises(lambda: tools.change_plan("scott", "draft", "add", None, "katsu"), "already in", "no duplicate meals")
    tools.change_plan("scott", "draft", "add", None, free[1])
    t.check(len(_KV["pending_lineup"]["meals"]) == 5, "add on draft")
    tools.change_plan("scott", "draft", "remove", 5)
    t.check(len(_KV["pending_lineup"]["meals"]) == 4, "remove on draft")

    week_before = _KV["meal_plan_rules"]["state"]["current_week"]
    out = tools.confirm_plan("lauren")
    t.check("pending_lineup" not in _KV, "confirm clears the draft")
    t.check(_KV["current_plan"]["confirmed_by"] == "lauren", "confirm records who")
    t.check(len(_KV["meal_plan_history"]) == 1, "confirm appends history")
    t.check(_KV["meal_plan_rules"]["state"]["current_week"] == week_before + 1, "confirm bumps the week")
    t.check(any(e["type"] == "plan_confirmed" and e["data"].get("by") == "lauren"
                for e in _KV["meal_plan_events"]), "confirm logs who")
    t.raises(lambda: tools.confirm_plan("lauren"), "no draft", "confirm with no draft")

    _KV["current_plan"]["meals"][0]["cooked_at"] = "2026-12-20T00:00:00Z"
    _KV["current_plan"]["grocery_list_generated_at"] = "2026-12-20T00:00:00Z"
    cur_ids = [m["recipe_id"] for m in _KV["current_plan"]["meals"]]
    swap_in = next(r for r in ("salmon", "dal", "greek", "pho", "tacos", "burgers") if r not in cur_ids)
    t.raises(lambda: tools.change_plan("scott", "this", "replace", 1, swap_in), "cooked", "cooked meals stay")
    tools.change_plan("scott", "this", "replace", 2, swap_in)
    t.check(_KV["current_plan"]["meals"][1]["recipe_id"] == swap_in, "replace on this week")
    t.check(_KV["current_plan"]["grocery_list_generated_at"] is None, "edit marks grocery list stale")
    t.check(_KV["meal_plan_history"][-1]["meals"][1]["recipe_id"] == swap_in, "edit rewrites history entry")

    g = tools.grocery_list("this")
    t.check("Shopping list for" in g and "Chicken Katsu" not in g.split("\n")[0],
            "grocery list leaves the cooked meal off")


def recipe_tests(t):
    seed()
    r = dict(NEW_RECIPE, ingredients=[dict(i) for i in NEW_RECIPE["ingredients"]])
    r["ingredients"][3] = {"name": "limes", "amount": 2, "unit": "count", "aisle": "Produce"}
    _KV["recipe_library"]["burgers"]["ingredients"].append(
        {"name": "lime", "amount": 1, "unit": "count", "aisle": "Produce"})
    msg = t.raises(lambda: tools.add_recipe("lauren", r), "close to ones the library", "near-miss name stops the save")
    t.check('"limes"' in msg and '"lime"' in msg, "near-miss names the library's spelling")
    t.check(len(_KV["recipe_library"]) == 10, "nothing saved on a near miss")

    bad = dict(NEW_RECIPE, ingredients=[dict(NEW_RECIPE["ingredients"][0], unit="smidge")])
    t.raises(lambda: tools.add_recipe("lauren", bad), "isn't one the grocery list", "unknown unit refused")
    bad2 = dict(NEW_RECIPE, ingredients=[dict(NEW_RECIPE["ingredients"][0], aisle="Aisle 9")])
    t.raises(lambda: tools.add_recipe("lauren", bad2), "standard aisle", "unknown aisle refused")
    bad3 = dict(NEW_RECIPE, proteins=["tofu"])
    t.raises(lambda: tools.add_recipe("lauren", bad3), "unknown value", "shared validator still runs")

    out = tools.add_recipe("lauren", NEW_RECIPE)
    new = next(v for v in _KV["recipe_library"].values() if v["title"] == "Sheet Pan Chicken Fajitas")
    units = {i["name"]: i["unit"] for i in new["ingredients"]}
    t.check(units == {"chicken thighs": "lb", "yellow onion": "count", "flour tortillas": "package",
                      "lime": "count", "chili powder": "tsp", "salt": "servings"},
            f"units standardized: {units}")
    t.check(new["ingredients"][0]["aisle"] == "Meat", "aisle standardized")
    t.check(new["ingredients"][0]["original_text"] == "1.5 lb chicken thighs", "original_text filled in")
    t.check(new["id"].startswith("cc_") and new["added_by"] == "lauren" and new["status"] == "active",
            "saved like a pasted chat recipe, with who added it")
    t.check("flour tortillas" in out and "New to your shopping list" in out, "reports items new to the store")
    t.raises(lambda: tools.add_recipe("lauren", NEW_RECIPE), "already has", "duplicate title refused")

    # It shops like any other recipe: the onion merges with the bolognese's.
    tools.plan_week("scott", "this", meals=2, must_include=[new["id"], "pasta"])
    tools.confirm_plan("scott")
    g = tools.grocery_list("this")
    t.check("- 2 yellow onion" in g, f"new recipe's onion merges with the existing one:\n{g}")
    t.check("chili powder" in g and "- salt" not in g, f"to-taste salt stays off the list:\n{g}")

    # Straight into a week.
    r2 = dict(NEW_RECIPE, title="Beef Bulgogi Bowls", cuisines=["korean"], proteins=["beef"], carbs=["rice"],
              ingredients=[{"name": "ground beef", "amount": 1, "unit": "lb", "aisle": "Meat"}])
    out = tools.add_recipe("scott", r2, add_to_week="this", replace_slot=2)
    t.check("Swapped" in out and "Simple Truth" in out, "add_to_week swaps it in; store match reported")

    rec = tools.get_recipe("dal")
    t.check("×2" in rec and "- 3 cup red lentils" in rec, f"get_recipe doubles a serves-2 recipe:\n{rec}")
    rec = tools.get_recipe(new["id"])
    t.check("## Ingredients" in rec and "1. Heat the oven" in rec, "get_recipe shows ingredients and steps")
    t.raises(lambda: tools.get_recipe("nope"), "No recipe", "unknown recipe id")
    s = tools.search_recipes("fajitas")
    t.check("Sheet Pan Chicken Fajitas" in s, "search finds the new recipe")
    t.check("Shrimp" in tools.search_recipes(protein="shrimp"), "search by protein")


def e2e_tests(t):
    """Real web app + official MCP client over HTTP, like Claude or ChatGPT."""
    import os

    import uvicorn
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    seed()
    token = "t" * 40
    os.environ["SMARTCART_MCP_USERS"] = f"scott:{token}"
    from mcp_server.app import app

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8765, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    while not server.started:
        time.sleep(0.05)

    async def run():
        import httpx
        async with httpx.AsyncClient() as h:
            t.check((await h.post("http://127.0.0.1:8765/mcp/" + "x" * 40)).status_code == 404, "wrong link = 404")
            t.check((await h.get(f"http://127.0.0.1:8765/mcp/{token}")).status_code == 405, "GET = 405")
        async with streamablehttp_client(f"http://127.0.0.1:8765/mcp/{token}") as (r, w, _):
            async with ClientSession(r, w) as s:
                init = await s.initialize()
                t.check(init.serverInfo.name == "Smart Cart", "initialize works")
                listed = (await s.list_tools()).tools
                names = {x.name for x in listed}
                t.check(len(names) == 9, f"9 tools: {sorted(names)}")
                ro = {x.name for x in listed if x.annotations and x.annotations.readOnlyHint}
                t.check(ro == {"start_meal_planning", "search_recipes", "get_recipe",
                               "suggest_swaps", "grocery_list"}, f"read-only tools marked: {ro}")
                add = next(x for x in listed if x.name == "add_recipe")
                t.check("ingredients" in str(add.inputSchema), "add_recipe publishes the recipe schema")
                res = await s.call_tool("plan_week", {"week": "next", "meals": 3})
                t.check(not res.isError and "Draft for next week" in res.content[0].text, "plan_week over HTTP")
                t.check(_KV["pending_lineup"]["created_by"] == "scott", "the link's name reaches the tool")
                res = await s.call_tool("get_recipe", {"recipe_id": "nope"})
                t.check(res.isError and "No recipe" in res.content[0].text, "errors come back readable")
                res = await s.call_tool("add_recipe", {"recipe": NEW_RECIPE, "add_to_week": "draft"})
                t.check(not res.isError and "Added Sheet Pan" in res.content[0].text, "add_recipe over HTTP")

    try:
        asyncio.run(run())
    finally:
        server.should_exit = True
        th.join(timeout=5)


def main() -> int:
    t = _T()
    for fn in (auth_tests, flow_tests, recipe_tests, e2e_tests):
        print(f"== {fn.__name__}")
        try:
            fn(t)
        except Exception:
            t.failed += 1
            traceback.print_exc()
    print(f"\n{t.passed} passed, {t.failed} failed")
    return 1 if t.failed else 0


if __name__ == "__main__":
    sys.exit(main())
