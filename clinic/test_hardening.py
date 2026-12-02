"""
Project Development 3: hardening tests for Queue Management.

Covers the PD2 issues that were fixed (ISS-01 to ISS-04), server-side
validation, custom error pages, access control, CSRF, and the database
constraints. Uses the same fixed Monday 10:00 AM clock as the other
queue tests.
"""

import datetime
import io
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, RequestFactory
from django.urls import reverse
from django.views.defaults import server_error

from config.test_runner import KeepDatabaseTestRunner

from . import queue, status
from .models import Appointment, Patient
from .tests import MONDAY, NOW, QueueTestCase, at, make_doctor, make_patient

S = Appointment.Status

NEW_PATIENT = {
    "first_name": "Pedro", "last_name": "Garcia", "birth_date": "1985-03-02",
    "sex": "MALE", "contact_no": "09281112222",
}


# ---------- PD2 outstanding issues ----------

class PD2IssueTests(QueueTestCase):
    def test_iss01_refused_walk_in_does_not_save_new_patient(self):
        """ISS-01: a walk-in refused by BR-10 (after hours) leaves no patient record behind."""
        self.client.force_login(self.receptionist)
        patients_before = Patient.objects.count()
        with mock.patch("clinic.queue.now_local", return_value=at(18)):
            response = self.client.post(
                reverse("clinic:walk_in_create"), {"doctor": self.doctor.pk, **NEW_PATIENT}
            )
        self.assertContains(response, "only accepts walk-ins")
        self.assertContains(response, "The walk-in was not added")
        self.assertEqual(Patient.objects.count(), patients_before)
        self.assertFalse(Patient.objects.filter(first_name="Pedro").exists())
        self.assertFalse(Appointment.objects.exists())

    def test_iss02_mark_no_shows_command(self):
        """ISS-02: the no-show rule runs from a scheduled command, without opening a page."""
        late = self.booking(slot=datetime.time(9, 0))
        out = io.StringIO()
        call_command("mark_no_shows", stdout=out)
        self.assertIn("1 booking marked as no-show", out.getvalue())
        self.assertEqual(Appointment.objects.get(pk=late.pk).status, S.NO_SHOW)

    def test_iss03_queue_pages_refresh_themselves(self):
        """ISS-03: every queue screen reloads on its own."""
        pages = [
            (self.receptionist, "clinic:receptionist_queue"),
            (self.doctor.user, "clinic:doctor_queue"),
            (self.patient.user, "clinic:my_queue"),
        ]
        for user, name in pages:
            self.client.force_login(user)
            self.assertContains(self.client.get(reverse(name)), 'http-equiv="refresh"', msg_prefix=name)

    def test_iss03_walk_in_form_does_not_refresh(self):
        """A half-filled form must not be wiped by an automatic reload."""
        self.client.force_login(self.receptionist)
        self.assertNotContains(self.client.get(reverse("clinic:walk_in_create")), 'http-equiv="refresh"')

    def test_iss04_test_runner_keeps_database(self):
        """ISS-04: plain `python manage.py test` keeps the test database between runs."""
        self.assertTrue(KeepDatabaseTestRunner().keepdb)


# ---------- Server-side validation (walk-in form) ----------

