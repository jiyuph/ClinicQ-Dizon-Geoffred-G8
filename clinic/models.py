"""
ClinicQ data model, following the ERD in the approved SDD (section 4).

USER is accounts.User. The other tables are PATIENT, DOCTOR,
DOCTOR_SCHEDULE and APPOINTMENT. VISIT_RECORD belongs to feature F6
and is added in a later increment.
"""

import datetime

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from accounts.models import phone_validator


class Patient(models.Model):
    """PATIENT: personal details. user is NULL for walk-ins without an account."""

    class Sex(models.TextChoices):
        MALE = "MALE", "Male"
        FEMALE = "FEMALE", "Female"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="patient_profile",
    )
    first_name = models.CharField(max_length=50)
    last_name = models.CharField(max_length=50)
    birth_date = models.DateField()
    sex = models.CharField(max_length=6, choices=Sex.choices)
    contact_no = models.CharField(max_length=11, validators=[phone_validator])
    address = models.CharField(max_length=255, blank=True)
    # BR-14: no-shows since the last block, and the last day online booking is blocked
    no_show_count = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(3)])
    blocked_until = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["last_name", "first_name"]
        constraints = [
            models.CheckConstraint(condition=Q(no_show_count__lte=3), name="patient_no_show_count_0_to_3"),
        ]

    def __str__(self):
        return self.full_name

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def is_walk_in_only(self):
        return self.user_id is None


class Doctor(models.Model):
    """DOCTOR: clinic physicians, each linked to a Doctor-role login account."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="doctor_profile",
        limit_choices_to={"role": "DOCTOR"},
    )
    first_name = models.CharField(max_length=50)
    last_name = models.CharField(max_length=50)
    specialization = models.CharField(max_length=50)
    license_no = models.CharField("PRC license no.", max_length=20, unique=True)  # BR-02

    class Meta:
        ordering = ["last_name", "first_name"]

    def __str__(self):
        return f"Dr. {self.first_name} {self.last_name} ({self.specialization})"

    def schedule_for(self, date):
        """This doctor's active schedule for the given date, or None (Sunday has none)."""
        day = DoctorSchedule.day_code(date)
        if day is None:
            return None
        return self.schedules.filter(day_of_week=day, is_active=True).first()


class DoctorSchedule(models.Model):
    """DOCTOR_SCHEDULE: weekly working hours, Monday to Saturday (BR-04, BR-05)."""

    class Day(models.TextChoices):
        MON = "MON", "Monday"
        TUE = "TUE", "Tuesday"
        WED = "WED", "Wednesday"
        THU = "THU", "Thursday"
        FRI = "FRI", "Friday"
        SAT = "SAT", "Saturday"

    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE, related_name="schedules")
    day_of_week = models.CharField(max_length=3, choices=Day.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    slot_minutes = models.PositiveSmallIntegerField(
        default=30, validators=[MinValueValidator(15), MaxValueValidator(60)]
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["doctor", "day_of_week"]
        constraints = [
            models.UniqueConstraint(fields=["doctor", "day_of_week"], name="one_schedule_per_doctor_per_day"),
            models.CheckConstraint(condition=Q(end_time__gt=models.F("start_time")), name="schedule_end_after_start"),
            models.CheckConstraint(condition=Q(slot_minutes__gte=15, slot_minutes__lte=60), name="slot_minutes_15_to_60"),
        ]

    def __str__(self):
        return f"{self.doctor} · {self.get_day_of_week_display()} {self.start_time:%H:%M}–{self.end_time:%H:%M}"

    @classmethod
    def day_code(cls, date):
        """Maps a date to MON..SAT, or None for Sunday."""
        codes = [cls.Day.MON, cls.Day.TUE, cls.Day.WED, cls.Day.THU, cls.Day.FRI, cls.Day.SAT]
        weekday = date.weekday()
        return codes[weekday] if weekday < 6 else None

    def covers(self, time):
        return self.start_time <= time < self.end_time


class Appointment(models.Model):
    """
    APPOINTMENT: one booking or walk-in for one patient with one doctor on one day.
    Online bookings and walk-ins share this table, so one queue covers everyone.
    """

    class Type(models.TextChoices):
        SCHEDULED = "SCHEDULED", "Scheduled"
        WALK_IN = "WALK_IN", "Walk-in"

    class Status(models.TextChoices):
        BOOKED = "BOOKED", "Booked"
        WAITING = "WAITING", "Waiting"
        IN_CONSULTATION = "IN_CONSULTATION", "In Consultation"
        DONE = "DONE", "Done"
        CANCELLED = "CANCELLED", "Cancelled"
        NO_SHOW = "NO_SHOW", "No-show"

    # Booked, Waiting and In Consultation count as "active" (BR-07)
    ACTIVE_STATUSES = [Status.BOOKED, Status.WAITING, Status.IN_CONSULTATION]
    FINAL_STATUSES = [Status.DONE, Status.CANCELLED, Status.NO_SHOW]

    # BR-15: the only allowed status changes
    ALLOWED_TRANSITIONS = {
        Status.BOOKED: {Status.WAITING, Status.CANCELLED, Status.NO_SHOW},
        Status.WAITING: {Status.IN_CONSULTATION},
        Status.IN_CONSULTATION: {Status.DONE},
        Status.DONE: set(),
        Status.CANCELLED: set(),
        Status.NO_SHOW: set(),
    }

    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="appointments")
    doctor = models.ForeignKey(Doctor, on_delete=models.PROTECT, related_name="appointments")
    booked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="appointments_booked"
    )
    appointment_date = models.DateField()
    slot_time = models.TimeField(null=True, blank=True)  # NULL for walk-ins
    type = models.CharField(max_length=10, choices=Type.choices)
    queue_no = models.PositiveSmallIntegerField(null=True, blank=True)  # assigned at check-in
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.BOOKED)
    created_at = models.DateTimeField(auto_now_add=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["appointment_date", "queue_no"]
        constraints = [
            # BR-06: one appointment per slot (walk-ins have NULL slot_time, so never clash)
            models.UniqueConstraint(
                fields=["doctor", "appointment_date", "slot_time"], name="one_appointment_per_slot"
            ),
            # BR-11: queue numbers are unique per doctor per day
            models.UniqueConstraint(
                fields=["doctor", "appointment_date", "queue_no"], name="unique_queue_no_per_doctor_day"
            ),
            models.CheckConstraint(
                condition=Q(type="WALK_IN") | Q(slot_time__isnull=False),
                name="scheduled_needs_slot_time",
            ),
        ]

    def __str__(self):
        number = f"#{self.queue_no}" if self.queue_no else "(not checked in)"
        return f"{self.patient} with {self.doctor} on {self.appointment_date} {number}"

    @property
    def is_active(self):
        return self.status in self.ACTIVE_STATUSES

    def can_change_to(self, new_status):
        return new_status in self.ALLOWED_TRANSITIONS[self.status]

    @property
    def slot_datetime(self):
        if self.slot_time is None:
            return None
        return timezone.make_aware(datetime.datetime.combine(self.appointment_date, self.slot_time))
