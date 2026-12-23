# Smart Cart chat connector (MCP)

Plan the week's dinners, add new meals and edit the plan from a **Claude** or
**ChatGPT** chat. Both apps talk to this one server, and both read and write the
same household plan the Streamlit app uses.

## How it fits together

```
Claude chat ─┐                                    ┌─ mealplan/ (planner, rules, swaps,
             ├─ POST /mcp/<person's token> ─ mcp_server ─┤   grocery list, recipe schema)
ChatGPT chat ┘        (Vercel, Python)            └─ Supabase kv table (same data as the app)
```

- **MCP** (Model Context Protocol) is the standard both Claude and ChatGPT use
  to call outside tools. This server publishes 9 tools; the chat model decides
  when to call them.
- **Nothing is re-implemented.** Each tool calls the same Python the app runs:
  the planner, the rules engine, the swap ranking, the Confirm button's writes
  (`mealplan/plan_ops.py`), the recipe validator (`mealplan/recipe_schema.py`)
  and the grocery aggregator.
- **One household, a link per person.** Everyone sees and edits the same plan.
  Each person gets their own private connector link, so changes are stamped
  with who made them (`created_by`, `last_edited_by`, `confirmed_by`,
  `added_by`, and `by` on logged events), and one link can be cut off without
  touching the other.

## Tools

| Tool | Reads or writes | What it does |
|---|---|---|
| `start_meal_planning` | reads | House rules, cooking notes, this week / next week / draft, recent meals. Called first. |
| `search_recipes` | reads | Search the library by words, protein, cuisine, carb, time, slow cooker. |
| `get_recipe` | reads | One recipe in full, scaled to the household, as text to show in the chat. |
| `plan_week` | writes the draft | The app's planner builds a draft; `must_include` pins meals the person asked for, `use_up` builds around a protein. |
| `suggest_swaps` | reads | Ranked replacements for one meal (same ranking as the app's Replace screen). |
| `change_plan` | writes | Replace, add or remove a meal in the draft, this week or next week. |
| `confirm_plan` | writes | The app's Confirm button. |
| `add_recipe` | writes | Save a recipe the chat wrote, after validation and standardization (below). |
| `grocery_list` | reads | The week's combined shopping list by store section. Cart sending stays in the app. |

ChatGPT asks the person before running any tool not marked read-only, so the
five reading tools carry `readOnlyHint`.

## New recipes from the chat: the standardization layer

A recipe the model writes has to shop exactly like the recipes already in the
library. The grocery list combines lines across the week only when the
ingredient name *and* unit match exactly, and files each line by its aisle.
So `add_recipe` runs three checks before anything is saved:

1. **Schema** — `recipe_schema.validate_recipe`, the same check the
   Paste-recipe screen runs (required fields, allowed proteins and carbs,
   numeric amounts, numbered steps).
2. **Standard units and aisles** — `recipe_schema.standardize` maps
   `lbs`/`pounds` → `lb`, `cups` → `cup`, `tsps` → `tsp`, blank → `count`,
   `to taste` → `servings` (kept on the recipe, left off the grocery list),
   and aisles to the library's own names. An unknown unit or aisle, or an
   amount of 0 on something to buy, is sent back to the chat to fix.
3. **Ingredient names** — a new name that is one small step from a name the
   library already uses ("limes" vs "lime") is sent back with the library's
   spelling, because the two wouldn't combine on the list. The chat uses the
   library's name, or confirms with the person and resends with
   `keep_new_names`.

After saving, the reply says which ingredients already map to a saved City
Market product and which are new; new ones get matched at the store when you
build the cart, as every recipe does today.

## Setting it up (needs Scott's go-ahead — nothing here is live yet)

1. **Make a token per person** (a long random string — it works like a password):
   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
2. **Create a Vercel project** from this repo (Vercel → Add New → Project →
   `SLED44/smart-cart`). `pyproject.toml` tells Vercel to load
   `mcp_server.app:app`; `.vercelignore` keeps the Streamlit app out of that
   build. Region is `sfo1`, next to the Supabase project in us-west-1.
3. **Environment variables** in that Vercel project:
   - `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` — same values as Streamlit's secrets
   - `SMARTCART_MCP_USERS` — `scott:<token1>,lauren:<token2>`
4. **Check it's up:** `https://<project>.vercel.app/` answers `ok`.
5. **Add the connector**, each person with their own link
   `https://<project>.vercel.app/mcp/<their token>`:
   - Claude: Settings → Connectors → Add custom connector → paste the link.
   - ChatGPT (on the web): turn on Developer mode in Settings, then create a
     connector with the link and authentication "No authentication". The
     menu names move around; OpenAI's developer-mode guide has the current
     steps. Custom connectors depend on the ChatGPT plan, so check hers.

To cut someone off, remove their entry from `SMARTCART_MCP_USERS` and redeploy.

## Security notes

- The link *is* the credential, the same model as the SLED44 Coach connector.
  Anyone with a link can read and change the meal plan and recipes. Treat it
  like a password; don't paste it into chats or docs.
- The server only touches meal-planning keys (`recipe_library`,
  `meal_plan_rules`, `pending_lineup`, `current_plan`, `next_plan`,
  `meal_plan_history`, `meal_plan_events`, and reads `preferences`). It never
  reads `kroger_tokens` or touches the cart.
- Unconfigured (no `SMARTCART_MCP_USERS`, or tokens under 32 characters) means
  every request gets a 404.
- Upgrade path: real sign-in (OAuth) instead of secret links. Both apps support
  it; it needs an authorization server, so it was left for later.

## Known limits

- **Two people saving at the same moment** can overwrite each other: each
  write reads a whole kv value and writes it back (same as the app today).
  The tools tell the model to make changes one at a time.
- **Recipes show as text.** Each app decides how text looks. A designed recipe
  card is possible later with the MCP Apps extension, which Claude (web,
  desktop) and ChatGPT support.

## Tests

```bash
pip install "mcp>=1.20,<2" uvicorn httpx
python3 -m mcp_server._tests
```

Network-free: an in-memory kv table, every tool, then a full pass over HTTP
with the official MCP client. Runs in CI next to the meal-planner suite.

Run it locally against the real data (careful: writes are real):
```bash
SMARTCART_MCP_USERS="scott:$(python3 -c 'print("x"*40)')" uvicorn mcp_server.app:app --port 8765
```
