from django.apps import AppConfig


class FoodrecommendationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'FoodRecommendation'

    def ready(self):
        # import signals to connect them
        import FoodRecommendation.signals  # noqa