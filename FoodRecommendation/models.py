from django.db import models
from django.contrib.auth.models import User

# Django >=4.0: models.JSONField available

class Allergen(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)
    synonyms = models.JSONField(default=list, blank=True)
    pattern = models.CharField(max_length=1000, blank=True, null=True)

    def __str__(self):
        return self.name


class HealthCondition(models.Model):
    """
    Simple catalog of health conditions to use in heuristics.
    Each condition can define nutrient keys that should be minimized or
    thresholded, e.g. {"Sodium": "high", "Sugar": "avoid"} etc.
    For prototype, we will map a few in code instead of storing details here.
    """
    slug = models.SlugField(max_length=100, unique=True)
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)

    def __str__(self):
        return self.name


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    allergens = models.ManyToManyField(Allergen, blank=True, related_name="users")
    health_conditions = models.ManyToManyField(HealthCondition, blank=True, related_name="users")
    liked_cuisines = models.JSONField(default=list, blank=True)   # e.g. ["Indonesian", "Italian"]
    liked_ingredients = models.JSONField(default=list, blank=True) # e.g. ["chicken","tofu"]
    # misc preferences
    preferred_servings = models.IntegerField(default=1)

    def __str__(self):
        return f"Profile {self.user.username}"


class Recipe(models.Model):
    spoonacular_id = models.BigIntegerField(unique=True, db_index=True)
    title = models.CharField(max_length=512)
    source_url = models.URLField(max_length=2000, blank=True, null=True)
    image = models.URLField(max_length=2000, blank=True, null=True)
    servings = models.IntegerField(blank=True, null=True)
    ready_in_minutes = models.IntegerField(blank=True, null=True)
    summary = models.TextField(blank=True, null=True)
    spoonacular_score = models.FloatField(blank=True, null=True)
    health_score = models.FloatField(blank=True, null=True)
    price_per_serving = models.FloatField(blank=True, null=True)
    cuisines = models.JSONField(blank=True, null=True)
    dish_types = models.JSONField(blank=True, null=True)
    diets = models.JSONField(blank=True, null=True)
    raw = models.JSONField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.title} ({self.spoonacular_id})"


class Ingredient(models.Model):
    spoonacular_id = models.BigIntegerField(blank=True, null=True, db_index=True)
    name = models.CharField(max_length=200, db_index=True)
    name_clean = models.CharField(max_length=200, blank=True, null=True)
    aisle = models.CharField(max_length=200, blank=True, null=True)
    image = models.CharField(max_length=512, blank=True, null=True)
    allergens = models.ManyToManyField(Allergen, blank=True, related_name="ingredients")

    def __str__(self):
        return self.name


class RecipeIngredient(models.Model):
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="recipe_ingredients")
    ingredient = models.ForeignKey(Ingredient, on_delete=models.SET_NULL, null=True, related_name="+")
    original = models.CharField(max_length=1000, blank=True, null=True)
    amount = models.FloatField(blank=True, null=True)
    unit = models.CharField(max_length=64, blank=True, null=True)
    meta = models.JSONField(blank=True, null=True)
    measures = models.JSONField(blank=True, null=True)
    spoonacular_ingredient_id = models.BigIntegerField(blank=True, null=True)

    def __str__(self):
        return self.original or (self.ingredient.name if self.ingredient else "unknown")


class InstructionStep(models.Model):
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="steps")
    number = models.IntegerField()
    step = models.TextField()
    ingredients_text = models.JSONField(blank=True, null=True)
    equipments_text = models.JSONField(blank=True, null=True)

    class Meta:
        ordering = ["recipe", "number"]

    def __str__(self):
        return f"{self.recipe.title} - step {self.number}"


class Nutrient(models.Model):
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="nutrients")
    name = models.CharField(max_length=200)
    amount = models.FloatField()
    unit = models.CharField(max_length=50)

    class Meta:
        unique_together = ("recipe", "name")

    def __str__(self):
        return f"{self.name}: {self.amount}{self.unit}"


class RecipeAllergen(models.Model):
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="recipe_allergens")
    allergen = models.ForeignKey(Allergen, on_delete=models.CASCADE)
    source = models.CharField(max_length=50, choices=(("ingredient","ingredient"),("heuristic","heuristic"),("manual","manual")))
    details = models.JSONField(blank=True, null=True)
    confidence = models.FloatField(default=1.0)

    class Meta:
        unique_together = ("recipe", "allergen", "source")

    def __str__(self):
        return f"{self.recipe} - {self.allergen.name} ({self.source})"


class EatHistory(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="eat_history")
    recipe = models.ForeignKey(Recipe, on_delete=models.SET_NULL, null=True)
    eaten_at = models.DateTimeField(auto_now_add=True)
    servings = models.IntegerField(default=1)
    nutrition_snapshot = models.JSONField(blank=True, null=True)  # store nutrients at time of eating
    calories = models.FloatField(blank=True, null=True)

    class Meta:
        ordering = ["-eaten_at"]

    def __str__(self):
        return f"{self.user.username} ate {self.recipe} at {self.eaten_at}"

class DailyRecommendation(models.Model):
    """
    Stores recommended recipes for a user for a specific date.
    Each row is one recommended recipe; grouped by (user, date) you have N recommendations.
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="daily_recommendations")
    recipe = models.ForeignKey("Recipe", on_delete=models.CASCADE)
    recommended_for_date = models.DateField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    seen = models.BooleanField(default=False)      # user opened/acknowledged
    eaten = models.BooleanField(default=False)     # user marked as eaten via UI
    eaten_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ("user", "recipe", "recommended_for_date")
        ordering = ["-recommended_for_date", "-created_at"]

    def __str__(self):
        return f"{self.user.username} -> {self.recipe.title} ({self.recommended_for_date})"