class WalkInValidationTests(QueueTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.receptionist)
        self.url = reverse("clinic:walk_in_create")

    def post(self, **data):
        return self.client.post(self.url, {"doctor": self.doctor.pk, **data})

    def assertRejected(self, response, field, text):
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertIn(field, form.errors)
        self.assertContains(response, text)
        self.assertFalse(Appointment.objects.exists())

    def test_valid_new_walk_in_is_saved_and_redirects(self):
        response = self.post(**NEW_PATIENT)
        self.assertRedirects(response, reverse("clinic:receptionist_queue"))
        appt = Appointment.objects.get()
        self.assertEqual((appt.patient.first_name, appt.queue_no, appt.status), ("Pedro", 1, S.WAITING))

    def test_birth_date_in_future_rejected(self):
        self.assertRejected(self.post(**{**NEW_PATIENT, "birth_date": "2999-01-01"}), "birth_date", "cannot be in the future")

    def test_unrealistic_birth_date_rejected(self):
        self.assertRejected(self.post(**{**NEW_PATIENT, "birth_date": "1850-01-01"}), "birth_date", "from 1900 onwards")

    def test_name_with_digits_rejected(self):
        self.assertRejected(self.post(**{**NEW_PATIENT, "first_name": "P3dro"}), "first_name", "Use letters only")

    def test_names_with_spaces_and_hyphens_accepted(self):
        response = self.post(**{**NEW_PATIENT, "first_name": "Ma. Luisa", "last_name": "Dela Cruz-Santos"})
        self.assertRedirects(response, reverse("clinic:receptionist_queue"))

    def test_invalid_sex_choice_rejected(self):
        self.assertRejected(self.post(**{**NEW_PATIENT, "sex": "OTHER"}), "sex", "Select a valid choice")

    def test_duplicate_new_patient_rejected(self):
        """The same person (name and birth date) cannot be entered twice as a new patient."""
        response = self.post(**{**NEW_PATIENT, "first_name": "ana", "last_name": "TEST", "birth_date": "2000-01-01"})
        self.assertRejected(response, "__all__", "is already on file")
        self.assertEqual(Patient.objects.filter(first_name__iexact="ana").count(), 1)

    def test_existing_patient_and_new_details_together_rejected(self):
        response = self.post(patient=self.patient.pk, first_name="Someone")
        self.assertRejected(response, "__all__", "not both")

    def test_tampered_doctor_id_rejected(self):
        response = self.client.post(self.url, {"doctor": 999999, **NEW_PATIENT})
        self.assertRejected(response, "doctor", "Pick a doctor who is on duty today")

    def test_doctor_not_on_duty_today_rejected(self):
        off_duty = make_doctor("droff", "333")
        off_duty.schedules.update(day_of_week="TUE")
        response = self.client.post(self.url, {"doctor": off_duty.pk, **NEW_PATIENT})
        self.assertRejected(response, "doctor", "Pick a doctor who is on duty today")

    def test_tampered_patient_id_rejected(self):
        self.assertRejected(self.post(patient=999999), "patient", "does not exist")

    def test_double_submitted_walk_in_creates_one_appointment(self):
        self.post(patient=self.patient.pk)
        response = self.post(patient=self.patient.pk)
        self.assertContains(response, "already has an active appointment today")
        self.assertEqual(self.patient.appointments.count(), 1)


# ---------- Error pages and invalid IDs ----------

class ErrorPageTests(QueueTestCase):
    def test_unknown_url_shows_custom_404(self):
        self.client.force_login(self.receptionist)
        response = self.client.get("/clinic/this-page-does-not-exist/")
        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, "404.html")
        self.assertContains(response, "Page not found", status_code=404)
        self.assertNotContains(response, "Traceback", status_code=404)

    def test_unknown_appointment_id_returns_404_not_crash(self):
        self.client.force_login(self.receptionist)
        for name in ("check_in", "no_show", "cancel"):
            response = self.client.post(reverse(f"clinic:{name}", args=[999999]))
            self.assertEqual(response.status_code, 404, name)
            self.assertTemplateUsed(response, "404.html")

    def test_doctor_unknown_appointment_returns_404(self):
        self.client.force_login(self.doctor.user)
        self.assertEqual(self.client.post(reverse("clinic:finish", args=[999999])).status_code, 404)

    def test_custom_500_page(self):
        request = RequestFactory().get("/")
        response = server_error(request)
        self.assertEqual(response.status_code, 500)
        self.assertIn(b"Something went wrong", response.content)
        self.assertNotIn(b"Traceback", response.content)


# ---------- Access control and security ----------

