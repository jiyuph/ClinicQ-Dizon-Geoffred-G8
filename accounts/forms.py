from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

from .models import User


class StyledFormMixin:
    """Adds the CSS class used by the templates to every field."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = "form-file" if isinstance(field.widget, forms.ClearableFileInput) else "form-input"
            field.widget.attrs.setdefault("class", css)


class EmailUniqueMixin:
    """Email must be unique, ignoring upper/lower case (Juan@x.com == juan@x.com)."""

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        others = User.objects.filter(email__iexact=email)
        if self.instance.pk:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class RegistrationForm(StyledFormMixin, EmailUniqueMixin, UserCreationForm):
    """
    Public sign-up form. Every new account is a Patient; Receptionist and
    Doctor accounts are created by the receptionist in the admin site.
    UserCreationForm already checks that password1 and password2 match,
    runs the password validators, and hashes the password on save.
    """

    first_name = forms.CharField(max_length=150, required=True)
    last_name = forms.CharField(max_length=150, required=True)
    email = forms.EmailField(required=True)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name", "email", "contact_number")

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.PATIENT
        if commit:
            user.save()
        return user


class LoginForm(StyledFormMixin, AuthenticationForm):
    error_messages = {
        "invalid_login": "Invalid username or password. Please try again.",
        "inactive": "This account is inactive.",
    }


class ProfileForm(StyledFormMixin, EmailUniqueMixin, forms.ModelForm):
    """What a user may change about themselves. Role and username are not editable here."""

    first_name = forms.CharField(max_length=150, required=True)
    last_name = forms.CharField(max_length=150, required=True)
    email = forms.EmailField(required=True)

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "contact_number", "profile_photo")
