# SmartCart — Claude Onboarding

> Loaded automatically by Claude Code in this directory. Quick context for future sessions.

## What this is
Single-user Streamlit app that turns a freeform grocery list into a Kroger (City Market) cart. Paste list → Claude Haiku parses + categorizes → Kroger Products API matched against household preferences → user reviews each item → posts to Kroger cart → user does checkout in the City Market app. Lives at https://sled44-smartcart.streamlit.app/ — owner is the only user.

## Stack
| Layer | Tech | Notes |
|---|---|---|
| UI | Streamlit | `main.py` is the ~250-line router; one module per screen under `screens/` |
| AI | Claude Haiku 4.5 (`claude-haiku-4-5-20251001`) | List parsing + best-match selection |
| Grocery | Kroger Public API | OAuth 2.0 + PKCE for cart writes; client_credentials for location search |
| Persistence | Supabase Postgres, single `kv (key text pk, value jsonb)` table | Project ref `odwkznptayhobwjgegin` in SLED44 org, us-west-1, free tier |
| Hosting | Streamlit Community Cloud (free) | Public visibility; `APP_PASSWORD` gates the app itself |
| Repo | https://github.com/SLED44/smart-cart (private) | `main` branch auto-deploys |

## Module map
| File | Responsibility |
|---|---|
| `main.py` | Router: screen dispatch, session bootstrap, OAuth callback handler, `st.secrets → os.environ` bridge |
| `auth.py` | Household login that survives a reload — signed cookie, no server-side session store. See Persistent login below. |
| `supabase_kv.py` | `kv_get` / `kv_put` / `kv_delete` via PostgREST. All persistence flows through here. |
| `preference_store.py` | Domain interface over KV: preferences, staples, session log, export/import |
| `kroger_auth.py` | OAuth (hosted flow + local CLI fallback). Tokens persist in Supabase. `NeedsAuthorization` exception. |
| `list_parser.py` | Claude call to normalize raw text → structured items |
| `product_matcher.py` | Per-item Kroger search + Claude best-match. Parallel: `ThreadPoolExecutor(5)`. |
| `sale_scanner.py` | Pre-review pass for on-sale alternatives to preferred items. Parallel: 5 workers. |
| `cart_manager.py` | Posts confirmed items to Kroger cart. |
| `sc_design.py` | Design-system helpers — return HTML strings for stat tiles, savings hero, product cards, badges. Render with `st.html()`, NOT `st.markdown()`. |
| `style.css` | Full design-system CSS. Loaded once at startup. See Design-system notes below. |
| `.streamlit/config.toml` | Streamlit native-widget theme (primary green for buttons, sliders). |
| `mcp_server/` | Chat connector for Claude/ChatGPT (Vercel). See "Chat connector (MCP)" below. |

## Chat connector (MCP) — Dec 2026
`mcp_server/` is a second front door to the meal planner: an MCP server that
Claude and ChatGPT both add as a custom connector, so the household can plan
the week, swap meals, view recipes, add brand-new recipes and get the grocery
list from a chat. It runs on Vercel (not Streamlit Cloud, which can't serve
an API route) and reads/writes the same kv keys as the app. Every tool is a
thin adapter over `mealplan/`; the Confirm-plan writes live in
`mealplan/plan_ops.py` and the recipe validator + standardizer in
`mealplan/recipe_schema.py`, both shared with the screens. One private link per
person (`SMARTCART_MCP_USERS`), one shared household plan. Setup, security and
tool list: `mcp_server/README.md`. Tests: `python3 -m mcp_server._tests`.

## How to update
1. Edit files locally.
2. (Optional) Local smoke test: `streamlit run main.py` after `source .venv/bin/activate`.
3. Commit + push:
   ```bash
   git add -A && git commit -m "what changed" && git push
   ```
4. Streamlit Cloud auto-deploys within ~30s. Logs: https://share.streamlit.io/ → app → Manage app.

### Secrets (two places)
- **Local dev**: `.env` (gitignored, has real values)
- **Streamlit Cloud**: app settings → Secrets (TOML format, see `.streamlit/secrets.toml.example`)

`main.py` bridges `st.secrets → os.environ` so backend modules can stay env-var based. `load_dotenv(override=True)` because the host shell may have stale empty values for `ANTHROPIC_API_KEY`.

