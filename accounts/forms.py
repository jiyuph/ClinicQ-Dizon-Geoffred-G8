from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.db import transaction
from django.utils import timezone

from clinic.models import Patient

from .models import User, phone_validator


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

    SDD F1: patients create an account *and* a profile, so saving also
    creates the linked PATIENT record (birth date, sex, contact, address).
    """

    first_name = forms.CharField(max_length=50, required=True)
    last_name = forms.CharField(max_length=50, required=True)
    email = forms.EmailField(required=True)
    contact_number = forms.CharField(max_length=11, required=True, validators=[phone_validator])
    birth_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    sex = forms.ChoiceField(choices=[("", "Select")] + Patient.Sex.choices)
    address = forms.CharField(max_length=255, required=False)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name", "email", "contact_number")

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean_birth_date(self):
        birth_date = self.cleaned_data["birth_date"]
        if birth_date > timezone.localdate():
            raise forms.ValidationError("Birth date cannot be in the future.")
        return birth_date

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.PATIENT
        if commit:
            with transaction.atomic():
                user.save()
                Patient.objects.create(
                    user=user,
                    first_name=user.first_name,
                    last_name=user.last_name,
                    birth_date=self.cleaned_data["birth_date"],
                    sex=self.cleaned_data["sex"],
                    contact_no=user.contact_number,
                    address=self.cleaned_data["address"],
                )
        return user


class LoginForm(StyledFormMixin, AuthenticationForm):
    error_messages = {
        "invalid_login": "Invalid username or password. Please try again.",
        "inactive": "This account is inactive.",
    }


class ProfileForm(StyledFormMixin, EmailUniqueMixin, forms.ModelForm):
    """What a user may change about themselves. Role and username are not editable here."""

    first_name = forms.CharField(max_length=50, required=True)
    last_name = forms.CharField(max_length=50, required=True)
    email = forms.EmailField(required=True)

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "contact_number", "profile_photo")

    MAX_PHOTO_MB = 2

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # PATIENT.contact_no is NOT NULL in the SDD, so patients must keep a number
        if self.instance.is_patient:
            self.fields["contact_number"].required = True

    def clean_profile_photo(self):
        photo = self.cleaned_data.get("profile_photo")
        # Only a newly uploaded file has content_type; the saved photo does not
        if photo and hasattr(photo, "content_type") and photo.size > self.MAX_PHOTO_MB * 1024 * 1024:
            raise forms.ValidationError(f"The photo must be {self.MAX_PHOTO_MB} MB or smaller.")
        return photo

    def save(self, commit=True):
        if not commit:
            return super().save(commit=False)
        # The account and its PATIENT / DOCTOR record are saved together or not at all
        with transaction.atomic():
            user = super().save(commit=True)
            # Keep the PATIENT / DOCTOR record's copy of the name in step with the account
            patient = getattr(user, "patient_profile", None)
            if patient is not None:
                patient.first_name, patient.last_name = user.first_name, user.last_name
                patient.contact_no = user.contact_number
                patient.save(update_fields=["first_name", "last_name", "contact_no"])
            doctor = getattr(user, "doctor_profile", None)
            if doctor is not None:
                doctor.first_name, doctor.last_name = user.first_name, user.last_name
                doctor.save(update_fields=["first_name", "last_name"])
        return user
