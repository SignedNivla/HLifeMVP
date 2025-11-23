# foodrecommendation/management/commands/generate_daily_recommendations.py
from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import date
from django.db import IntegrityError, transaction
from django.contrib.auth import get_user_model

from FoodRecommendation.models import DailyRecommendation, UserProfile, Recipe
from FoodRecommendation.recommend import recommend_for_user

User = get_user_model()

class Command(BaseCommand):
    help = "Generate daily recipe recommendations per user (3 per user by default)."

    def add_arguments(self, parser):
        parser.add_argument("--date", type=str, help="ISO date to generate for (YYYY-MM-DD). Defaults to today (local).")
        parser.add_argument("--per-user", type=int, default=3, help="Number of recommendations per user (default=3).")

    def handle(self, *args, **options):
        per_user = options["per_user"]
        date_str = options.get("date")
        if date_str:
            target_date = date.fromisoformat(date_str)
        else:
            # use localdate (respects TIME_ZONE)
            target_date = timezone.localdate()

        self.stdout.write(f"Generating {per_user} recommendations per user for {target_date.isoformat()}")

        users = User.objects.filter(is_active=True)
        total_created = 0
        for user in users:
            # ensure profile exists
            UserProfile.objects.get_or_create(user=user)

            # count existing recommendations for that date
            existing_qs = DailyRecommendation.objects.filter(user=user, recommended_for_date=target_date)
            existing_count = existing_qs.count()
            if existing_count >= per_user:
                # already enough recommendations for this user
                continue

            needed = per_user - existing_count

            # ask recommender for candidates: fetch more so we can exclude existing easily
            try:
                candidates = recommend_for_user(user, limit=per_user * 5)  # take bigger pool then pick needed
            except Exception as e:
                self.stderr.write(f"Recommend error for user {user.pk}: {e}")
                continue

            # exclude recipes already assigned today
            existing_recipe_ids = set(existing_qs.values_list("recipe_id", flat=True))
            to_create = []
            for recipe in candidates:
                if recipe.id in existing_recipe_ids:
                    continue
                to_create.append(recipe)
                if len(to_create) >= needed:
                    break

            # fallback: if not enough candidates, fill with recent recipes not assigned
            if len(to_create) < needed:
                extras = Recipe.objects.exclude(id__in=existing_recipe_ids).order_by("-created_at")[:needed - len(to_create)]
                for r in extras:
                    if r not in to_create:
                        to_create.append(r)
                        if len(to_create) >= needed:
                            break

            # create DailyRecommendation rows (idempotent using get_or_create)
            for recipe in to_create:
                try:
                    with transaction.atomic():
                        obj, created = DailyRecommendation.objects.get_or_create(
                            user=user,
                            recipe=recipe,
                            recommended_for_date=target_date,
                        )
                        if created:
                            total_created += 1
                except IntegrityError:
                    # race condition or duplicate: ignore
                    continue

        self.stdout.write(self.style.SUCCESS(f"Done. Created {total_created} recommendation(s) for date {target_date}."))