### Touching the database
Schema lives in the Supabase dashboard. Single `kv` table is all we need; if you add another table, do it through a SQL migration in the dashboard and document it here.

### Design system
The visual layer was built from a Claude Design hand-off (May 2026). Architecture:

- **`style.css`** holds the full token system: `:root` palette (oklch), type scale, spacing tokens, and all `.sc-*` class definitions (`.sc-stat-card`, `.sc-savings-card`, `.sc-match-row`, etc.).
- **`sc_design.py`** contains Python functions that return HTML strings for each visual primitive. Call from any screen with `st.html(stat_card(...))`.
- **`.streamlit/config.toml`** sets Streamlit's native widget theme so buttons/sliders/checkboxes match the design-system green.

**Critical rendering rules** (learned the hard way):
1. **Use `st.html()`, not `st.markdown()`** for any HTML primitive. `st.markdown` runs the content through a markdown parser that mangles `*` characters in CSS comments and inserts unexpected tags.
2. **Never put a raw `<` in `style.css` — not even inside a comment.** `st.html` sanitizes with DOMPurify, whose `SAFE_FOR_XML` rule (on by default) force-removes any element whose text contains `<` followed by `/`, `!`, or a word character. One literal `<style>` in a comment silently deletes the **entire** stylesheet — no error, no partial styling. `main.py`'s `_css_safe()` defensively rewrites every `<` as the CSS escape `\3c `, which the CSS parser treats as identical.
3. **`:root` CSS variables, `oklch()`, and `.sc-*` class rules all work fine.** Once the stylesheet actually lands, vars resolve normally throughout Streamlit's DOM.

**History (corrected 2026-07-23).** From the May 2026 refresh until 2026-07-23, `style.css` never loaded at all: its banner comment contained a literal `<style>`, so DOMPurify dropped all 10KB. The UI only looked right because `sc_design.py` writes literal inline styles on every element. Two notes in this file blamed `:root` inheritance for that; both were wrong and have been rewritten. Bisected on Streamlit 1.54 with a scratch probe app: `< b` and `<--` survive; `<style>`, `<!--`, and `<3` do not. Size, `@media`, and `oklch()` were all ruled out — an 11KB filler stylesheet loads fine.

To add a new visual primitive you can now use either approach: a `.sc-*` class in `style.css`, or inline `PALETTE` colors in an `sc_design.py` helper. Existing helpers are all inline-styled; see the DRY-the-colors backlog item.

