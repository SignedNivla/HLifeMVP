from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from .models import Allergen, HealthCondition

class SignUpForm(UserCreationForm):
    email = forms.EmailField(required=True, help_text="Required. We'll never share your email.")
    liked_cuisines = forms.CharField(required=False, help_text="Comma separated (e.g. Indonesian, Italian).", widget=forms.TextInput)
    liked_ingredients = forms.CharField(required=False, help_text="Comma separated (e.g. chicken,tofu).", widget=forms.TextInput)
    # allow selecting known allergens / health conditions (optional)
    allergens = forms.ModelMultipleChoiceField(
        queryset=Allergen.objects.all(),
        required=False,
        widget=forms.CheckboxSelectMultiple
    )
    health_conditions = forms.ModelMultipleChoiceField(
        queryset=HealthCondition.objects.all(),
        required=False,
        widget=forms.CheckboxSelectMultiple
    )

    class Meta:
        model = User
        fields = ("username", "email", "password1", "password2", "liked_cuisines", "liked_ingredients", "allergens", "health_conditions")

    def clean_email(self):
        email = self.cleaned_data.get("email")
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Email already used.")
        return email
