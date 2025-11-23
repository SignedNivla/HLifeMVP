# FoodRecommendation/recommend.py
import random
import hashlib
from datetime import date
from typing import List, Optional
from django.db import transaction
from django.utils import timezone
from django.db.models import Q

from .models import Recipe, DailyRecommendation, EatHistory

DEFAULT_LIMIT = 20
RECENT_EAT_EXCLUDE_DAYS = 7
POOL_SIZE = 200  # tuneable: how many candidates to consider before scoring


def _local_date_for(dt=None):
    return timezone.localdate() if dt is None else dt


def _seed_for_user_date(user_id: int, for_date: date) -> int:
    """
    Create a stable non-cryptographic seed from user id + date string.
    Uses SHA256 and returns an int suitable for random.Random(seed).
    """
    s = f"{user_id}:{for_date.isoformat()}"
    h = hashlib.sha256(s.encode("utf-8")).hexdigest()
    # take first 16 hex chars -> 64-bit-ish integer
    return int(h[:16], 16)


def _user_recent_recipe_ids(user, days: int):
    cutoff = timezone.now() - timezone.timedelta(days=days)
    return list(user.eat_history.filter(eaten_at__gte=cutoff).values_list("recipe_id", flat=True))


def _apply_filters_for_user(qs, user):
    profile = getattr(user, "profile", None)
    if profile:
        allergen_slugs = list(profile.allergens.values_list("slug", flat=True))
        if allergen_slugs:
            qs = qs.exclude(recipe_allergens__allergen__slug__in=allergen_slugs)

    recent_ids = _user_recent_recipe_ids(user, RECENT_EAT_EXCLUDE_DAYS)
    if recent_ids:
        qs = qs.exclude(id__in=recent_ids)

    return qs.distinct()


def _score_recipe_basic(recipe, rnd_value: float, liked_ingredients_boost: float = 0.0):
    """
    Simple normalized scoring:
     - spoonacular_score (0..100) -> 0..1
     - health_score (0..100) -> 0..1
     - rnd_value already 0..1
    Weights chosen to prefer spoonacular_score but allow variety.
    """
    s = (recipe.spoonacular_score or 0.0) / 100.0
    h = (recipe.health_score or 0.0) / 100.0
    # weights are tunable; these are conservative
    return 0.65 * min(max(s, 0.0), 1.0) + 0.25 * min(max(h, 0.0), 1.0) + 0.10 * rnd_value + liked_ingredients_boost


@transaction.atomic
def recommend_for_user(user, limit: int = DEFAULT_LIMIT, for_date: Optional[date] = None,
                       deterministic: bool = True, force_refresh: bool = False) -> List[Recipe]:
    """
    Deterministic recommendations per (user, date).
    - If deterministic=True, the same list (and order) is produced for a user on a given date.
    - Results are persisted to DailyRecommendation for caching/auditing.
    """
    if for_date is None:
        for_date = _local_date_for()

    # Return cached if exists and not forced
    existing_qs = DailyRecommendation.objects.filter(user=user, recommended_for_date=for_date).order_by("id")[:limit]
    if existing_qs.exists() and not force_refresh:
        return [dr.recipe for dr in existing_qs.select_related("recipe")]

    # Build base candidate queryset and apply user filters
    qs = Recipe.objects.all().exclude(spoonacular_id__isnull=True)
    qs = _apply_filters_for_user(qs, user)

    # optionally prefer liked cuisines/ingredients early by narrowing pool (simple heuristic)
    profile = getattr(user, "profile", None)
    liked_cuisines = getattr(profile, "liked_cuisines", []) if profile else []
    liked_ingredients = getattr(profile, "liked_ingredients", []) if profile else []

    # If user has liked cuisines, try to prioritize those in pool
    if liked_cuisines:
        try_pref = qs.filter(cuisines__overlap=liked_cuisines)
        if try_pref.exists():
            pool_qs = try_pref
        else:
            pool_qs = qs
    else:
        pool_qs = qs

    # Take most recent N entries as pool (avoid scanning whole DB)
    pool = list(pool_qs.order_by("-created_at")[:POOL_SIZE])

    # Deterministic seeded RNG for this user+date
    rnd = random.Random(_seed_for_user_date(user.id, for_date)) if deterministic else random.Random()

    scored = []
    for r in pool:
        # Deterministic per-recipe randomness: use rnd.random()
        rnd_value = rnd.random()
        # small boost if any liked ingredient text appears in raw ingredients (best-effort)
        boost = 0.0
        if liked_ingredients and isinstance(r.raw, dict):
            # r.raw likely has 'extendedIngredients' list of dicts; best-effort check
            try:
                ext = r.raw.get("extendedIngredients") or []
                names = " ".join([ (i.get("name") or "") for i in ext ])
                if any(li.lower() in names.lower() for li in liked_ingredients):
                    boost = 0.04
            except Exception:
                boost = 0.0

        score = _score_recipe_basic(r, rnd_value, liked_ingredients_boost=boost)
        # Append tuple (score, recipe.id) to ensure stable tie-breaking by id
        scored.append((score, r.id, r))

    # Sort by score desc, then recipe.id asc (stable ordering)
    scored.sort(key=lambda t: (-t[0], t[1]))

    selected = [t[2] for t in scored[:limit]]

    # Persist to DailyRecommendation (atomic). Remove old ones if force_refresh
    if force_refresh:
        DailyRecommendation.objects.filter(user=user, recommended_for_date=for_date).delete()

    dr_objs = []
    now = timezone.now()
    for r in selected:
        dr_objs.append(DailyRecommendation(user=user, recipe=r, recommended_for_date=for_date, created_at=now))

    # bulk_create with ignore_conflicts if supported; otherwise fallback to loop-create
    try:
        DailyRecommendation.objects.bulk_create(dr_objs, ignore_conflicts=True)
    except TypeError:
        # older Django/db combos may not support ignore_conflicts
        for obj in dr_objs:
            try:
                obj.save()
            except Exception:
                # ignore duplicate race conditions
                continue

    return selected
