"""
mcp_server/server.py
--------------------
The MCP tool list both Claude and ChatGPT see. Each tool here is a few lines:
read who is calling, then hand off to ``tools.py``.

Annotations matter in ChatGPT: a tool without ``readOnlyHint`` is treated as a
write and needs the person's OK before it runs, so every tool that only reads
says so.
"""

from typing import Literal

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from mcp_server import tools

INSTRUCTIONS = (
    "Smart Cart: the household's shared dinner plan, recipe library and grocery list. "
    "Call start_meal_planning first in any chat about meals, then follow the "
    "'How this chat works' section it returns."
)

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
DRAFT_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
EDIT = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)

Week = Literal["draft", "this", "next"]
PlanWeek = Literal["this", "next"]
Protein = Literal["beef", "pork", "chicken", "turkey", "fish", "lamb", "shrimp", "plant"]
Carb = Literal["rice", "pasta", "bread", "tortilla", "grain", "potato", "salad"]


class Ingredient(BaseModel):
    name: str = Field(description="Ingredient only, lower case, no amount: 'ground beef (80/20)', "
                                  "'yellow onion'. Reuse the library's usual names so grocery lines combine.")
    amount: float = Field(description="Number for the recipe's own yield (servings_original). Decimals OK.")
    unit: str = Field(description="One of: lb, oz, fl oz, g, kg, ml, l, cup, tbsp, tsp, count, clove, can, "
                                  "jar, bottle, bag, box, package, bunch, head, slice, stalk, sprig, pinch, "
                                  "tub, container, loaf, ear. Use count for whole items ('2 count lime'). "
                                  "Use servings for to-taste or optional items (left off the grocery list).")
    aisle: str = Field(description="Store aisle: Produce, Meat, Seafood, Dairy, Cheese, Milk, Eggs, Other Dairy, "
                                   "Eggs, Refrigerated, Frozen, Bakery/Bread, Pasta and Rice, Canned and Jarred, "
                                   "Spices and Seasonings, Oil, Vinegar, Salad Dressing, Condiments, Baking, "
                                   "Ethnic Foods, Nuts, Nut butters, Jams, and Honey, Beverages, Pantry.")
    group: str = Field("", description="Component label when the recipe has 2+ parts: 'Sauce', 'Marinade', "
                                       "'For serving'. Empty for one-part recipes.")
    original_text: str = Field("", description="How a cookbook would write the line: '1.5 lbs 80/20 ground beef'.")


class Step(BaseModel):
    step_number: int = Field(description="1, 2, 3 … in order.")
    text: str = Field(description="A full step with quantities, temperatures, times and doneness cues.")


class Recipe(BaseModel):
    title: str = Field(description="Short dish name, no brand names.")
    servings_original: int = Field(description="How many people the amounts below feed.")
    ready_in_minutes: int = Field(description="Total time, prep + cook.")
    prep_minutes: int | None = None
    cook_minutes: int | None = None
    cuisines: list[str] = Field(description="Lower case: american, italian, mexican, japanese, korean, vietnamese, "
                                            "thai, chinese, mediterranean, greek, middle_eastern, moroccan, indian.")
    proteins: list[Protein] = Field(description="Main protein(s). 'plant' = tofu, beans, lentils (vegetarian).")
    carbs: list[Carb] = Field(default_factory=list, description="Tacos/burritos/enchiladas are 'tortilla', not 'bread'.")
    equipment: list[str] = Field(default_factory=list, description="lower_snake_case: air_fryer, sheet_pan, skillet, "
                                                                   "dutch_oven, instant_pot, slow_cooker, grill, oven, stovetop.")
    dish_types: list[str] = Field(default_factory=lambda: ["main course"])
    diet_tags: list[str] = Field(default_factory=list)
    ingredients: list[Ingredient]
    instructions: list[Step]
    source_url: str = Field("", description="Where the recipe came from, if anywhere.")


def _who(ctx: Context) -> str:
    """The name on the connector link that made this call (set by app.py)."""
    try:
        req = ctx.request_context.request
        return (req.scope.get("smartcart_user") if req is not None else None) or "someone"
    except Exception:
        return "someone"