**Making a whole card clickable.** Streamlit can't put markup inside a button,
so the pattern (used by the planner home's meal cards) is: render the card
markup and a `st.button` together inside `st.container(key="...")`, then use
the `.st-key-<key>` class the container gets to (a) draw the card's border and
hover state, and (b) lift the button out of the flow — `position:absolute;
inset:0` on its element container, transparent background and `color:
transparent` — so it becomes an invisible hit layer over the whole card. See
`.st-key-mph_card_on_*` in `style.css`. Two gotchas: passing `help=` to that
button wraps it in tooltip spans that can't be stretched, and the fallback if
the stylesheet ever fails to load is an ordinary titled button under the card
(still clickable) — so keep the button's label meaningful.

### Persistent login
`st.session_state` dies with the WebSocket, so the bare `authenticated` flag
logged you out on every refresh, on the Kroger OAuth round-trip, and after each
Streamlit Cloud idle-restart. `auth.py` backs it with a first-party cookie
(`sc_auth`) holding `v1.<expires_at>.<hmac-sha256(APP_PASSWORD, ...)>` — no
secret in the cookie, nothing stored server-side (a paused Supabase can't lock
you out), and rotating `APP_PASSWORD` invalidates every outstanding token.

- **Read and write both happen in the browser**, via a zero-height
  `st.components.v2` "bridge" (hence `streamlit>=1.51`). Its JS writes any
  queued cookie change to `document.cookie`, then reports the cookie's value
  back to Python, which triggers one rerun. Until 2026-10-14 the read used
  `st.context.cookies` only — that works locally but is **always empty on
  Streamlit Community Cloud** (reportedly its proxy filters cookies off the WebSocket
  handshake), so the login cookie sat in the browser unread and every
  refresh asked for the password. `st.context` is still checked first (local
  dev restores instantly). Simulate Cloud locally by making
  `auth._cookie_from_server()` return `""`.
- Writes are queued in `session_state` (`auth.start_session()` /
  `end_session()`) and flushed by `auth.sync_cookie()` on the *next* run,
  because the `st.rerun()` that navigation triggers would otherwise discard
  the element.
- Each page load logs one `AUTH restore: server_cookie=… browser_cookie=…
  valid=…` line — the first thing to check if logouts come back.
- **iPad/iPhone (any browser — all are WebKit):** script-written cookies are
  deleted after 7 days without a visit (ITP). A week away = one password
  prompt; unavoidable for a cookie set from JS.
- The cookie is consulted **once per Streamlit session**, so signing out isn't
  undone by the stale value still sitting in this connection's headers.
- Sign out lives in the meal planner's **⚙ Settings + admin** expander.
- 30-day expiry, refreshed on any visit past the halfway mark.

### Rotating credentials
- **Anthropic key**: console.anthropic.com → keys → revoke + replace → update `.env` + Streamlit secrets
- **Kroger client secret**: developer.kroger.com → app → regenerate → same two places
- **Supabase service key**: dashboard → Settings → API → roll → same two places
- **APP_PASSWORD**: just edit both places

## Enhancement backlog
Rough priority order. Pick from the top.

### Shipped 2026-05-16 (efficiency + bug pass)
- ✅ Pack-size quantity bug — "4 eggs" no longer becomes 4 cartons. `_adjust_quantity_for_pack_size` now does `ceil(N / pack_count)` so 4 eggs → 1 carton, 24 → 2.
- ✅ Skip-LLM shortcuts in `product_matcher._try_shortcut_match`: single Kroger result → use it; top result unambiguously matches item name (all words present, no other top-5 result also matches) → use it. Both skip the Claude call entirely.
- ✅ Trim Claude's candidate list from 10 → 5 products (search is already relevance-sorted; positions 6-10 effectively never get picked).
- ✅ Compact matcher system prompt from ~1,000 chars → ~460.
- Combined effect: ~60% fewer LLM tokens per session on typical lists. Matching also faster (fewer round-trips).

### Shipped in May 2026 design refresh
- ✅ Product images on review cards (`sc_design.product_card`, 140px)
- ✅ Match badge restyle (pastel pills, palette in `sc_design.py`)
- ✅ Voice copy across home / item filter / matching spinner / sale scan / summary
- ✅ Pastel stat tiles on home screen (replaces `st.metric`)
- ✅ Sale-scan savings hero card
- ✅ Streamlit native widget theme (`.streamlit/config.toml`)

### Carried over from Claude Design hand-off (NOT shipped)
1. **Matching screen progress UI** — currently a basic spinner. Mocks in the design hand-off show a step-by-step grid of `matching_row` rendering as items resolve. Requires threading callback in `product_matcher.match_items` so the UI can render mid-flight. Helpers `matching_row` and `progress_section` are already in `sc_design.py` waiting to be wired.
2. **Preferences screen redesign** — Claude Design has richer mocks: per-row product cards, drag handles, qty steppers, search bar with inline edit. Current screen is functional but plain.
3. **Staples screen redesign** — same situation, mocks exist for category grouping + drag-to-reorder.
4. **Tablet/mobile pass** — no responsive rules exist yet. (This item used to claim `style.css` had a `@media (max-width: 760px)` block that Streamlit's chrome overlaid; there is no such block — corrected 2026-07-23.) Needs an actual `@media` block in `style.css`, plus `st.set_page_config(layout="centered")` and tighter padding overrides.
5. **Step pills in header bar** — the mockup shows a 6-step progress indicator (Paste → Trim → Match → Deals → Review → Done) across the top of every screen. Not implemented.

### Out-of-the-gate polish (still relevant)
1. **Empty/loading states** — most screens show "" or a spinner. Add skeletons for the parse → match transition so the user sees what's about to happen.
2. **Tighter review-queue vertical rhythm** — too much whitespace between primary card and alt cards. Drop padding in product card / inline section margins.

### Design-system cleanup (DRY the colors)
**Status**: unblocked 2026-07-23 — not yet done. Every `sc_design.py` helper repeats oklch literals inline. The old premise for that ("Streamlit's DOM doesn't inherit `:root` CSS vars") was wrong; the real problem was that `style.css` never loaded. It loads now, and `var(--sc-*)` off `:root` resolves correctly — verified in the running app. So the fix is just: replace the literal colors in `sc_design.py` with `var(--sc-*)` references, keeping `PALETTE` as the fallback map. No `.stApp` scoping needed. Worth doing on a branch and eyeballing each screen, since ~40 rules went live at once when the stylesheet was fixed.

### Quick wins (≤30 min each)
6. **Auto-detect expired Kroger refresh token on home screen** and surface the Connect Kroger banner proactively rather than mid-match.
7. **Edit-a-preference UI** — `preference_store.update_preference_upc()` exists but no screen uses it. Add an "Edit" button next to Delete on the Preferences screen.
8. **Repeat last order** — one-click button on home: pulls last `session_log` entry's items and pre-populates the textarea or jumps straight to review.
9. **Staple drag-to-reorder** — `reorder_staples()` exists; UI doesn't.
10. **Cache Kroger search results in-session** — same list twice in a row currently re-queries everything. Use `@st.cache_data(ttl=300)` on `_search_kroger_products`.
10a. **Make the sauce setting do something** — `household.buy_dont_make_sauces` ("Prefer store-bought sauces / dressings") is saved by `screens/mealplan_rules.py` but no code reads it. Replace the true/false with the real rule (make easy sauces, buy fiddly ones and salad dressings — see Known quirks) and feed it into wherever Claude writes or adapts recipes.

### Medium
11. **Pantry inventory** — third KV bucket. Item filter screen prefilters items already on hand.
12. **Recipe → list** — paste a recipe URL or text, Claude extracts ingredient list. New screen + one more `claude.messages.create` call.
13. **Price history per UPC** — write every observed price to a `price_history` table (would need a new Supabase table, not just KV). Surface a sparkline on the review card.
14. **Backup automation** — nightly export to email/Dropbox so the user never has to remember the Backup & Restore button.
15. **Brute-force protection on login** — current password check has no rate limit. 3 failed attempts → cooldown.

### Architecture cleanup (only worth doing if the app keeps growing)
16. ✅ **Split `main.py`** into a `screens/` package — done; `main.py` is now just the router (~250 lines) and each screen is its own module.
17. **Split `product_matcher.py`** (850 LOC) into `kroger_api.py` (HTTP layer), `claude_select.py` (LLM prompt + parsing), `matching.py` (orchestration).
18. **Replace `print()` with `logging`** — would surface nicely in Streamlit Cloud's structured log view.
19. **Tests** — there's only one self-test in `preference_store.py --test`. Worth pytest skeletons for `list_parser`, `product_matcher` (with mocked Kroger), `cart_manager` (with mocked Kroger).
20. **Type hints + ruff** — partial coverage; not a blocker but would catch a class of bugs (the `add_staples` NameError caught during the migration was a textbook case).

### Speculative / nice-to-haves
21. Multi-store price comparison (Kroger + Safeway + Target).
22. Voice input → text via Whisper.
23. Browser extension that scrapes recipe sites' "Add to grocery list" buttons.
24. Per-item household member tagging ("Lily's snacks").

## Known quirks future-you will hit
- **Kroger OAuth redirect URI must match exactly** in two places: `KROGER_REDIRECT_URI` (Streamlit secrets) and the Kroger developer portal app config. Trailing slash matters. If you ever change the Streamlit URL, update both.
- **OAuth state is stored in Supabase** (`oauth_pending:<state>` keys), not Streamlit `session_state` — the latter doesn't survive the external redirect. Don't refactor this without understanding why.
- **Streamlit free tier kills containers on inactivity** — first request after a few hours takes ~10s cold start. Acceptable for weekly shopping.
- **Service-role key bypasses RLS**. RLS is enabled as a safety net but no policies exist. If you add other clients (mobile app, browser extension), introduce anon-key + RLS policies before exposing it.
- **`load_dotenv(override=True)`** is intentional — the user's shell exports `ANTHROPIC_API_KEY=` (empty) from Claude Desktop, which would otherwise silently shadow the `.env` value.
- **Quantity from notes only applies to items the list didn't count.**
  `product_matcher.suggested_quantity()` reads an item's notes as the *total*
  amount wanted ("2 lbs" ÷ a 12 oz pack → 3), which is only true for the shape
  the parser gives butcher/deli items (quantity 1, unit "", weight in notes).
  Meal-plan lines like `2 can cannellini beans (15 oz)` parse to quantity 2
  with "15 oz" in notes — there the size is ONE can, and dividing collapsed
  2 cans to `ceil(15 / 15.5)` = 1. Worse, items with a saved preference are
  auto-confirmed (`screens/_shared.split_auto_confirmed`), so it happened with
  no review card to catch it. Every call site now goes through
  `product_matcher.coverage_quantity(item, product)`, which returns None for
  anything the parser counted (quantity > 1). Fixed 2026-08-23; regression
  tests in `python3 product_matcher.py --test`.
  **Since 2026-11-07 the proposed quantity comes from
  `product_matcher.default_quantity(item, product)`** (review screen and
  auto-confirm). It starts from `requested_quantity` (the parser's number),
  because `item["quantity"]` is pack-adjusted for the *original* match.
  Reusing that number after a swap turned "Zucchini Tray 3 ct" into 1 loose
  zucchini. The review screen recomputes on every swap unless the user has
  typed a number. A weight unit ("1.5 lb" as quantity+unit) is covered by
  weight, and cups/tbsp/tsp mean 1 package unless the product is in fl oz.
  Butcher items given as a piece count get an estimated weight from the
  parser ("2 pieces, ~1.5 lbs"). The run_log review that found these is
  summarised in the 2026-11-07 commit.
- **A rejected cart add becomes quantity 1 — now flagged, not silent.**
  `cart_manager._post_individually()` retries a 400 *without* the `quantity`
  field (some Kroger API versions reject it); Kroger then adds exactly one.
  Since 2026-09-28 that item is marked `qty_dropped`, the WARNING log line
  carries Kroger's 400 body, and the summary screen lists it so the user fixes
  the amount in the City Market app. Suspected (unproven — no logs survived)
  cause of 4 carrots arriving as 1 on 2026-09-27: loose carrots (PLU 4562) are
  Kroger `soldBy: WEIGHT`; if Kroger rejects a quantity on weight-sold items,
  this path is exactly what fires. Check `run_log` after the next run with a
  weight-sold item.
- **Cook times are minutes in the data and hours on screen.** Slow-cooker
  recipes legitimately carry 400-500 `ready_in_minutes` (10 in the library do),
  and "500 min" reads as a bug. Every screen renders time through
  `recipe_units.format_minutes()` → "8 hr 20 min" (or "8h 20m" on the compact
  home tiles). Don't format it inline again.
- **Kroger API rate limits aren't published precisely.** 5 parallel workers is conservative. If you see 429s, drop `MATCH_WORKERS` and `SCAN_WORKERS`.
- **Streamlit Cloud sleeps the app after 12 h without traffic** — a cold wake
  is the "Yes, get this app back up" page and ~30 s+. `.github/workflows/streamlit-keepalive.yml`
  opens the app in headless Chromium every 6 h (`scripts/streamlit_keepalive.py`),
  clicks the wake button if needed, and waits for the login screen. It never
  logs in. curl pings and commits don't count as traffic. Unsupported by
  Streamlit, so if they change the sleep page the job fails (GitHub emails;
  screenshot uploaded as a run artifact) — update `WAKE_BUTTON` /
  `APP_READY_TEXT` in the script.
- **Supabase free-tier pausing can't be reliably prevented — so the keepalive self-heals instead.** Learned July 2026 in two stages: (1) read-only GET pings don't count as "sufficient activity"; (2) even a daily *verified write* didn't stop the 2026-07-08 pause — Supabase paused the project one minute after a successful write, because once their scanner flags a project the pause proceeds anyway. `.github/workflows/keepalive.yml` (v3) runs daily (09:23 UTC), upserts kv key `keepalive:last_ping` and verifies it via a per-run nonce; if the write fails because the project is paused, it **auto-restores** via the Supabase Management API, waits for `ACTIVE_HEALTHY`, and retries. It also re-enables itself via the GitHub API to reset GitHub's 60-day scheduled-workflow disable timer. GitHub only emails a failure when auto-restore itself fails — that's when a human needs https://supabase.com/dashboard/project/odwkznptayhobwjgegin. Unpausing is **free** within 90 days of a pause (never a paid unlock); past 90 days the project is unrecoverable (data export only). Required repo secrets: `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_ACCESS_TOKEN` (personal access token for the restore path).
- **Streamlit CSS gotchas** to remember — all of them are the sanitizer, and all of them fail *silently*:
  - **A raw `<` anywhere in a CSS payload kills the whole `<style>` element.** DOMPurify's `SAFE_FOR_XML` removes any element whose text has `<` followed by `/`, `!`, or a word char. A `<style>` inside a `/* comment */` is enough. This made `style.css` completely inert from May 2026 to 2026-07-23. `main.py`'s `_css_safe()` rewrites `<` → `\3c ` to immunize it. Size, `@media`, and `oklch()` are *not* problems — an 11KB filler sheet loads fine.
  - `st.markdown` mangles CSS (interprets `*` as emphasis). Use `st.html` for any raw HTML/CSS injection. `st.markdown` also truncates at the first literal `</style>`, which `st.html` does not.
  - `:root` CSS variables **do** propagate fine, as do `oklch()` colors and `.sc-*` class rules. Earlier notes here claimed otherwise; that was a misdiagnosis of the `<`-in-comment bug.
  - `st.html`'s sanitizer silently strips inline `<svg>` — SVG renders as blank space, no error. Build art from plain styled `<div>`s instead (see `sc_design.recipe_tile_html`). Inline SVG *does* work inside `st.components.v1.html` iframes (not sanitized) — that's where `sc_design.recipe_art` is still used (cook-pane).
  - Debugging tip: `st.html` sends style-only payloads to Streamlit's *event* container, not the main tree, so don't panic when the `<style>` isn't where you expect. To check whether a sheet actually landed, look for one of its selectors in `document.styleSheets` rather than for the tag.

- **Diagnosing a bad order: read `run_log` first.** Every cart post writes an item-level trace to kv key `run_log` (last 10 runs): the raw list text, and per item the requested qty → review default → qty sent → qty in cart, matched UPC/product/size, Kroger `sold_by` (UNIT vs WEIGHT), edits, swaps, and `qty_dropped`. Query: `select value->-1 from kv where key='run_log'`. Streamlit Cloud stdout (`STAGE`/`PARSE`/`MATCH`/`REVIEW`/`AUTO`/`CART` lines) is lost on container recycle, so don't rely on it after the fact.
- **Editing recipes from a Claude session: no semicolons inside SQL text literals.** The Supabase MCP `execute_sql` tool hangs to its 60s timeout on any statement whose quoted text contains a `;` (e.g. a recipe step "toss with chicken; marinate"). It never reaches Postgres: the same write with `set statement_timeout = '20s'` still hangs for 60s, while the identical text with "and" in place of `;` saves instantly, and a 200KB rewrite of `recipe_library` takes milliseconds. Likely the tool splits statements on every `;` without respecting quotes (inferred, not confirmed). Workaround: reword or use `,`/`.` in text you write via MCP. The app itself is unaffected (it writes JSON through PostgREST). Also: the cook pane keys ingredient checkmarks by array index (`screens/_cook_pane.py`), so append new ingredients rather than reorder when editing a recipe someone may be cooking. Found 2026-10-13.
- **"Use up this protein" matches the cut, not the animal.** The planner home's
  🎯 field ("1.5 lb pork shoulder") fills slot 1 with a recipe using that cut
  (`added_via: "protein_target"`, slot carries `target_cut`); Replace on that
  slot is cut-only and "5 new options" pages until the library runs out.
  Proteins are only tagged `pork`/`beef`, so `mealplan/protein_match.py`
  matches ingredient *names* word-for-word ("pork loin" ≠ "pork tenderloin",
  butt = shoulder, broth/sauce never count; a bare "fish" falls back to the
  tag). **Library only, by decision (2026-09-28)** — no Spoonacular, no LLM;
  when a cut runs dry the screens say so and point at Paste recipe. Target
  matches ignore the slow-cooker toggle (both shoulder recipes are
  slow-cooker). Tests: `protein_target_tests` in `mealplan/_tests.py`.
- **Step → ingredient highlighting is tagged by Claude, once per recipe.** The cook pane lights a step's ingredients from `recipe["step_ingredients"]` (`{"fp": ..., "map": {"<step>": [ingredient indices]}}`), written by `mealplan/step_tags.py` the first time a recipe is opened in cooking mode (one Haiku call, spinner). `fp` hashes the ingredient lines + step texts, so editing a recipe re-tags it on the next open. Don't go back to text matching as the primary source: the old last-word substring matcher lit all three sauces on Beef & Broccoli's rice step ("sauce**pan**") and never lit ~30% of ingredients. `keyword_map` (whole-word, plural-tolerant) is only the fallback when Claude is unreachable. Tag the whole library ahead of time with `python3 -m mealplan.step_tags --backfill`; inspect one with `--show <recipe_id>`. Tests: `step_tag_tests` in `mealplan/_tests.py`. Added 2026-10-14.
- **Cook notes vs. recipe text: check `notes_applied_at`.** "Made it with
  changes" saves `user_notes` but never edits the recipe. A recipe whose notes
  have been folded into its ingredients/steps carries `notes_applied_at`; one
  with `user_notes` and no stamp (or a `last_cooked_at` newer than the stamp)
  still has pending notes. Passes: `scripts/archive/apply_cook_notes_2026_10_18.py`,
  `..._2026_10_27.py` (naan with every Indian curry), `..._2026_12_13.py`
  (pho, Greek orzo soup, chicken parm, burritos, teriyaki salmon + bean sprouts).
- **Recipes cook in whole batches — never scaled down.** The cook pane and
  grocery list multiply by `recipe_units.batch_scale(household, servings_original)`
  = `max(1, ceil(household / servings))`. A serves-6 chili is made as a full
  batch (leftovers) instead of ⅔ of one, and a serves-2/3 recipe doubles —
  so no multiplier ever splits a can (user's call, 2026-10-18). The old
  household÷servings ratio was behind pasta e fagioli's "portions look cut
  down" note (serves 5 → ×0.8). All three scale sites go through `batch_scale`;
  don't reintroduce a ratio inline.
- **Review cards show the recipe's own wording — best-effort.** The meal-plan
  hand-off turns ingredients into plain text for list_parser, so recipe
  provenance is kept on the side: `grocery.recipe_context()` →
  `session_state.recipe_context` (`context_key` → `[{recipe, lines}]`, lines =
  verbatim `original_text`). The review screen looks items up by
  `grocery.context_key(item_name)` (case/plural/word-order/prep-word blind) and
  renders `sc_design.recipe_context_card`. An item the parser renamed past
  recognition, or the user edited, just shows no box. Dropped at Sort time when
  the list didn't come from the meal plan. Auto-confirmed items never show it.
  Added 2026-10-18.
- **Sale scan stays in the preferred item's Kroger department.** The scan
  searches by item name, so "raspberries" returned on-sale flavored yogurt
  (similar size, cheaper) week after week. `sale_scanner._same_department`
  now requires the candidate's Kroger `categories` to include the
  preference's saved `category` (Kroger's own `categories[0]`, stored at save
  time — not SmartCart's parser category). Skipped (old behavior) when the
  preference has no category or a cross-aisle label: "Natural & Organic" or
  "International" — 13 of 69 prefs as of 2026-10-18, left as-is by decision.
  Sale suggestions are not logged anywhere (not in `run_log`). Tests:
  `python3 sale_scanner.py --test`. Added 2026-10-18.
- **This week + next week.** `mealplan/weeks.py` owns two confirmed plans:
  kv `current_plan` and `next_plan`. Home's "Plan next week" sets the
  pending lineup's `target: "next"`; confirming it writes `next_plan` while
  this week still has meals (otherwise `current_plan`). Each slot gets
  `cooked_at` from the cook screen's Made it / Save notes (`weeks.mark_cooked`
  — this week first, then next week) or the ✓ Cooked toggle on the plan
  screen. **Nothing flips automatically**: once every slot is cooked, home
  shows "Move on to next week →" (`weeks.advance()` promotes `next_plan`);
  an early, secondary version of that button shows while meals are left.
  Swap / add / remove on a confirmed week go through `weeks.save(...,
  meals_changed=True)`, which nulls `grocery_list_generated_at` and rewrites
  that week's `meal_plan_history` entry (matched on `confirmed_at`) so the
  recently-cooked penalty sees what's really planned. Confirming next week
  bumps `rules.state.current_week` at confirm time, same as before. Added
  2026-12-13; tests `weeks_tests` in `mealplan/_tests.py`.
- **Swap screen: slow-cooker slots and search.** The swap screen edits the
  pending lineup or a confirmed week (`mealplan_swap_target` = `pending` |
  `current` | `next`; confirmed weeks get Replace ⇄ on the plan screen).
  Replacing a slow-cooker meal defaults to "🍲 Only slow-cooker recipes"
  (`get_swap_candidates(equipment="slow_cooker")`, any protein, library only).
  The 🔎 search box (`swap.search_recipes`) searches the whole library by
  title / cuisine / protein / ingredient and ignores every filter, showing
  hard-rule breakers (shrimp cadence, ceilings, spicy) with a warning rather
  than hiding them; never-again, retired and in-plan recipes stay hidden.
  It replaced the old "Name search" filter box. Picks log `added_via: "search"`.
- **No bean sprouts — the store doesn't reliably have them.** Removed from all
  four recipes on 2026-12-13 with a per-dish substitute (pho → napa cabbage,
  pad thai → matchstick carrots, Thai sausage salad → red bell pepper,
  Vietnamese beef-noodle → radishes). Don't add them back when writing or
  importing a recipe; pick a substitute that fits the dish, not one blanket swap.
- **Tortillas are their own carb, not bread.** Carb tags are `rice, pasta,
  bread, tortilla, grain, potato, salad`. Until 2026-12-13 the Spoonacular
  tagger filed "tortilla" under bread, so every taco/burrito/enchilada night
  used up the once-a-week bread cap meant for burgers and sandwiches (a
  taco night scored 45 points lower in any week that already had a burger). Tortilla has no
  cap by default (`carb_limits.tortilla: null`, editable on the rules
  screen). Saved rules from before then lack the key and get it from
  defaults via `_merge_with_defaults`. Tag tacos, burritos, quesadillas,
  enchiladas, flautas and chilaquiles `tortilla`. Also: the household
  *loves* enchiladas. The never-again'd enchilada recipes were scraped junk
  cut before ever being cooked, not a verdict on the dish.
- **Green onions/scallions are a bunch, not a count.** The parser prompt and `mealplan_active._COUNT_PORTION` both collapse "4 scallions" to 1 bunch; only an explicit "N bunches" buys more.
- **Household sauce rule: make the easy ones, buy the fiddly ones.** When writing
  or editing a recipe, make a sauce from scratch if it's quick and uses pantry
  staples (whisk-and-go, no cooking down). Buy anything that's a pain to make
  (teriyaki and similar) and salad dressings in general — slaw dressing was
  the exception the user chose to make (2026-10-28, honey-Dijon cider dressing
  in `gen_pork_tenderloin_slaw`). When unsure, ask. The meal-plan rules
  checkbox `household.buy_dont_make_sauces` does **not** enforce this — nothing
  reads it (see backlog 10a).

## Useful one-liners

```bash
# Smoke test everything
python3 supabase_kv.py && python3 preference_store.py --test

# Meal-planner suite (network-free; same thing CI runs) + auth token self-test
python3 -m mealplan._tests && python3 auth.py --test

# Pull a fresh local backup from Supabase
python3 -c "import json, preference_store; print(json.dumps(preference_store.export_data(), indent=2))" > backup_$(date +%Y%m%d).json

# Tag every recipe's steps -> ingredients (cook-pane highlighting); re-runnable
python3 -m mealplan.step_tags --backfill

# Re-auth Kroger locally (rarely needed — hosted flow self-heals)
python3 kroger_auth.py --reauth

# Tail Streamlit Cloud logs
# (no CLI — use https://share.streamlit.io/ → app → Manage app → Logs panel)
```

---
*Last update: 2026-12-13 — next-week plan with a "Move on to next week" flip, slow-cooker-for-slow-cooker swaps, whole-library search on the swap screen; five cook notes folded in and bean sprouts replaced (`scripts/archive/apply_cook_notes_2026_12_13.py`). Previous: 2026-10-14 — persistent login actually persists on Streamlit Cloud (browser-side cookie bridge; `st.context.cookies` is empty there) + Streamlit keep-alive workflow. Previous: 2026-09-28 — "use up this protein" 🎯 slot on the meal planner (cut-level matching, library only). Previous: 2026-08-22 — persistent login (`auth.py` signed cookie; sign-out in meal-planner settings) and clickable meal tiles on the meal-planner home (each meal opens straight into cooking mode). Previous: 2026-07-23 — fixed `style.css` never loading (DOMPurify dropped it over a literal `<style>` in a comment); corrected the Design-system notes that had blamed `:root` inheritance. Previous: 2026-05-16 — Claude Design system refresh (pastel stat tiles, savings hero, refreshed product cards, voice copy pass). Previous: 2026-05-15 migration from local-only → Streamlit Cloud + Supabase. Single-user household tool. Not for distribution.*
