from django.urls import path
from django.contrib.auth import views as auth_views
from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("recipes/<int:spoonacular_id>/", views.recipe_detail, name="recipe-detail"),
    path("recipes/<int:spoonacular_id>/mark_eaten/", views.mark_eaten, name="mark-eaten"),
    path("history/", views.my_history, name="history"),
    path("profile/", views.profile_view, name="profile"),
    path("recipes/<int:spoonacular_id>/override/<slug:allergen_slug>/", views.override_allergen, name="override-allergen"),
    path("signup/", views.signup, name="signup"),
    path('login/', auth_views.LoginView.as_view(template_name='login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
]
