from django.contrib import admin
from .models import Allergen,EatHistory,HealthCondition,Ingredient,InstructionStep,Nutrient,Recipe,RecipeAllergen,RecipeIngredient,UserProfile

admin.site.register(Allergen)
admin.site.register(EatHistory)
admin.site.register(HealthCondition)
admin.site.register(Ingredient)
admin.site.register(InstructionStep)
admin.site.register(Nutrient)
admin.site.register(Recipe)
admin.site.register(RecipeAllergen)
admin.site.register(RecipeIngredient)
admin.site.register(UserProfile)

# Register your models here.
