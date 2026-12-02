import datetime

from django import forms
from django.core.validators import RegexValidator
from django.utils import timezone

from accounts.forms import StyledFormMixin
from accounts.models import phone_validator

from .models import Doctor, Patient

# Letters (including ñ and accented letters), spaces, hyphens, apostrophes and periods
name_validator = RegexValidator(
    regex=r"^[^\W\d_]+(?:[ .'\-]+[^\W\d_]+)*\.?$",
    message="Use letters only (spaces, hyphens, apostrophes and periods are allowed).",
)

OLDEST_BIRTH_YEAR = 1900


class WalkInForm(StyledFormMixin, forms.Form):
    """
    F4: the receptionist adds a walk-in to today's queue. The patient is
    either picked from existing records or entered as a new walk-in patient
    without an account (PATIENT.user_id = NULL in the SDD).

    Every rule is checked here on the server; the browser's own checks are
    turned off on the page (novalidate) and are never relied on.
    """

    doctor = forms.ModelChoiceField(
        queryset=Doctor.objects.none(),
        empty_label="Select a doctor",
        error_messages={"invalid_choice": "Pick a doctor who is on duty today."},
    )
    patient = forms.ModelChoiceField(
        queryset=Patient.objects.all(),
        required=False,
        empty_label="New patient (fill in the details below)",
        label="Existing patient",
        error_messages={"invalid_choice": "That patient record does not exist. Pick one from the list."},
    )
    first_name = forms.CharField(max_length=50, required=False, validators=[name_validator])
    last_name = forms.CharField(max_length=50, required=False, validators=[name_validator])
    birth_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    sex = forms.ChoiceField(choices=[("", "Select")] + Patient.Sex.choices, required=False)
    contact_no = forms.CharField(
        max_length=11, required=False, validators=[phone_validator], label="Contact number"
    )
    address = forms.CharField(max_length=255, required=False)

    NEW_PATIENT_FIELDS = ("first_name", "last_name", "birth_date", "sex", "contact_no")

    def __init__(self, *args, doctors=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["doctor"].queryset = doctors if doctors is not None else Doctor.objects.all()

    def clean_birth_date(self):
        birth_date = self.cleaned_data.get("birth_date")
        if birth_date is None:
            return birth_date
        if birth_date > timezone.localdate():
            raise forms.ValidationError("Birth date cannot be in the future.")
        if birth_date < datetime.date(OLDEST_BIRTH_YEAR, 1, 1):
            raise forms.ValidationError(f"Enter a birth date from {OLDEST_BIRTH_YEAR} onwards.")
        return birth_date

    def clean(self):
        cleaned = super().clean()
        new_details = [name for name in self.NEW_PATIENT_FIELDS + ("address",) if cleaned.get(name)]

        if cleaned.get("patient"):
            if new_details:
                raise forms.ValidationError(
                    "Pick an existing patient or enter a new patient's details, not both."
                )
            return cleaned

        if "patient" in self.errors:
            return cleaned

        for name in self.NEW_PATIENT_FIELDS:
            if not cleaned.get(name) and name not in self.errors:
                self.add_error(name, "Required for a new patient.")

        # Do not create a second record for someone who is already on file
        first, last, birth = cleaned.get("first_name"), cleaned.get("last_name"), cleaned.get("birth_date")
        if first and last and birth:
            duplicate = Patient.objects.filter(
                first_name__iexact=first, last_name__iexact=last, birth_date=birth
            ).first()
            if duplicate:
                raise forms.ValidationError(
                    f"{duplicate} (born {birth:%b %d, %Y}) is already on file. "
                    "Pick them from \"Existing patient\" instead."
                )
        return cleaned

    def get_or_create_patient(self):
        """Call inside transaction.atomic() so a refused walk-in also undoes the new record."""
        data = self.cleaned_data
        if data["patient"]:
            return data["patient"]
        return Patient.objects.create(
            first_name=data["first_name"],
            last_name=data["last_name"],
            birth_date=data["birth_date"],
            sex=data["sex"],
            contact_no=data["contact_no"],
            address=data["address"],
        )
