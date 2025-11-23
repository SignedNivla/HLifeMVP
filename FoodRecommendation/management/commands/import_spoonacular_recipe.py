import os
import requests
from django.core.management.base import BaseCommand, CommandError
from FoodRecommendation.utils import fetch_spoonacular_recipe, save_spoonacular_recipe
from FoodRecommendation.allergen_utils import infer_and_save_recipe_allergens

class Command(BaseCommand):
    help = "Import a Spoonacular recipe by ID and run allergen inference. Usage: python manage.py import_spoonacular_recipe <id>"

    def add_arguments(self, parser):
        parser.add_argument('recipe_id', type=int)

    def handle(self, *args, **options):
        recipe_id = options['recipe_id']
        data = fetch_spoonacular_recipe(recipe_id, include_nutrition=True)
        recipe = save_spoonacular_recipe(data)
        infer_and_save_recipe_allergens(recipe)
        self.stdout.write(self.style.SUCCESS(f"Imported recipe {recipe.title} ({recipe.spoonacular_id})"))
