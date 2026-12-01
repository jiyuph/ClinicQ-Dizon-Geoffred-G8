from django import forms

from accounts.forms import StyledFormMixin
from accounts.models import phone_validator

from .models import Doctor, Patient


class WalkInForm(StyledFormMixin, forms.Form):
    """
    F4: the receptionist adds a walk-in to today's queue. The patient is
    either picked from existing records or entered as a new walk-in patient
    without an account (PATIENT.user_id = NULL in the SDD).
    """

    doctor = forms.ModelChoiceField(queryset=Doctor.objects.none(), empty_label="Select a doctor")
    patient = forms.ModelChoiceField(
        queryset=Patient.objects.all(),
        required=False,
        empty_label="New patient (fill in the details below)",
        label="Existing patient",
    )
    first_name = forms.CharField(max_length=50, required=False)
    last_name = forms.CharField(max_length=50, required=False)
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

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("patient"):
            for name in self.NEW_PATIENT_FIELDS:
                if not cleaned.get(name) and name not in self.errors:
                    self.add_error(name, "Required for a new patient.")
        return cleaned

    def get_or_create_patient(self):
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
