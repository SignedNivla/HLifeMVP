# foodrecommendation/management/commands/import_new_from_spoonacular.py
import os
import time
import requests
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.db import transaction
from django.db.utils import IntegrityError

from FoodRecommendation.models import Recipe
from FoodRecommendation.utils import save_spoonacular_recipe, fetch_spoonacular_recipe
from FoodRecommendation.allergen_utils import infer_and_save_recipe_allergens

SPOON_BASE = "https://api.spoonacular.com"


class Command(BaseCommand):
    help = (
        "Import new recipes from Spoonacular by search query or random. "
        "Will skip recipes already present in DB (by spoonacular_id) unless --force is used."
    )

    def add_arguments(self, parser):
        parser.add_argument("--query", type=str, help="Search query (e.g. 'indonesian', 'chicken'). If omitted, will fetch random recipes.")
        parser.add_argument("--number", type=int, default=20, help="Target number of recipes to IMPORT (new ones). Default 20.")
        parser.add_argument("--page-size", type=int, default=10, help="Number of recipes per Spoonacular search page (default 10).")
        parser.add_argument("--max-pages", type=int, default=10, help="Max pages to fetch (safety cap).")
        parser.add_argument("--delay", type=float, default=1.0, help="Delay (s) between Spoonacular requests to respect rate limits.")
        parser.add_argument("--force", action="store_true", help="If set, update existing recipes instead of skipping them.")
        parser.add_argument("--include-nutrition", action="store_true", help="Set includeNutrition=true when fetching recipe information.")
        parser.add_argument("--verbose", action="store_true", help="Verbose logging to stdout.")

    def handle(self, *args, **options):
        key = os.getenv("SPOONACULAR_KEY")
        if not key:
            raise CommandError("Set SPOONACULAR_KEY env var before running this command.")

        query = options.get("query")
        target_new = int(options.get("number") or 20)
        page_size = int(options.get("page_size") or 10)
        max_pages = int(options.get("max_pages") or 10)
        delay = float(options.get("delay") or 1.0)
        force = bool(options.get("force"))
        include_nutrition = bool(options.get("include_nutrition"))
        verbose = bool(options.get("verbose"))

        imported = 0
        examined = 0
        page = 0

        self.stdout.write(f"[{timezone.now()}] Start import_new_from_spoonacular (target new={target_new})")
        if query:
            self.stdout.write(f"Search query: {query}")

        try:
            if query:
                # Paginated complexSearch
                while imported < target_new and page < max_pages:
                    offset = page * page_size
                    params = {"apiKey": key, "query": query, "number": page_size, "offset": offset}
                    resp = requests.get(f"{SPOON_BASE}/recipes/complexSearch", params=params, timeout=30)
                    resp.raise_for_status()
                    data = resp.json()
                    results = data.get("results") or []
                    if not results:
                        if verbose: self.stdout.write("No more results from Spoonacular search.")
                        break

                    for item in results:
                        if imported >= target_new:
                            break
                        spoon_id = item.get("id")
                        examined += 1
                        # Check DB first
                        exists = Recipe.objects.filter(spoonacular_id=spoon_id).exists()
                        if exists and not force:
                            if verbose: self.stdout.write(f"Skip existing recipe {spoon_id}")
                            continue
                        # Fetch full recipe info and save
                        try:
                            if verbose: self.stdout.write(f"Fetching recipe {spoon_id} ...")
                            data = fetch_spoonacular_recipe(spoon_id, include_nutrition=include_nutrition)
                            recipe = save_spoonacular_recipe(data)  # uses update_or_create internally
                            infer_and_save_recipe_allergens(recipe)
                            imported += 1
                            if verbose: self.stdout.write(self.style.SUCCESS(f"Imported {spoon_id}: {recipe.title} (imported #{imported})"))
                        except Exception as e:
                            self.stderr.write(f"Failed fetching/saving {spoon_id}: {e}")
                        time.sleep(delay)
                    page += 1

            else:
                # No query -> fetch random-ish by using "random" endpoint (Spoonacular has /recipes/random)
                # Note: random endpoint supports number param up to some limit.
                while imported < target_new:
                    to_request = min(page_size, target_new - imported)
                    params = {"apiKey": key, "number": to_request}
                    resp = requests.get(f"{SPOON_BASE}/recipes/random", params=params, timeout=30)
                    resp.raise_for_status()
                    data = resp.json()
                    results = data.get("recipes") or []
                    if not results:
                        break
                    for item in results:
                        if imported >= target_new:
                            break
                        spoon_id = item.get("id")
                        examined += 1
                        exists = Recipe.objects.filter(spoonacular_id=spoon_id).exists()
                        if exists and not force:
                            if verbose: self.stdout.write(f"Skip existing recipe {spoon_id}")
                            continue
                        try:
                            if verbose: self.stdout.write(f"Saving random recipe {spoon_id} ...")
                            # For random endpoint we already have full recipe info (likely same shape)
                            recipe = save_spoonacular_recipe(item)
                            infer_and_save_recipe_allergens(recipe)
                            imported += 1
                            if verbose: self.stdout.write(self.style.SUCCESS(f"Imported random {spoon_id}: {recipe.title} (imported #{imported})"))
                        except Exception as e:
                            self.stderr.write(f"Failed saving random {spoon_id}: {e}")
                        time.sleep(delay)
        except requests.HTTPError as httpe:
            self.stderr.write(f"Spoonacular HTTP error: {httpe} - response: {getattr(httpe, 'response', None)}")
        except Exception as e:
            self.stderr.write(f"Unhandled error: {e}")

        self.stdout.write(self.style.SUCCESS(f"Done. Examined {examined} items, imported {imported} new recipe(s)."))

