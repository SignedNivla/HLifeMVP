# foodrecommendation/management/commands/seed_initial_data.py
from django.core.management.base import BaseCommand
from FoodRecommendation.models import Allergen, HealthCondition

COMMON_ALLERGENS = [
    {"slug":"peanut","name":"Peanut","synonyms":["peanut","peanuts","kacang tanah","groundnut"]},
    {"slug":"milk","name":"Milk / Dairy","synonyms":["milk","susu","butter","keju","cream","whey","casein","susu bubuk"]},
    {"slug":"egg","name":"Egg","synonyms":["egg","telur","egg white","egg yolk","telur ayam"]},
    {"slug":"soy","name":"Soy","synonyms":["soy","kedelai","kecap","tofu","soya"]},
    {"slug":"tree-nuts","name":"Tree nuts","synonyms":["almond","kacang almond","walnut","cashew","kacang mete","pistachio"]},
    {"slug":"fish","name":"Fish","synonyms":["fish","ikan","tuna","salmon","cod","makarel"]},
    {"slug":"shellfish","name":"Shellfish","synonyms":["shrimp","udang","prawn","kepiting","crab","lobster","kerang"]},
    {"slug":"gluten","name":"Gluten / Wheat","synonyms":["wheat","tepung terigu","gluten","barley","rye"]},
    {"slug":"sesame","name":"Sesame","synonyms":["sesame","wijen","tahini"]},
    {"slug":"mustard","name":"Mustard","synonyms":["mustard","biji mustard","mustard powder"]},
]

COMMON_CONDITIONS = [
    {"slug":"diabetes","name":"Diabetes"},
    {"slug":"hypertension","name":"Hypertension / Tekanan Darah Tinggi"},
    {"slug":"high_cholesterol","name":"High Cholesterol"},
    {"slug":"obesity","name":"Obesity / Kegemukan"},
]

class Command(BaseCommand):
    help = "Seed common allergens and health conditions"

    def handle(self, *args, **options):
        created = 0
        for a in COMMON_ALLERGENS:
            obj, ok = Allergen.objects.get_or_create(slug=a["slug"], defaults={
                "name": a["name"],
                "synonyms": a.get("synonyms", []),
            })
            if ok:
                created += 1

        for c in COMMON_CONDITIONS:
            obj, ok = HealthCondition.objects.get_or_create(slug=c["slug"], defaults={
                "name": c["name"],
            })
            if ok:
                created += 1

        self.stdout.write(self.style.SUCCESS(f"Seed finished, created approximately {created} items (if any)."))
