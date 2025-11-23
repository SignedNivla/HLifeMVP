# FoodRecommendation/utils.py
import os
import logging
from typing import Dict, Any, Optional, List
import requests
from django.db import transaction

from .models import Recipe, Ingredient, RecipeIngredient, InstructionStep, Nutrient

logger = logging.getLogger(__name__)

SPOON_BASE = "https://api.spoonacular.com"


def _normalize_ingredient_name(ing: Dict[str, Any]) -> str:
    """
    Determine the best available name for an ingredient payload from Spoonacular.
    """
    return (
        ing.get("name")
        or ing.get("nameClean")
        or ing.get("originalName")
        or ing.get("original")
        or ""
    ).strip()


@transaction.atomic
def save_spoonacular_recipe(data: Dict[str, Any]) -> Recipe:
    """
    Save or update recipe and related entities from Spoonacular recipe information.

    Behavior notes:
    - Replaces recipe-specific RecipeIngredient / Nutrient / InstructionStep rows for the recipe.
    - Keeps the canonical Ingredient rows (create-if-missing).
    - Uses transactions to keep DB consistent.
    """
    spoon_id = data["id"]

    recipe, created = Recipe.objects.update_or_create(
        spoonacular_id=spoon_id,
        defaults={
            "title": data.get("title"),
            "source_url": data.get("sourceUrl"),
            "image": data.get("image"),
            "servings": data.get("servings"),
            "ready_in_minutes": data.get("readyInMinutes"),
            "summary": data.get("summary"),
            "spoonacular_score": data.get("spoonacularScore"),
            "health_score": data.get("healthScore"),
            "price_per_serving": data.get("pricePerServing"),
            "cuisines": data.get("cuisines"),
            "dish_types": data.get("dishTypes"),
            "diets": data.get("diets"),
            "raw": data,
        },
    )

    # -- Ingredients & RecipeIngredient --
    # Delete existing recipe-specific entries (we will recreate).
    RecipeIngredient.objects.filter(recipe=recipe).delete()

    # Create or get Ingredient objects first (minimize DB hits using get_or_create by spoonacular_id if present)
    ingredients_payload = data.get("extendedIngredients", []) or []
    created_ingredients: List[Ingredient] = []
    for ing in ingredients_payload:
        name = _normalize_ingredient_name(ing)
        spoon_ing_id = ing.get("id")
        # prefer lookup by spoonacular_id when available to avoid dupes
        lookup = {}
        if spoon_ing_id:
            lookup["spoonacular_id"] = spoon_ing_id
        else:
            lookup["name"] = name

        defaults = {
            "name": name,
            "name_clean": ing.get("nameClean"),
            "aisle": ing.get("aisle"),
            "image": ing.get("image"),
        }
        ingredient_obj, _ = Ingredient.objects.get_or_create(**lookup, defaults=defaults)
        created_ingredients.append(ingredient_obj)

        RecipeIngredient.objects.create(
            recipe=recipe,
            ingredient=ingredient_obj,
            original=ing.get("originalString") or ing.get("original"),
            amount=ing.get("amount"),
            unit=ing.get("unit"),
            meta=ing.get("meta") or ing.get("metaInformation"),
            measures=ing.get("measures"),
            spoonacular_ingredient_id=spoon_ing_id,
        )

    # -- Nutrients --
    Nutrient.objects.filter(recipe=recipe).delete()
    nutrients = (data.get("nutrition") or {}).get("nutrients") or []
    nutrient_objs = []
    for n in nutrients:
        # skip malformed entries
        if not n.get("name"):
            continue
        nutrient_objs.append(
            Nutrient(recipe=recipe, name=n.get("name"), amount=n.get("amount") or 0.0, unit=n.get("unit") or "")
        )
    if nutrient_objs:
        Nutrient.objects.bulk_create(nutrient_objs)

    # -- Instructions / Steps --
    InstructionStep.objects.filter(recipe=recipe).delete()
    steps_to_create = []
    analyzed = data.get("analyzedInstructions") or []
    for ins in analyzed:
        for step in ins.get("steps", []) or []:
            steps_to_create.append(
                InstructionStep(
                    recipe=recipe,
                    number=step.get("number") or 0,
                    step=step.get("step") or "",
                    ingredients_text=[i.get("name") for i in (step.get("ingredients") or [])],
                    equipments_text=[e.get("name") for e in (step.get("equipment") or [])],
                )
            )
    if steps_to_create:
        InstructionStep.objects.bulk_create(steps_to_create)

    logger.info("Saved recipe %s (created=%s)", spoon_id, created)
    return recipe


def fetch_spoonacular_recipe(recipe_id: int, include_nutrition: bool = True, timeout: int = 20) -> dict:
    """
    Fetch recipe info from Spoonacular API. Raises on HTTP error.
    """
    key = os.getenv("SPOONACULAR_KEY")
    if not key:
        raise RuntimeError("Set SPOONACULAR_KEY env var")
    url = f"{SPOON_BASE}/recipes/{recipe_id}/information"
    params = {"apiKey": key, "includeNutrition": "true" if include_nutrition else "false"}
    r = requests.get(url, params=params, timeout=timeout)
    r.raise_for_status()
    return r.json()
