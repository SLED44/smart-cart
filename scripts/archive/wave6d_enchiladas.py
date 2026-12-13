"""
wave6d_enchiladas.py — Wave 6 part D (2026-12-13): two enchilada recipes.

Why: the household loves enchiladas. The library said otherwise only
because 5 scraped Spoonacular enchilada recipes were never-again'd without
ever being cooked (a data-quality cut, not a taste verdict), and the June
curation pass then retired a 6th on the inference "they don't like
enchiladas". The one survivor, nyt_chicken_enchiladas, is red sauce +
rotisserie chicken, so these two avoid repeating it:

  Slow-Cooker Green Chicken Enchiladas (Suizas): salsa verde + sour cream,
      chicken cooked in the slow cooker, spinach and corn in the filling
  Beef & Black Bean Enchiladas Rojas: ground beef, peppers and zucchini,
      flour tortillas, store-bought mild red sauce (a cook-down sauce, so
      bought per the household sauce rule)

Both are rolled enchiladas, not the layered casseroles, and both carry the
new "tortilla" carb (not "bread"). Applied the same way as 6a-6c (see
wave6c_recipes.py): built with library._merge and merged into kv
recipe_library with a guarded add-only `||` UPDATE, after a backup to kv
`recipe_library_backup_20261213_wave6d`.
"""


def _i(name, amount, unit, aisle, group, text):
    return {"name": name, "amount": amount, "unit": unit, "aisle": aisle,
            "group": group, "original_text": text}


def _s(*texts):
    return [{"step_number": n, "text": t} for n, t in enumerate(texts, 1)]


def _recipe(id, title, cuisine, protein, carbs, equipment, prep, cook, servings,
            ingredients, steps, source_url=""):
    return {
        "id": id, "title": title, "source": "claude_chat", "source_url": source_url,
        "image_url": "", "servings_original": servings, "prep_minutes": prep,
        "cook_minutes": cook, "ready_in_minutes": prep + cook, "cuisines": [cuisine],
        "diet_tags": [], "dish_types": ["main course"], "equipment": equipment,
        "proteins": [protein], "carbs": carbs, "status": "active",
        "regen_pending": False, "ingredients": ingredients, "instructions": steps,
    }


