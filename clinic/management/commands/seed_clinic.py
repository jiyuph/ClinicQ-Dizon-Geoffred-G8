"""
Creates demo data for trying out the queue:

    python manage.py seed_clinic

- 1 receptionist account (a superuser, so it can also use /admin/)
- 2 doctors with Doctor-role accounts and Mon–Sat schedules (08:00–17:00)
- 1 patient account and 1 walk-in patient without an account
- 1 booked appointment for today, so check-in can be demonstrated
  (online booking, SDD feature F3, comes in a later increment)

Safe to run more than once. All accounts use the test password below.
With --reset-passwords, existing test accounts get the test password back
(the Render build uses this, so the published test logins always work).
"""

import datetime

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from clinic.models import Appointment, Doctor, DoctorSchedule, Patient

TEST_PASSWORD = "ClinicQ-Test-2026"

DOCTORS = [
    ("dr.santos", "Maria", "Santos", "General Medicine", "0123456"),
    ("dr.reyes", "Jose", "Reyes", "Pediatrics", "0654321"),
]


class Command(BaseCommand):
    help = "Create demo test accounts, doctors, schedules, patients and a booking for today."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset-passwords",
            action="store_true",
            help="Set the test password again on test accounts that already exist.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        self.reset_passwords = options["reset_passwords"]
        receptionist = self._receptionist()
        doctors = [self._doctor(*d) for d in DOCTORS]
        patient = self._patient_account()
        Patient.objects.get_or_create(
            first_name="Pedro",
            last_name="Garcia",
            user=None,
            defaults={"birth_date": datetime.date(1985, 3, 2), "sex": "MALE", "contact_no": "09281112222"},
        )
        self._booking_today(patient, doctors[0], receptionist)

        self.stdout.write(self.style.SUCCESS("Demo data ready. Test accounts (password: %s):" % TEST_PASSWORD))
        self.stdout.write("  Receptionist  reception")
        for username, *_ in DOCTORS:
            self.stdout.write(f"  Doctor        {username}")
        self.stdout.write("  Patient       patient.juan")

    def _user(self, username, first, last, role, email, **extra):
        user, created = User.objects.get_or_create(
            username=username,
            defaults={"first_name": first, "last_name": last, "role": role, "email": email, **extra},
        )
        if created or self.reset_passwords:
            user.set_password(TEST_PASSWORD)
            user.is_active = True
            user.save()
        return user

    def _receptionist(self):
        # Every superuser is a Receptionist (see ClinicQUserManager), so the test
        # receptionist can also add doctors in the admin site.
        return self._user(
            "reception",
            "Rosa",
            "Mendoza",
            User.Role.RECEPTIONIST,
            "reception@clinicq.test",
            is_staff=True,
            is_superuser=True,
        )

    def _doctor(self, username, first, last, specialization, license_no):
        user = self._user(username, first, last, User.Role.DOCTOR, f"{username}@clinicq.test")
        doctor, _ = Doctor.objects.get_or_create(
            user=user,
            defaults={
                "first_name": first,
                "last_name": last,
                "specialization": specialization,
                "license_no": license_no,
            },
        )
        for day in DoctorSchedule.Day.values:
            DoctorSchedule.objects.get_or_create(
                doctor=doctor,
                day_of_week=day,
                defaults={"start_time": datetime.time(8, 0), "end_time": datetime.time(17, 0)},
            )
        return doctor

    def _patient_account(self):
        user = self._user("patient.juan", "Juan", "Dela Cruz", User.Role.PATIENT, "juan@clinicq.test")
        if not user.contact_number:
            user.contact_number = "09171234567"
            user.save(update_fields=["contact_number"])
        patient, _ = Patient.objects.get_or_create(
            user=user,
            defaults={
                "first_name": "Juan",
                "last_name": "Dela Cruz",
                "birth_date": datetime.date(2000, 1, 15),
                "sex": "MALE",
                "contact_no": "09171234567",
            },
        )
        return patient

    def _booking_today(self, patient, doctor, receptionist):
        """A Scheduled appointment at the next free slot today, if the clinic is open."""
        now = timezone.localtime()
        today = now.date()
        schedule = doctor.schedule_for(today)
        if schedule is None:
            self.stdout.write("Clinic is closed today (Sunday), so no booking was created.")
            return
        if patient.appointments.filter(appointment_date=today, status__in=Appointment.ACTIVE_STATUSES).exists():
            return

        step = datetime.timedelta(minutes=schedule.slot_minutes)
        slot = datetime.datetime.combine(today, schedule.start_time)
        end = datetime.datetime.combine(today, schedule.end_time)
        taken = set(
            doctor.appointments.filter(appointment_date=today, slot_time__isnull=False).values_list(
                "slot_time", flat=True
            )
        )
        while slot < end:
            if slot.time() >= now.time() and slot.time() not in taken:
                Appointment.objects.create(
                    patient=patient,
                    doctor=doctor,
                    booked_by=receptionist,
                    appointment_date=today,
                    slot_time=slot.time(),
                    type=Appointment.Type.SCHEDULED,
                    status=Appointment.Status.BOOKED,
                )
                self.stdout.write(f"Booked {patient} with {doctor} today at {slot:%I:%M %p}.")
                return
            slot += step
        self.stdout.write("No slots left today, so no booking was created.")
