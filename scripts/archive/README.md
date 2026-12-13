# Archived one-shot scripts

One-shot recipe-curation migration scripts from June 2026. Each `waveN_recipes.py`
file holds a batch of curated recipe data, and `apply_wave.py` / `apply_curation.py`
pushed those batches into the Supabase recipe library. They were run once per wave
and are kept only for reference — see `RECIPE_CURATION_PLAN.md` at the repo root
for the plan they implemented.

Do not re-run: they would overwrite recipes that have since been edited in the
live library.

Cook-note passes (`apply_cook_notes_YYYY_MM_DD.py`) fold "Made it with changes"
notes into their recipes and stamp `notes_applied_at`; the 2026-12-13 pass also
replaced bean sprouts in every recipe. Each takes a backup before writing.

Wave 6 (2026-12-13, `wave6a/b/c_recipes.py`) added 34 new recipes: 13 Mexican,
14 Italian and 7 more slow-cooker dishes, each based on a recipe the household
rated well. They were added through the Supabase SQL connector with an
add-only merge (`value || new`, guarded so no existing ID is touched). The
library before the merge is in kv `recipe_library_backup_20261213_wave6`.
`wave6d_enchiladas.py` (same day) added two enchilada recipes after the
household said they love enchiladas. The same pass retagged 14 tortilla
recipes from `bread` to the new `tortilla` carb. Backup:
`recipe_library_backup_20261213_wave6d`.
