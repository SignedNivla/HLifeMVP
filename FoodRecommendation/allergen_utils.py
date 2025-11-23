# FoodRecommendation/allergen_utils.py
import re
import logging
from typing import List, Iterable, Tuple
from django.db import transaction
from django.db.models import Prefetch

from .models import Allergen, Recipe, RecipeAllergen, RecipeIngredient, InstructionStep

logger = logging.getLogger(__name__)

COMMON_ALLERGENS = [
    {"slug": "peanut", "name": "Peanut", "synonyms": ["peanut", "peanuts", "kacang tanah", "groundnut"]},
    {"slug": "milk", "name": "Milk / Dairy", "synonyms": ["milk", "susu", "butter", "keju", "cream", "whey", "casein"]},
    {"slug": "egg", "name": "Egg", "synonyms": ["egg", "telur"]},
    {"slug": "soy", "name": "Soy", "synonyms": ["soy", "kedelai", "kecap", "tofu"]},
    {"slug": "tree-nuts", "name": "Tree nuts", "synonyms": ["almond", "kacang almond", "walnut", "cashew", "kacang mete", "pistachio"]},
    {"slug": "fish", "name": "Fish", "synonyms": ["fish", "ikan", "tuna", "salmon", "cod"]},
    {"slug": "shellfish", "name": "Shellfish", "synonyms": ["shrimp", "udang", "kepiting", "crab", "lobster", "kerang"]},
    {"slug": "gluten", "name": "Gluten / Wheat", "synonyms": ["wheat", "tepung terigu", "gluten", "barley", "rye"]},
    {"slug": "sesame", "name": "Sesame", "synonyms": ["sesame", "wijen", "tahini"]},
]


def _build_pattern_from_synonyms(synonyms: Iterable[str]) -> str:
    """Create a word-boundary regex from synonyms, safe-escaped."""
    syns = [s for s in (synonyms or []) if s]
    if not syns:
        return r"$^"  # matches nothing
    return r"\b(" + "|".join(re.escape(s) for s in syns) + r")\b"


def ensure_allergens_exist() -> None:
    """
    Ensure the common allergens exist in DB and set their pattern if missing.
    Safe to call repeatedly.
    """
    for a in COMMON_ALLERGENS:
        obj, created = Allergen.objects.get_or_create(
            slug=a["slug"],
            defaults={"name": a["name"], "synonyms": a["synonyms"]},
        )
        # update name/synonyms if created false but missing data
        changed = False
        if not obj.synonyms and a.get("synonyms"):
            obj.synonyms = a["synonyms"]
            changed = True
        if not obj.name and a.get("name"):
            obj.name = a["name"]
            changed = True
        if not obj.pattern:
            obj.pattern = _build_pattern_from_synonyms(obj.synonyms or a["synonyms"])
            changed = True
        if changed:
            obj.save()


@transaction.atomic
def infer_and_save_recipe_allergens(recipe: Recipe, overwrite: bool = True) -> List[RecipeAllergen]:
    """
    Infer allergens for a recipe using:
     1) Ingredient-level declared allergens
     2) Heuristic string matching on ingredient names/original text, summary, and steps
     3) 'may contain' / 'processed in' heuristics (lower confidence)

    Returns list of RecipeAllergen instances for the recipe (fresh queryset).
    """
    ensure_allergens_exist()

    if overwrite:
        # Keep manual entries; remove others
        RecipeAllergen.objects.filter(recipe=recipe).exclude(source="manual").delete()

    # Prefetch ingredients + their allergens to avoid N+1
    recipe = (
        Recipe.objects
        .filter(pk=recipe.pk)
        .prefetch_related(
            Prefetch(
                "recipe_ingredients",
                queryset=RecipeIngredient.objects.select_related("ingredient").prefetch_related("ingredient__allergens")
            ),
            Prefetch("steps", queryset=InstructionStep.objects.all())
        )
    ).first()

    if not recipe:
        return []

    allergens = list(Allergen.objects.all())

    created_items: List[RecipeAllergen] = []

    # 1) mapping from ingredient.allergens
    for ri in recipe.recipe_ingredients.all():
        ing = ri.ingredient
        if not ing:
            continue
        for a in ing.allergens.all():
            ra, created = RecipeAllergen.objects.get_or_create(
                recipe=recipe,
                allergen=a,
                defaults={
                    "source": "ingredient",
                    "details": {"ingredient_id": ing.id, "ingredient_name": ing.name},
                    "confidence": 1.0,
                },
            )
            if created:
                created_items.append(ra)

    # 2) heuristic: search strings on a set of text sources
    texts: List[Tuple[str, int, str]] = []
    for ri in recipe.recipe_ingredients.all():
        if ri.original:
            texts.append(("ingredient_original", ri.id, ri.original))
        if ri.ingredient and ri.ingredient.name:
            texts.append(("ingredient_name", ri.ingredient.id, ri.ingredient.name))
    if recipe.summary:
        texts.append(("summary", None, recipe.summary))
    for step in recipe.steps.all():
        texts.append(("step", step.id, step.step or ""))

    # We'll pre-compile allergen patterns (use existing pattern if present)
    allergen_patterns = []
    for a in allergens:
        pattern_text = a.pattern or _build_pattern_from_synonyms(a.synonyms or [])
        try:
            pattern = re.compile(pattern_text, flags=re.IGNORECASE)
        except re.error:
            # fallback to safe pattern
            pattern = re.compile(_build_pattern_from_synonyms(a.synonyms or []), flags=re.IGNORECASE)
        allergen_patterns.append((a, pattern))

    for kind, obj_id, text in texts:
        if not text:
            continue
        low_text = text  # regex already case-insensitive; no need to lower
        for a, pat in allergen_patterns:
            if pat.search(low_text):
                ra, created = RecipeAllergen.objects.get_or_create(
                    recipe=recipe,
                    allergen=a,
                    defaults={
                        "source": "heuristic",
                        "details": {"kind": kind, "obj_id": obj_id, "matched_text": text[:200]},
                        "confidence": 0.6,
                    },
                )
                if created:
                    created_items.append(ra)

    # 3) "may contain" patterns -> lower confidence
    may_contain_pat = re.compile(
        r"(may contain|may contain traces of|processed in a facility|shared equipment with)\s+(.+)",
        flags=re.IGNORECASE,
    )
    for kind, obj_id, text in texts:
        if not text:
            continue
        m = may_contain_pat.search(text)
        if not m:
            continue
        rest = m.group(2)
        for a, pat in allergen_patterns:
            if pat.search(rest):
                ra, created = RecipeAllergen.objects.get_or_create(
                    recipe=recipe,
                    allergen=a,
                    defaults={
                        "source": "heuristic",
                        "details": {"kind": kind, "obj_id": obj_id, "matched_text": m.group(0)},
                        "confidence": 0.3,
                    },
                )
                if created:
                    created_items.append(ra)

    logger.debug("Inferred %d new recipe allergens for recipe %s", len(created_items), recipe.pk)
    # return the up-to-date related queryset as list
    return list(RecipeAllergen.objects.select_related("allergen").filter(recipe=recipe))