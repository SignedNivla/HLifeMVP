from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from .models import Recipe, EatHistory, RecipeAllergen, UserProfile
from .utils import fetch_spoonacular_recipe, save_spoonacular_recipe
from .allergen_utils import infer_and_save_recipe_allergens
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from .recommend import recommend_for_user
from django.http import JsonResponse
from django.db import transaction
from django.contrib.auth import login
from .forms import SignUpForm
from django.utils import timezone
import logging

def index(request):
    limit = 3
    if request.user.is_authenticated:
        recs = recommend_for_user(request.user, limit=limit, deterministic=True)
    else:
        recs = Recipe.objects.order_by("-created_at")[:limit]
    return render(request, "FoodRecommendation/recipe_list.html", {"recipes": recs})

logger = logging.getLogger(__name__)


def recipe_detail(request, spoonacular_id):
    # try to get from DB; if missing, fetch and persist
    try:
        recipe = Recipe.objects.prefetch_related("recipe_ingredients__ingredient", "steps", "nutrients", "recipe_allergens__allergen").get(spoonacular_id=spoonacular_id)
    except Recipe.DoesNotExist:
        try:
            data = fetch_spoonacular_recipe(spoonacular_id, include_nutrition=True)
            recipe = save_spoonacular_recipe(data)
            # infer allergens after recipe persisted
            infer_and_save_recipe_allergens(recipe)
            # reload with relateds to be consistent for the template
            recipe = Recipe.objects.prefetch_related("recipe_ingredients__ingredient", "steps", "nutrients", "recipe_allergens__allergen").get(pk=recipe.pk)
        except Exception as e:
            logger.exception("Failed to fetch/save recipe %s: %s", spoonacular_id, e)
            return render(request, "FoodRecommendation/error.html", {"message": f"Gagal mengambil resep: {e}"})
    return render(request, "FoodRecommendation/recipe_detail.html", {"recipe": recipe})


@login_required
def mark_eaten(request, spoonacular_id):
    recipe = get_object_or_404(Recipe.objects.prefetch_related("nutrients"), spoonacular_id=spoonacular_id)
    # create EatHistory with snapshot of nutrients
    nutrition = {n.name: {"amount": n.amount, "unit": n.unit} for n in recipe.nutrients.all()}
    calories = nutrition.get("Calories", {}).get("amount") or None
    try:
        servings = int(request.POST.get("servings", 1))
    except (TypeError, ValueError):
        servings = 1

    eh = EatHistory.objects.create(user=request.user, recipe=recipe, servings=servings, nutrition_snapshot=nutrition, calories=calories)
    return JsonResponse({"ok": True, "eaten_id": eh.id})


def signup(request):
    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            # assume Profile created by signal or form's save; make safe access
            profile = getattr(user, "profile", None)
            if profile:
                profile.allergens.set(form.cleaned_data.get("allergens", []))
                profile.health_conditions.set(form.cleaned_data.get("health_conditions", []))
                profile.save()
            login(request, user)
            return redirect("index")
    else:
        form = SignUpForm()
    return render(request, "registration/signup.html", {"form": form})

@login_required
def mark_eaten(request, spoonacular_id):
    recipe = get_object_or_404(Recipe, spoonacular_id=spoonacular_id)
    # create EatHistory with snapshot of nutrients
    nutrition = {n.name: {"amount": n.amount, "unit": n.unit} for n in recipe.nutrients.all()}
    calories = nutrition.get("Calories", {}).get("amount") or None
    servings = int(request.POST.get("servings", 1))
    eh = EatHistory.objects.create(user=request.user, recipe=recipe, servings=servings, nutrition_snapshot=nutrition, calories=calories)
    return JsonResponse({"ok": True, "eaten_id": eh.id})

@login_required
def my_history(request):
    """
    Show paginated eat history for the current user.
    Supports:
      - pagination via ?page=
      - export CSV via ?export=csv
    """
    qs = request.user.eat_history.select_related("recipe").order_by("-eaten_at")

    # optional date filters (YYYY-MM-DD)
    start = request.GET.get("start")
    end = request.GET.get("end")
    if start:
        try:
            start_date = timezone.datetime.fromisoformat(start).replace(tzinfo=timezone.get_current_timezone())
            qs = qs.filter(eaten_at__gte=start_date)
        except Exception:
            pass
    if end:
        try:
            end_date = timezone.datetime.fromisoformat(end).replace(tzinfo=timezone.get_current_timezone())
            qs = qs.filter(eaten_at__lte=end_date)
        except Exception:
            pass
    page = request.GET.get("page", 1)
    paginator = Paginator(qs, 15)  # 15 per page
    try:
        items = paginator.page(page)
    except PageNotAnInteger:
        items = paginator.page(1)
    except EmptyPage:
        items = paginator.page(paginator.num_pages)

    return render(request, "FoodRecommendation/history.html", {"items": items, "paginator": paginator})

@login_required
def profile_view(request):
    profile = getattr(request.user, "profile", None)
    if profile is None:
        # jaga-jaga kalau profil belum dibuat
        from .models import UserProfile
        profile = UserProfile.objects.create(user=request.user)
    if request.method == "POST":
        # update some preferences: likes & servings
        liked_cuisines = request.POST.get("liked_cuisines", "")
        liked_ingredients = request.POST.get("liked_ingredients", "")
        servings = request.POST.get("preferred_servings", profile.preferred_servings)

        # Normalize & filter input
        profile.liked_cuisines = [s.strip() for s in liked_cuisines.split(",") if s.strip()]
        profile.liked_ingredients = [s.strip() for s in liked_ingredients.split(",") if s.strip()]

        # Integer validation
        try:
            servings = int(servings)
            if servings < 1:
                servings = 1
        except:
            servings = profile.preferred_servings
        profile.preferred_servings = servings

        profile.save()
        return redirect("profile")

    return render(request, "FoodRecommendation/profile.html", {
        "profile": profile
    })

@login_required
def override_allergen(request, spoonacular_id, allergen_slug):
    recipe = get_object_or_404(Recipe, spoonacular_id=spoonacular_id)
    ra = recipe.recipe_allergens.filter(allergen__slug=allergen_slug).first()
    if not ra:
        return JsonResponse({"ok": False, "msg": "Allergen not found"}, status=404)
    ra.source = "manual"
    ra.confidence = 1.0
    ra.save()
    return JsonResponse({"ok": True})