class AccessControlTests(QueueTestCase):
    def test_actions_require_login(self):
        appt = self.booking(slot=datetime.time(8, 0))
        actions = [
            reverse("clinic:check_in", args=[appt.pk]),
            reverse("clinic:no_show", args=[appt.pk]),
            reverse("clinic:cancel", args=[appt.pk]),
            reverse("clinic:finish", args=[appt.pk]),
            reverse("clinic:call_next"),
        ]
        for url in actions:
            response = self.client.post(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertIn(reverse("accounts:login"), response["Location"])
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, S.BOOKED)

    def test_patient_cannot_check_in_own_booking(self):
        """Roles are checked in the view, even when the user types the URL."""
        appt = self.booking()
        self.client.force_login(self.patient.user)
        self.assertEqual(self.client.post(reverse("clinic:check_in", args=[appt.pk])).status_code, 403)
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, S.BOOKED)

    def test_patient_cannot_cancel_another_patients_booking_by_id(self):
        other = self.booking(patient=make_patient("Stranger"), slot=datetime.time(15, 0))
        self.client.force_login(self.patient.user)
        response = self.client.post(reverse("clinic:cancel", args=[other.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Appointment.objects.get(pk=other.pk).status, S.BOOKED)

    def test_cancel_by_get_is_refused(self):
        appt = self.booking(slot=datetime.time(15, 0))
        self.client.force_login(self.receptionist)
        self.assertEqual(self.client.get(reverse("clinic:cancel", args=[appt.pk])).status_code, 405)
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, S.BOOKED)

    def test_post_without_csrf_token_is_refused(self):
        appt = self.booking(slot=datetime.time(15, 0))
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.receptionist)
        response = client.post(reverse("clinic:cancel", args=[appt.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertTemplateUsed(response, "403_csrf.html")
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, S.BOOKED)

    def test_patient_names_are_escaped(self):
        """Names typed by users are shown as text, never run as HTML or script."""
        self.walk_in(patient=make_patient("<script>alert(1)</script>"))
        self.client.force_login(self.receptionist)
        response = self.client.get(reverse("clinic:receptionist_queue"))
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_destructive_buttons_ask_for_confirmation(self):
        self.booking(slot=datetime.time(15, 0))
        self.client.force_login(self.receptionist)
        response = self.client.get(reverse("clinic:receptionist_queue"))
        self.assertContains(response, "as a no-show? This cannot be undone.")
        self.assertContains(response, "booking? This cannot be undone.")


# ---------- Stale data and double actions ----------

class ConcurrencyTests(QueueTestCase):
    def test_check_in_with_stale_copy_is_refused(self):
        """Two receptionists click Check in on the same booking: only the first counts."""
        appt = self.booking()
        stale = Appointment.objects.get(pk=appt.pk)
        queue.check_in(appt, moment=NOW)
        with self.assertRaisesMessage(queue.QueueError, "already Waiting"):
            queue.check_in(stale, moment=NOW)
        self.assertEqual(Appointment.objects.get(pk=appt.pk).queue_no, 1)

    def test_no_show_after_check_in_is_refused(self):
        """A page loaded before check-in cannot then mark the patient as a no-show."""
        appt = self.booking(slot=datetime.time(9, 0))
        stale = Appointment.objects.get(pk=appt.pk)
        queue.check_in(appt, moment=NOW)
        with self.assertRaisesMessage(queue.QueueError, "cannot become No-show"):
            status.mark_no_show(stale, moment=NOW)
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.no_show_count, 0)

    def test_double_check_in_through_view(self):
        appt = self.booking()
        self.client.force_login(self.receptionist)
        url = reverse("clinic:check_in", args=[appt.pk])
        self.client.post(url)
        response = self.client.post(url, follow=True)
        self.assertContains(response, "already Waiting")
        self.assertEqual(Appointment.objects.get(pk=appt.pk).queue_no, 1)

    def test_database_conflict_becomes_friendly_error(self):
        """If the BR-07 check is somehow bypassed, the database constraint still stops it."""
        self.walk_in(patient=self.patient)
        with mock.patch("clinic.queue.has_active_appointment", return_value=False):
            with self.assertRaisesMessage(queue.QueueError, "conflicts with another appointment"):
                self.walk_in(patient=self.patient)
        self.assertEqual(self.patient.appointments.count(), 1)


# ---------- Model validators and database constraints ----------

class ModelConstraintTests(QueueTestCase):
    def appt(self, **fields):
        data = dict(
            patient=self.patient, doctor=self.doctor, booked_by=self.receptionist,
            appointment_date=MONDAY, type=Appointment.Type.WALK_IN, status=S.WAITING, queue_no=1,
        )
        data.update(fields)
        return Appointment.objects.create(**data)

    def assertRefused(self, **fields):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.appt(**fields)

    def test_birth_date_validator_on_model(self):
        patient = Patient(first_name="A", last_name="B", birth_date=datetime.date(2999, 1, 1),
                          sex="MALE", contact_no="09171234567")
        with self.assertRaises(ValidationError) as caught:
            patient.full_clean()
        self.assertIn("birth_date", caught.exception.message_dict)

    def test_one_active_appointment_per_patient_per_day(self):
        """BR-07 is enforced by the database, even across different doctors."""
        self.appt()
        self.assertRefused(doctor=make_doctor("drtwo", "222"), queue_no=1)

    def test_new_appointment_allowed_after_cancellation(self):
        self.appt(type=Appointment.Type.SCHEDULED, slot_time=datetime.time(9), status=S.CANCELLED,
                  queue_no=None, cancelled_at=NOW)
        self.appt()  # does not raise

    def test_one_patient_in_consultation_per_doctor(self):
        self.appt(status=S.IN_CONSULTATION)
        self.assertRefused(patient=make_patient("Two"), status=S.IN_CONSULTATION, queue_no=2)

    def test_walk_in_cannot_have_slot_time(self):
        self.assertRefused(slot_time=datetime.time(10))

    def test_waiting_needs_queue_number(self):
        self.assertRefused(queue_no=None)

    def test_queue_number_starts_at_1(self):
        self.assertRefused(queue_no=0)

    def test_unknown_status_refused(self):
        self.assertRefused(status="LOST")

    def test_cancelled_at_only_on_cancelled(self):
        self.assertRefused(type=Appointment.Type.SCHEDULED, slot_time=datetime.time(9), status=S.BOOKED,
                           queue_no=None, cancelled_at=NOW)

    def test_patient_with_appointments_cannot_be_deleted(self):
        """on_delete=PROTECT keeps visit history."""
        from django.db.models import ProtectedError
        self.appt()
        with self.assertRaises(ProtectedError):
            self.patient.delete()