def build_server() -> FastMCP:
    mcp = FastMCP(
        name="Smart Cart",
        instructions=INSTRUCTIONS,
        stateless_http=True,
        json_response=True,
        # app.py checks the secret path itself; DNS-rebinding protection is for
        # servers on a laptop and would reject the public host name.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    @mcp.tool(annotations=READ, structured_output=False)
    def start_meal_planning(ctx: Context) -> str:
        """Loads the household's meal-planning picture: the house rules (protein and carb limits,
        cuisines, favorites, spice), cooking notes for writing recipes, this week's and next week's
        plans, any draft, and recent meals. Call this FIRST in any chat about meals or recipes."""
        return tools.start_meal_planning(_who(ctx))

    @mcp.tool(annotations=READ, structured_output=False)
    def search_recipes(query: str = "", protein: str = "", cuisine: str = "", carb: str = "",
                       max_minutes: int | None = None, slow_cooker: bool | None = None,
                       include_retired: bool = False, limit: int = 15) -> str:
        """Searches the household's recipe library. query matches words in the title, cuisine,
        protein or ingredients ('katsu', 'salmon rice'); the other fields narrow it. Leave query
        empty to browse, best-rated first. Returns names, tags and ids."""
        return tools.search_recipes(query, protein, cuisine, carb, max_minutes, slow_cooker,
                                    include_retired, limit)

    @mcp.tool(annotations=READ, structured_output=False)
    def get_recipe(recipe_id: str) -> str:
        """Returns one recipe in full, ready to show in the chat: ingredients (already multiplied for
        the household, in whole batches), numbered steps and the family's notes from cooking it."""
        return tools.get_recipe(recipe_id)

    @mcp.tool(annotations=DRAFT_WRITE, structured_output=False)
    def plan_week(ctx: Context, week: PlanWeek = "this", meals: int | None = None,
                  must_include: list[str] | None = None, use_up: str = "",
                  avoid: list[str] | None = None, slow_cooker: bool | None = None) -> str:
        """Builds a DRAFT dinner plan for this week or next with the app's own planner, which follows
        the household rules. must_include: recipe ids the person asked for (the planner fills the
        rest). use_up: a protein to build a meal around, e.g. '1.5 lb pork shoulder'. avoid: recipe
        ids to leave out (pass the current draft's ids for 'give me different options'). slow_cooker:
        include a slow-cooker meal (default: the household setting). meals: how many dinners (default
        the household's usual). Replaces any earlier draft; nothing is confirmed until confirm_plan."""
        return tools.plan_week(_who(ctx), week, meals, must_include, use_up, avoid, slow_cooker)

    @mcp.tool(annotations=READ, structured_output=False)
    def suggest_swaps(week: Week, slot: int, protein: str = "", cuisine: str = "", query: str = "",
                      slow_cooker_only: bool = False, count: int = 5) -> str:
        """Ranked replacement options for one meal (slot 1 = first meal) in the draft, this week or
        next week, scored by the household rules and what the family liked. Filter by protein or
        cuisine, or search by name with query (search shows rule-breakers with a warning)."""
        return tools.suggest_swaps(week, slot, protein, cuisine, query, slow_cooker_only, count)

    @mcp.tool(annotations=EDIT, structured_output=False)
    def change_plan(ctx: Context, week: Week, action: Literal["replace", "add", "remove"],
                    slot: int | None = None, recipe_id: str = "") -> str:
        """Changes one meal in the draft, this week or next week. replace: put recipe_id in slot.
        add: add recipe_id as another dinner. remove: drop slot. Meals already marked cooked stay.
        Changing a confirmed week also refreshes its grocery list."""
        return tools.change_plan(_who(ctx), week, action, slot, recipe_id)

    @mcp.tool(annotations=DRAFT_WRITE, structured_output=False)
    def confirm_plan(ctx: Context, week: PlanWeek | None = None) -> str:
        """Confirms the draft as the week's plan, exactly like the app's Confirm button (it updates the
        week counter, favorites and shrimp timing). Only call this when the person says to lock it in.
        week defaults to the week the draft was made for."""
        return tools.confirm_plan(_who(ctx), week or "")

    @mcp.tool(annotations=DRAFT_WRITE, structured_output=False)
    def add_recipe(ctx: Context, recipe: Recipe, add_to_week: Week | None = None,
                   replace_slot: int | None = None, allow_duplicate: bool = False,
                   keep_new_names: bool = False) -> str:
        """Saves a NEW recipe you wrote (a meal that isn't in the library) in the library's standard
        form, so it plans, cooks and shops like every other recipe. Follow the household cooking notes
        from start_meal_planning. The server checks units, aisles and ingredient names; if it says
        'Not saved', fix what it lists and call again. add_to_week puts it straight into that week
        (replace_slot to swap it in for a meal). keep_new_names: only after the person confirms an
        ingredient really differs from the near-match the server named."""
        return tools.add_recipe(_who(ctx), recipe.model_dump(), add_to_week or "", replace_slot,
                                allow_duplicate, keep_new_names)

    @mcp.tool(annotations=READ, structured_output=False)
    def grocery_list(week: Week = "this", include_cooked: bool = False) -> str:
        """The shopping list for a week's meals, combined across recipes and grouped by store section
        (meals already cooked are left off unless include_cooked). Sending it to the City Market
        cart still happens in the Smart Cart app."""
        return tools.grocery_list(week, include_cooked)

    return mcp
