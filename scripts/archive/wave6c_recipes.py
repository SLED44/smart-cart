"""
wave6c_recipes.py — Wave 6 part C (2026-12-13): more slow-cooker meals (7)
outside Mexican/Italian, steered by what has rated well without repeating
it:

  Butter Chicken (5)      -> Turkey Keema with Peas (Indian, naan on the side)
  Beef & Broccoli (4)     -> Honey-Garlic Chicken & Broccoli (takeout-style Chinese)
  Pho (favourite)         -> Bò Kho, Vietnamese beef stew with a baguette
  Thai Satay (4, "needed more soy, more veg") -> Thai Peanut Chicken, soy-forward, veg in the pot
  Teriyaki/Miso Salmon (4)-> Japanese Pork Curry (mild boxed roux)
  BBQ Pulled Chicken (4)  -> Chicken & Dumplings (American comfort)
  Korean, nothing slow-cooked yet -> Korean Braised Beef (galbi-jjim style, no gochujang)

Avoided on purpose: Moroccan (tagine 2 stars), lamb, tofu, anything spicy.
Before this wave the library had 10 usable slow-cooker recipes, and
wave6a/6b add 10 more (5 Mexican, 5 Italian).

How 6a-6c were applied (2026-12-13): the session had no SUPABASE_SERVICE_KEY,
so instead of apply_wave.py each recipe was validated with the paste-recipe
validator, built into its stored form with library._merge(None, r, id)
(same record library.save writes for a new id) and merged into kv
recipe_library with one jsonb `||` UPDATE through the Supabase SQL
connector. That update was guarded so it could only add new ids, never
overwrite. A copy of the library from before the write was saved first as
kv `recipe_library_backup_20261213_wave6`.

Apply (with a service key): PYTHONPATH=. python3 scripts/archive/apply_wave.py scripts/archive/wave6c_recipes.py [--apply]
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
        "gen_sc_japanese_pork_curry", "Slow-Cooker Japanese Pork Curry", "japanese", "pork", ["rice"],
        ["slow_cooker"], 20, 480, 6,
        [
            _i("pork shoulder", 2.5, "lb", "Meat", "Curry", "2.5 lb boneless pork shoulder, cut into 1.5-inch cubes"),
            _i("yellow onion", 2, "count", "Produce", "Curry", "2 yellow onions, cut into wedges"),
            _i("carrots", 3, "count", "Produce", "Curry", "3 carrots, cut into chunks"),
            _i("Yukon gold potatoes", 1.5, "lb", "Produce", "Curry", "1.5 lb Yukon gold potatoes, cut into 1.5-inch chunks"),
            _i("garlic", 3, "clove", "Produce", "Curry", "3 garlic cloves, minced"),
            _i("fresh ginger", 1, "tbsp", "Produce", "Curry", "1 tbsp grated fresh ginger"),
            _i("apple", 1, "count", "Produce", "Curry", "1 apple, peeled and grated (the Japanese home-cook trick for a rounder, sweeter curry)"),
            _i("low-sodium chicken broth", 4, "cup", "Canned and Jarred", "Curry", "4 cups low-sodium chicken broth"),
            _i("Japanese curry roux, mild (7.8 oz)", 1, "box", "Ethnic Foods", "Curry", "1 (7.8-oz) box Japanese curry roux, MILD (S&B Golden Curry or similar)"),
            _i("soy sauce", 1, "tbsp", "Ethnic Foods", "Curry", "1 tbsp soy sauce"),
            _i("frozen peas", 1, "cup", "Frozen", "Curry", "1 cup frozen peas"),
            _i("jasmine rice", 2, "cup", "Pasta and Rice", "For serving", "2 cups jasmine or short-grain rice (uncooked)"),
            _i("scallions", 1, "bunch", "Produce", "For serving", "1 bunch scallions, sliced"),
        ],
        _s(
            "Put the potatoes and carrots in the bottom of the slow cooker, then the onions, pork, garlic, ginger and grated apple.",
            "Pour in the broth. No salt: the curry roux brings plenty.",
            "Cover and cook on LOW 7-8 hours (or HIGH 4-5) until the pork is fork-tender.",
            "Ladle about 1 cup of the hot liquid into a bowl. Break the roux blocks into it and whisk until completely smooth, then stir it back into the cooker. Lumps of roux don't dissolve once they're in the pot.",
            "Add the soy sauce and peas and cook uncovered on HIGH 20-30 minutes, stirring once or twice, until thick and glossy.",
            "Cook the rice.",
            "Serve the curry over rice with scallions on top.",
        ),
    ),
    _recipe(
        "gen_sc_korean_braised_beef", "Slow-Cooker Korean Braised Beef (Galbi-jjim Style)", "korean", "beef", ["rice"],
        ["slow_cooker", "skillet", "stovetop"], 20, 480, 6,
        [
            _i("beef chuck roast", 3, "lb", "Meat", "Beef", "3 lb boneless beef chuck roast, cut into 2-inch chunks"),
            _i("low-sodium soy sauce", 0.5, "cup", "Ethnic Foods", "Braising sauce", "1/2 cup low-sodium soy sauce"),
            _i("brown sugar", 0.25, "cup", "Baking", "Braising sauce", "1/4 cup packed brown sugar"),
            _i("Asian pear", 1, "count", "Produce", "Braising sauce", "1 Asian pear (or Bosc pear), peeled and grated"),
            _i("garlic", 6, "clove", "Produce", "Braising sauce", "6 garlic cloves, minced, divided"),
            _i("fresh ginger", 1, "tbsp", "Produce", "Braising sauce", "1 tbsp grated fresh ginger"),
            _i("toasted sesame oil", 1, "tbsp", "Ethnic Foods", "Braising sauce", "1 tbsp toasted sesame oil, divided"),
            _i("rice vinegar", 1, "tbsp", "Ethnic Foods", "Braising sauce", "1 tbsp rice vinegar"),
            _i("low-sodium beef broth", 1, "cup", "Canned and Jarred", "Braising sauce", "1 cup low-sodium beef broth"),
            _i("carrots", 4, "count", "Produce", "Vegetables", "4 carrots, cut into 2-inch chunks"),
            _i("cremini mushrooms", 8, "oz", "Produce", "Vegetables", "8 oz cremini mushrooms, halved"),
            _i("cornstarch", 2, "tbsp", "Baking", "Vegetables", "2 tbsp cornstarch"),
            _i("baby bok choy", 1, "lb", "Produce", "Bok choy", "1 lb baby bok choy, sliced crosswise into 1-inch pieces"),
            _i("vegetable oil", 1, "tbsp", "Oil, Vinegar, Salad Dressing", "Bok choy", "1 tbsp vegetable oil"),
            _i("jasmine rice", 2, "cup", "Pasta and Rice", "For serving", "2 cups short-grain or jasmine rice (uncooked)"),
            _i("scallions", 1, "bunch", "Produce", "For serving", "1 bunch scallions, sliced"),
            _i("sesame seeds", 1, "tbsp", "Ethnic Foods", "For serving", "1 tbsp sesame seeds"),
        ],
        _s(
            "Whisk the soy sauce, brown sugar, grated pear, 4 cloves of garlic, the ginger, 2 tsp sesame oil, rice vinegar and broth together.",
            "Put the carrots in the bottom of the slow cooker, add the beef and pour the sauce over. Turn the beef to coat.",
            "Cover and cook on LOW 8 hours until the beef is very tender. Add the mushrooms for the last hour.",
            "Whisk the cornstarch with 3 tbsp cold water. Stir it into the cooker and cook uncovered on HIGH 15 minutes until the sauce is glossy and coats the beef.",
            "Cook the rice.",
            "Bok choy: heat the oil in a skillet over medium-high, add the last 2 cloves of garlic for 30 seconds, then the sliced bok choy with a pinch of salt. Stir-fry 3-4 minutes until the stems are crisp-tender, then drizzle with the last 1 tsp sesame oil.",
            "Serve the beef and vegetables over rice with plenty of sauce, scallions and sesame seeds, with the bok choy alongside.",
        ),
    ),
    _recipe(
        "gen_sc_honey_garlic_chicken", "Slow-Cooker Honey-Garlic Chicken & Broccoli", "chinese", "chicken", ["rice"],
        ["slow_cooker"], 10, 300, 4,
        [
            _i("boneless skinless chicken thighs", 2.5, "lb", "Meat", "Chicken", "2.5 lb boneless skinless chicken thighs"),
            _i("low-sodium soy sauce", 0.33, "cup", "Ethnic Foods", "Sauce", "1/3 cup low-sodium soy sauce"),
            _i("honey", 0.33, "cup", "Nut butters, Jams, and Honey", "Sauce", "1/3 cup honey"),
            _i("ketchup", 2, "tbsp", "Condiments", "Sauce", "2 tbsp ketchup"),
            _i("garlic", 6, "clove", "Produce", "Sauce", "6 garlic cloves, minced"),
            _i("fresh ginger", 1, "tbsp", "Produce", "Sauce", "1 tbsp grated fresh ginger"),
            _i("rice vinegar", 1, "tbsp", "Ethnic Foods", "Sauce", "1 tbsp rice vinegar"),
            _i("toasted sesame oil", 1, "tsp", "Ethnic Foods", "Sauce", "1 tsp toasted sesame oil"),
            _i("cornstarch", 2, "tbsp", "Baking", "Sauce", "2 tbsp cornstarch"),
            _i("broccoli florets", 1.5, "lb", "Produce", "Vegetables", "1.5 lb broccoli florets"),
            _i("carrots", 2, "count", "Produce", "Vegetables", "2 carrots, thinly sliced on an angle"),
            _i("jasmine rice", 1.5, "cup", "Pasta and Rice", "For serving", "1.5 cups jasmine rice (uncooked)"),
            _i("scallions", 1, "bunch", "Produce", "For serving", "1 bunch scallions, sliced"),
            _i("sesame seeds", 1, "tbsp", "Ethnic Foods", "For serving", "1 tbsp sesame seeds"),
        ],
        _s(
            "Whisk the soy sauce, honey, ketchup, garlic, ginger, rice vinegar and sesame oil together.",
            "Put the chicken and carrots in the slow cooker and pour the sauce over. Cover and cook on LOW 4-5 hours (or HIGH 2.5) until the chicken is tender.",
            "Lift the chicken out and cut or shred it into bite-size pieces.",
            "Whisk the cornstarch with 3 tbsp cold water and stir it into the sauce. Turn to HIGH.",
            "Add the broccoli, push it into the sauce, return the chicken, cover and cook 25-30 minutes until the broccoli is crisp-tender and the sauce is thick and sticky.",
            "Meanwhile cook the rice.",
            "Serve over rice with scallions and sesame seeds.",
        ),
    ),
    _recipe(
        "gen_sc_viet_bo_kho", "Slow-Cooker Vietnamese Beef Stew (Bò Kho) with Baguette", "vietnamese", "beef", ["bread"],
        ["slow_cooker", "skillet", "stovetop"], 20, 480, 6,
        [
            _i("beef chuck roast", 2.5, "lb", "Meat", "Stew", "2.5 lb boneless beef chuck roast, cut into 1.5-inch cubes"),
            _i("fish sauce", 2, "tbsp", "Ethnic Foods", "Stew", "2 tbsp fish sauce"),
            _i("brown sugar", 1, "tbsp", "Baking", "Stew", "1 tbsp brown sugar"),
            _i("Chinese five-spice powder", 1.5, "tsp", "Spices and Seasonings", "Stew", "1.5 tsp Chinese five-spice powder"),
            _i("paprika", 1, "tsp", "Spices and Seasonings", "Stew", "1 tsp sweet paprika (for colour)"),
            _i("lemongrass", 2, "stalk", "Produce", "Stew", "2 lemongrass stalks, cut into 3-inch lengths and bashed with a knife handle"),
            _i("yellow onion", 1, "count", "Produce", "Stew", "1 yellow onion, diced"),
            _i("garlic", 5, "clove", "Produce", "Stew", "5 garlic cloves, minced"),
            _i("fresh ginger", 1, "tbsp", "Produce", "Stew", "1 tbsp grated fresh ginger"),
            _i("tomato paste", 3, "tbsp", "Canned and Jarred", "Stew", "3 tbsp tomato paste"),
            _i("vegetable oil", 1, "tbsp", "Oil, Vinegar, Salad Dressing", "Stew", "1 tbsp vegetable oil"),
            _i("star anise", 2, "count", "Spices and Seasonings", "Stew", "2 whole star anise"),
            _i("low-sodium beef broth", 4, "cup", "Canned and Jarred", "Stew", "4 cups low-sodium beef broth"),
            _i("carrots", 5, "count", "Produce", "Stew", "5 carrots, cut into 2-inch chunks"),
            _i("baguettes", 2, "loaf", "Bakery", "For serving", "2 baguettes, warmed and torn"),
            _i("fresh cilantro", 0.5, "cup", "Produce", "For serving", "1/2 cup cilantro (Thai basil too, if you find it)"),
            _i("limes", 2, "count", "Produce", "For serving", "2 limes, in wedges"),
        ],
        _s(
            "Toss the beef with the fish sauce, brown sugar, five-spice and paprika and let it sit while you prep the rest (up to overnight in the fridge).",
            "Heat the oil in a skillet over medium. Cook the onion 4 minutes, add the garlic, ginger and lemongrass for 1 minute, then stir in the tomato paste for 1 minute until it darkens. This step gives the stew its depth, so don't skip it.",
            "Put the carrots in the bottom of the slow cooker, add the beef and its marinade, scrape in the onion mixture, and add the star anise and broth.",
            "Cover and cook on LOW 8 hours until the beef is very tender.",
            "Fish out the lemongrass and star anise and skim any fat. Taste: it should be savoury and warmly spiced. Add a splash of fish sauce if it needs salt.",
            "Serve in bowls with cilantro and lime, and warm baguette for dunking. It's also good over rice noodles.",
        ),
    ),
    _recipe(
        "gen_sc_thai_peanut_chicken", "Slow-Cooker Thai Peanut Chicken with Vegetables", "thai", "chicken", ["rice"],
        ["slow_cooker"], 15, 300, 4,
        [
            _i("boneless skinless chicken thighs", 2.5, "lb", "Meat", "Chicken", "2.5 lb boneless skinless chicken thighs"),
            _i("creamy peanut butter", 0.5, "cup", "Nut butters, Jams, and Honey", "Peanut sauce", "1/2 cup creamy peanut butter"),
            _i("coconut milk (13.5 oz)", 1, "can", "Ethnic Foods", "Peanut sauce", "1 (13.5-oz) can coconut milk"),
            _i("low-sodium soy sauce", 0.33, "cup", "Ethnic Foods", "Peanut sauce", "1/3 cup low-sodium soy sauce"),
            _i("brown sugar", 1, "tbsp", "Baking", "Peanut sauce", "1 tbsp brown sugar"),
            _i("limes", 3, "count", "Produce", "Peanut sauce", "3 limes (2 juiced, 1 in wedges)"),
            _i("garlic", 4, "clove", "Produce", "Peanut sauce", "4 garlic cloves, minced"),
            _i("fresh ginger", 1, "tbsp", "Produce", "Peanut sauce", "1 tbsp grated fresh ginger"),
            _i("red bell peppers", 2, "count", "Produce", "Vegetables", "2 red bell peppers, cut into strips"),
            _i("carrots", 2, "count", "Produce", "Vegetables", "2 carrots, sliced"),
            _i("broccoli florets", 12, "oz", "Produce", "Vegetables", "12 oz broccoli florets"),
            _i("jasmine rice", 1.5, "cup", "Pasta and Rice", "For serving", "1.5 cups jasmine rice (uncooked)"),
            _i("roasted peanuts", 0.33, "cup", "Nuts", "For serving", "1/3 cup roasted peanuts, chopped"),
            _i("fresh cilantro", 0.25, "cup", "Produce", "For serving", "1/4 cup chopped cilantro"),
        ],
        _s(
            "Whisk the peanut butter, coconut milk, soy sauce, brown sugar, the juice of 2 limes, the garlic and the ginger until smooth.",
            "Put the carrots and bell peppers in the slow cooker, lay the chicken on top and pour the sauce over.",
            "Cover and cook on LOW 4-5 hours (or HIGH 2.5) until the chicken is tender.",
            "Lift out the chicken, cut into bite-size pieces and return it. Add the broccoli, cover and cook on HIGH 25-30 minutes until crisp-tender.",
            "Taste the sauce. This recipe is deliberately heavier on soy than the satay was: add another splash of soy or lime if it tastes flat. If it's thin, cook uncovered 10 minutes.",
            "Cook the rice and serve the chicken and vegetables over it, topped with peanuts and cilantro, with lime wedges.",
        ),
    ),
    _recipe(
        "gen_sc_chicken_dumplings", "Slow-Cooker Chicken & Dumplings", "american", "chicken", ["bread"],
        ["slow_cooker"], 15, 420, 6,
        [
            _i("boneless skinless chicken thighs", 2, "lb", "Meat", "Stew", "2 lb boneless skinless chicken thighs"),
            _i("yellow onion", 1, "count", "Produce", "Stew", "1 yellow onion, diced"),
            _i("carrots", 3, "count", "Produce", "Stew", "3 carrots, sliced"),
            _i("celery", 3, "stalk", "Produce", "Stew", "3 celery stalks, sliced"),
            _i("garlic", 3, "clove", "Produce", "Stew", "3 garlic cloves, minced"),
            _i("low-sodium chicken broth", 4, "cup", "Canned and Jarred", "Stew", "4 cups low-sodium chicken broth"),
            _i("condensed cream of chicken soup (10.5 oz)", 1, "can", "Canned and Jarred", "Stew", "1 (10.5-oz) can condensed cream of chicken soup"),
            _i("dried thyme", 1, "tsp", "Spices and Seasonings", "Stew", "1 tsp dried thyme"),
            _i("bay leaves", 1, "count", "Spices and Seasonings", "Stew", "1 bay leaf"),
            _i("black pepper", 0.75, "tsp", "Spices and Seasonings", "Stew", "3/4 tsp black pepper"),
            _i("kosher salt", 0.5, "tsp", "Spices and Seasonings", "Stew", "1/2 tsp kosher salt"),
            _i("frozen peas", 1, "cup", "Frozen", "Dumplings", "1 cup frozen peas"),
            _i("refrigerated biscuit dough (16.3 oz)", 1, "package", "Refrigerated", "Dumplings", "1 (16.3-oz) tube refrigerated biscuits (8 large)"),
            _i("lemons", 1, "count", "Produce", "Dumplings", "1 lemon, juiced"),
            _i("fresh parsley", 0.25, "cup", "Produce", "Dumplings", "1/4 cup chopped parsley"),
        ],
        _s(
            "Put the onion, carrots, celery and garlic in the slow cooker and lay the chicken on top.",
            "Whisk the broth and cream of chicken soup together with the thyme, pepper and salt, pour it over and add the bay leaf.",
            "Cover and cook on LOW 6 hours (or HIGH 3-4) until the chicken shreds easily.",
            "Take out the bay leaf, shred the chicken with two forks right in the pot and stir in the peas. Turn to HIGH.",
            "Cut each biscuit into quarters and drop the pieces over the top in a single layer. Lay a clean dish towel under the lid to catch condensation, cover and cook 45-60 minutes, until a dumpling split open is fluffy all the way through with no raw dough.",
            "Squeeze the lemon over the top. It's what keeps this from tasting flat. Scatter parsley and serve in bowls.",
        ),
    ),
    _recipe(
        "gen_sc_turkey_keema", "Slow-Cooker Turkey Keema with Peas & Naan", "indian", "turkey", ["rice"],
        ["slow_cooker", "skillet", "stovetop"], 20, 330, 6,
        [
            _i("ground turkey", 2, "lb", "Meat", "Keema", "2 lb ground turkey"),
            _i("vegetable oil", 1, "tbsp", "Oil, Vinegar, Salad Dressing", "Keema", "1 tbsp vegetable oil"),
            _i("yellow onion", 2, "count", "Produce", "Keema", "2 yellow onions, finely diced"),
            _i("garlic", 5, "clove", "Produce", "Keema", "5 garlic cloves, minced"),
            _i("fresh ginger", 1, "tbsp", "Produce", "Keema", "1 tbsp grated fresh ginger"),
            _i("garam masala", 2, "tsp", "Spices and Seasonings", "Keema", "2 tsp garam masala"),
            _i("ground cumin", 2, "tsp", "Spices and Seasonings", "Keema", "2 tsp ground cumin"),
            _i("ground coriander", 2, "tsp", "Spices and Seasonings", "Keema", "2 tsp ground coriander"),
            _i("ground turmeric", 1, "tsp", "Spices and Seasonings", "Keema", "1 tsp ground turmeric"),
            _i("kosher salt", 1.5, "tsp", "Spices and Seasonings", "Keema", "1.5 tsp kosher salt"),
            _i("crushed tomatoes (15 oz)", 1, "can", "Canned and Jarred", "Keema", "1 (15-oz) can crushed tomatoes"),
            _i("carrots", 2, "count", "Produce", "Keema", "2 carrots, finely diced"),
            _i("frozen peas", 2, "cup", "Frozen", "Finish", "2 cups frozen peas"),
            _i("plain whole-milk yogurt", 0.5, "cup", "Dairy", "Finish", "1/2 cup plain whole-milk yogurt, plus more to serve"),
            _i("fresh cilantro", 0.25, "cup", "Produce", "Finish", "1/4 cup chopped cilantro"),
            _i("basmati rice", 1.5, "cup", "Pasta and Rice", "For serving", "1.5 cups basmati rice (uncooked)"),
            _i("naan", 4, "count", "Bakery", "For serving", "4 pieces naan, warmed"),
        ],
        _s(
            "Heat the oil in a large skillet over medium-high and brown the turkey 7-8 minutes, breaking it into small crumbles. Browning it first keeps it from clumping in the slow cooker.",
            "Add the onions for 5 minutes, then the garlic, ginger, garam masala, cumin, coriander, turmeric and salt for 1 minute until fragrant.",
            "Scrape it all into the slow cooker with the crushed tomatoes and carrots and stir well.",
            "Cover and cook on LOW 5 hours (or HIGH 3).",
            "Stir in the peas, cover and cook 15 minutes on HIGH. Turn off the heat and stir in the yogurt (with the heat off, so it doesn't split).",
            "Cook the rice and warm the naan.",
            "Serve the keema over rice with cilantro, extra yogurt and naan on the side for scooping.",
        ),
    ),
]