WAVE = [
    _recipe(
        "gen_sc_chicken_enchiladas_suizas", "Slow-Cooker Green Chicken Enchiladas (Suizas)",
        "mexican", "chicken", ["tortilla"], ["slow_cooker", "oven"], 25, 260, 6,
        [
            _i("boneless skinless chicken thighs", 2, "lb", "Meat", "Chicken", "2 lb boneless skinless chicken thighs"),
            _i("yellow onion", 1, "count", "Produce", "Chicken", "1 yellow onion, diced"),
            _i("garlic", 3, "clove", "Produce", "Chicken", "3 garlic cloves, minced"),
            _i("ground cumin", 1, "tsp", "Spices and Seasonings", "Chicken", "1 tsp ground cumin"),
            _i("kosher salt", 1, "tsp", "Spices and Seasonings", "Chicken", "1 tsp kosher salt"),
            _i("salsa verde (16 oz)", 2, "jar", "Canned and Jarred", "Chicken", "2 (16-oz) jars mild salsa verde, divided"),
            _i("baby spinach", 5, "oz", "Produce", "Filling", "5 oz baby spinach"),
            _i("frozen corn", 1, "cup", "Frozen", "Filling", "1 cup frozen corn"),
            _i("shredded Monterey Jack", 2, "cup", "Cheese", "Filling", "2 cups shredded Monterey Jack, divided"),
            _i("sour cream", 1, "cup", "Dairy", "Sauce", "1 cup sour cream"),
            _i("corn tortillas", 12, "count", "Bakery", "Enchiladas", "12 (6-inch) corn tortillas"),
            _i("vegetable oil", 2, "tbsp", "Oil, Vinegar, Salad Dressing", "Enchiladas", "2 tbsp vegetable oil"),
            _i("avocado", 1, "count", "Produce", "For serving", "1 avocado, diced"),
            _i("fresh cilantro", 0.25, "cup", "Produce", "For serving", "1/4 cup chopped cilantro"),
        ],
        _s(
            "Put the onion, garlic, cumin and salt in the slow cooker. Lay the chicken on top and pour 1 jar of salsa verde over it.",
            "Cover and cook on LOW 4-5 hours (or HIGH 2.5-3) until the chicken shreds easily with a fork.",
            "Lift the chicken into a big bowl and shred it with two forks. Stir the spinach and corn into the hot liquid in the cooker for 2 minutes until the spinach wilts, then lift the vegetables and onion out with a slotted spoon into the bowl with the chicken. Save 1/2 cup of the cooking liquid. Stir 1 cup of the cheese into the filling.",
            "Heat the oven to 400°F. Whisk the second jar of salsa verde with the sour cream and the saved 1/2 cup of cooking liquid. That's the creamy suiza sauce. Spread 1 cup of it over the bottom of a 9x13 baking dish.",
            "Soften the tortillas so they don't crack: brush both sides lightly with oil, stack them, wrap in a damp paper towel and microwave 45-60 seconds until pliable.",
            "Fill each tortilla with about 1/3 cup of the chicken, roll it up and lay it seam-side down in the dish, snug in one layer.",
            "Pour the rest of the sauce over, covering the ends so they don't dry out, and scatter the remaining 1 cup of cheese on top. Bake 20 minutes until bubbling and the cheese has browned in spots.",
            "Rest 5 minutes, then top with avocado and cilantro.",
        ),
    ),
    _recipe(
        "gen_beef_bean_enchiladas_rojas", "Beef & Black Bean Enchiladas Rojas",
        "mexican", "beef", ["tortilla"], ["skillet", "oven"], 20, 35, 5,
        [
            _i("lean ground beef (90/10)", 1.25, "lb", "Meat", "Filling", "1.25 lb lean (90/10) ground beef"),
            _i("vegetable oil", 1, "tbsp", "Oil, Vinegar, Salad Dressing", "Filling", "1 tbsp vegetable oil"),
            _i("yellow onion", 1, "count", "Produce", "Filling", "1 yellow onion, diced"),
            _i("red bell pepper", 1, "count", "Produce", "Filling", "1 red bell pepper, diced"),
            _i("zucchini", 1, "count", "Produce", "Filling", "1 medium zucchini, diced small"),
            _i("garlic", 2, "clove", "Produce", "Filling", "2 garlic cloves, minced"),
            _i("ground cumin", 1.5, "tsp", "Spices and Seasonings", "Filling", "1.5 tsp ground cumin"),
            _i("mild chili powder", 1, "tsp", "Spices and Seasonings", "Filling", "1 tsp mild chili powder"),
            _i("dried oregano", 1, "tsp", "Spices and Seasonings", "Filling", "1 tsp dried oregano"),
            _i("kosher salt", 1, "tsp", "Spices and Seasonings", "Filling", "1 tsp kosher salt"),
            _i("black beans (15 oz)", 1, "can", "Canned and Jarred", "Filling", "1 (15-oz) can black beans, drained and rinsed"),
            _i("red enchilada sauce, mild (19 oz)", 1, "can", "Canned and Jarred", "Sauce", "1 (19-oz) can mild red enchilada sauce, divided"),
            _i("shredded Mexican-blend cheese", 2, "cup", "Cheese", "Filling", "2 cups shredded Mexican-blend cheese, divided"),
            _i("flour tortillas", 10, "count", "Bakery", "Enchiladas", "10 (8-inch) flour tortillas"),
            _i("sour cream", 0.5, "cup", "Dairy", "For serving", "1/2 cup sour cream"),
            _i("sliced black olives (2.25 oz)", 1, "can", "Canned and Jarred", "For serving", "1 (2.25-oz) can sliced black olives, drained"),
            _i("scallions", 1, "bunch", "Produce", "For serving", "1 bunch scallions, sliced"),
        ],
        _s(
            "Heat the oven to 375°F.",
            "Heat the oil in a large skillet over medium-high. Cook the beef 5-6 minutes, breaking it up, until browned. Spoon off any fat.",
            "Add the onion, bell pepper and zucchini and cook 5 minutes until softened. Add the garlic, cumin, chili powder, oregano and salt and cook 1 minute more until fragrant.",
            "Stir in the beans and 1/2 cup of the enchilada sauce and simmer 2 minutes. Take the pan off the heat and stir in 1 cup of the cheese.",
            "Spread 1/2 cup of the sauce over the bottom of a 9x13 baking dish. Fill each tortilla with a heaping 1/2 cup of filling, roll it up and lay it seam-side down in the dish.",
            "Pour the rest of the sauce over, making sure the ends of the tortillas are covered, and top with the remaining 1 cup of cheese.",
            "Cover with foil and bake 15 minutes, then uncover and bake 10 minutes more until bubbling at the edges.",
            "Rest 5 minutes. Serve topped with sour cream, olives and scallions.",
        ),
    ),
]
