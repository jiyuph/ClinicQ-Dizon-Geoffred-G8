"""
Tests for the daily queue (SDD feature F4). The clock is fixed to a Monday
at 10:00 AM so schedule-hour rules (BR-10) give the same result every run.
"""

import datetime
from unittest import mock

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from . import queue
from .models import Appointment, Doctor, DoctorSchedule, Patient

PASSWORD = "Str0ng-Pass-123"
MONDAY = datetime.date(2026, 11, 30)


def at(hour, minute=0, date=MONDAY):
    return timezone.make_aware(datetime.datetime.combine(date, datetime.time(hour, minute)))


NOW = at(10)


def make_user(username, role):
    return User.objects.create_user(username, f"{username}@example.com", PASSWORD, role=role)


def make_doctor(username, license_no, start=8, end=17):
    user = make_user(username, User.Role.DOCTOR)
    doctor = Doctor.objects.create(
        user=user, first_name=username.title(), last_name="Doc", specialization="General", license_no=license_no
    )
    DoctorSchedule.objects.create(
        doctor=doctor, day_of_week="MON", start_time=datetime.time(start), end_time=datetime.time(end)
    )
    return doctor


def make_patient(first="Pat", user=None):
    return Patient.objects.create(
        user=user, first_name=first, last_name="Test", birth_date=datetime.date(2000, 1, 1),
        sex="FEMALE", contact_no="09171234567",
    )


class QueueTestCase(TestCase):
    def setUp(self):
        self.receptionist = make_user("recep", User.Role.RECEPTIONIST)
        self.doctor = make_doctor("drone", "111")
        self.patient = make_patient("Ana", user=make_user("ana", User.Role.PATIENT))
        patcher = mock.patch("clinic.queue.now_local", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    def walk_in(self, patient=None, doctor=None):
        return queue.add_walk_in(
            patient=patient or make_patient(), doctor=doctor or self.doctor, booked_by=self.receptionist, moment=NOW
        )

    def booking(self, patient=None, slot=datetime.time(10, 0), date=MONDAY):
        return Appointment.objects.create(
            patient=patient or self.patient, doctor=self.doctor, booked_by=self.receptionist,
            appointment_date=date, slot_time=slot, type=Appointment.Type.SCHEDULED,
        )


class QueueRuleTests(QueueTestCase):
    def test_walk_in_starts_waiting_with_number_one(self):
        appt = self.walk_in()
        self.assertEqual(appt.status, Appointment.Status.WAITING)
        self.assertEqual(appt.type, Appointment.Type.WALK_IN)
        self.assertEqual(appt.queue_no, 1)
        self.assertIsNone(appt.slot_time)
        self.assertEqual(appt.booked_by, self.receptionist)

    def test_queue_numbers_count_up_per_doctor(self):
        """BR-11"""
        other = make_doctor("drtwo", "222")
        self.assertEqual(self.walk_in().queue_no, 1)
        self.assertEqual(self.walk_in().queue_no, 2)
        self.assertEqual(self.walk_in(doctor=other).queue_no, 1)

    def test_walk_in_rejected_outside_schedule_hours(self):
        """BR-10"""
        with self.assertRaisesMessage(queue.QueueError, "only accepts walk-ins"):
            queue.add_walk_in(patient=make_patient(), doctor=self.doctor, booked_by=self.receptionist, moment=at(18))

    def test_walk_in_rejected_on_day_without_schedule(self):
        """BR-10"""
        tuesday = at(10, date=MONDAY + datetime.timedelta(days=1))
        with self.assertRaisesMessage(queue.QueueError, "no clinic schedule today"):
            queue.add_walk_in(patient=make_patient(), doctor=self.doctor, booked_by=self.receptionist, moment=tuesday)

    def test_walk_in_accepted_on_sunday_with_schedule(self):
        """BR-10: a Sunday schedule opens the queue on Sundays like any other day."""
        sunday = MONDAY - datetime.timedelta(days=1)
        self.assertEqual(DoctorSchedule.day_code(sunday), DoctorSchedule.Day.SUN)
        DoctorSchedule.objects.create(
            doctor=self.doctor, day_of_week="SUN", start_time=datetime.time(8), end_time=datetime.time(17)
        )
        appt = queue.add_walk_in(
            patient=make_patient(), doctor=self.doctor, booked_by=self.receptionist, moment=at(10, date=sunday)
        )
        self.assertEqual(appt.appointment_date, sunday)
        self.assertEqual(appt.queue_no, 1)

    def test_walk_in_rejected_on_sunday_without_schedule(self):
        """BR-10"""
        sunday = at(10, date=MONDAY - datetime.timedelta(days=1))
        with self.assertRaisesMessage(queue.QueueError, "no clinic schedule today"):
            queue.add_walk_in(patient=make_patient(), doctor=self.doctor, booked_by=self.receptionist, moment=sunday)

    def test_one_active_appointment_per_day(self):
        """BR-07"""
        self.walk_in(patient=self.patient)
        with self.assertRaisesMessage(queue.QueueError, "already has an active appointment today"):
            self.walk_in(patient=self.patient)

    def test_check_in_assigns_next_number(self):
        self.walk_in()
        appt = queue.check_in(self.booking(), moment=NOW)
        self.assertEqual(appt.status, Appointment.Status.WAITING)
        self.assertEqual(appt.queue_no, 2)

    def test_cannot_check_in_twice(self):
        """BR-15"""
        appt = queue.check_in(self.booking(), moment=NOW)
        with self.assertRaisesMessage(queue.QueueError, "already Waiting"):
            queue.check_in(appt, moment=NOW)

    def test_cannot_check_in_on_another_day(self):
        appt = self.booking(date=MONDAY + datetime.timedelta(days=7))
        with self.assertRaisesMessage(queue.QueueError, "on the day of their appointment"):
            queue.check_in(appt, moment=NOW)

    def test_booked_patients_with_arrived_slot_called_first(self):
        """BR-12"""
        first_walk_in = self.walk_in()
        due = queue.check_in(self.booking(slot=datetime.time(9, 30)), moment=NOW)
        later = queue.check_in(
            self.booking(patient=make_patient("Late"), slot=datetime.time(11, 0)), moment=NOW
        )
        order = queue.call_order([first_walk_in, later, due], moment=NOW)
        self.assertEqual(order, [due, first_walk_in, later])
        self.assertEqual(queue.position_in_queue(due, moment=NOW), 0)
        self.assertEqual(queue.position_in_queue(later, moment=NOW), 2)


class DatabaseConstraintTests(QueueTestCase):
    def test_slot_holds_one_appointment(self):
        """BR-06"""
        self.booking()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.booking(patient=make_patient("Other"))

    def test_scheduled_appointment_needs_slot_time(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.booking(slot=None)

    def test_one_schedule_per_doctor_per_day(self):
        """BR-04"""
        with self.assertRaises(IntegrityError), transaction.atomic():
            DoctorSchedule.objects.create(
                doctor=self.doctor, day_of_week="MON", start_time=datetime.time(13), end_time=datetime.time(15)
            )

    def test_schedule_end_after_start(self):
        """BR-04"""
        with self.assertRaises(IntegrityError), transaction.atomic():
            DoctorSchedule.objects.create(
                doctor=self.doctor, day_of_week="TUE", start_time=datetime.time(15), end_time=datetime.time(9)
            )

    def test_schedule_day_must_be_a_weekday_code(self):
        """Only MON..SUN are valid days; the database refuses anything else."""
        with self.assertRaises(IntegrityError), transaction.atomic():
            DoctorSchedule.objects.create(
                doctor=self.doctor, day_of_week="XYZ", start_time=datetime.time(8), end_time=datetime.time(17)
            )

    def test_license_no_unique(self):
        """BR-02"""
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_doctor("drcopy", "111")


class ReceptionistViewTests(QueueTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.receptionist)

    def test_queue_page_lists_waiting_and_booked(self):
        self.walk_in(patient=make_patient("Walky"))
        self.booking()
        response = self.client.get(reverse("clinic:receptionist_queue"))
        self.assertContains(response, "Walky Test")
        self.assertContains(response, "Check in")

    def test_add_new_walk_in_patient(self):
        response = self.client.post(
            reverse("clinic:walk_in_create"),
            {
                "doctor": self.doctor.pk, "first_name": "Pedro", "last_name": "Garcia",
                "birth_date": "1985-03-02", "sex": "MALE", "contact_no": "09281112222",
            },
            follow=True,
        )
        self.assertContains(response, "was added to")
        patient = Patient.objects.get(first_name="Pedro")
        self.assertIsNone(patient.user)  # walk-in without an account
        appt = patient.appointments.get()
        self.assertEqual(appt.booked_by, self.receptionist)
        self.assertEqual(appt.queue_no, 1)

    def test_add_existing_patient_as_walk_in(self):
        self.client.post(reverse("clinic:walk_in_create"), {"doctor": self.doctor.pk, "patient": self.patient.pk})
        self.assertEqual(self.patient.appointments.get().status, Appointment.Status.WAITING)

    def test_new_patient_details_required(self):
        response = self.client.post(reverse("clinic:walk_in_create"), {"doctor": self.doctor.pk})
        form = response.context["form"]
        for field in ("first_name", "last_name", "birth_date", "sex", "contact_no"):
            self.assertIn(field, form.errors)
        self.assertContains(response, "The walk-in was not added")
        self.assertFalse(Appointment.objects.exists())

    def test_invalid_contact_number(self):
        response = self.client.post(
            reverse("clinic:walk_in_create"),
            {
                "doctor": self.doctor.pk, "first_name": "P", "last_name": "G",
                "birth_date": "1985-03-02", "sex": "MALE", "contact_no": "12345",
            },
        )
        self.assertIn("contact_no", response.context["form"].errors)

    def test_business_rule_error_is_shown(self):
        self.walk_in(patient=self.patient)
        response = self.client.post(
            reverse("clinic:walk_in_create"), {"doctor": self.doctor.pk, "patient": self.patient.pk}
        )
        self.assertContains(response, "already has an active appointment today")

    def test_check_in_view(self):
        appt = self.booking()
        response = self.client.post(reverse("clinic:check_in", args=[appt.pk]), follow=True)
        self.assertContains(response, "is checked in as number 1")
        appt.refresh_from_db()
        self.assertEqual(appt.status, Appointment.Status.WAITING)

    def test_check_in_requires_post(self):
        appt = self.booking()
        self.assertEqual(self.client.get(reverse("clinic:check_in", args=[appt.pk])).status_code, 405)


class RoleAccessTests(QueueTestCase):
    def test_only_receptionist_manages_queue(self):
        """BR-03"""
        appt = self.booking()
        for user in (self.patient.user, self.doctor.user):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("clinic:receptionist_queue")).status_code, 403)
            self.assertEqual(self.client.get(reverse("clinic:walk_in_create")).status_code, 403)
            self.assertEqual(self.client.post(reverse("clinic:check_in", args=[appt.pk])).status_code, 403)
        appt.refresh_from_db()
        self.assertEqual(appt.status, Appointment.Status.BOOKED)

    def test_logged_out_users_go_to_login(self):
        for name in ("receptionist_queue", "walk_in_create", "doctor_queue", "my_queue"):
            response = self.client.get(reverse(f"clinic:{name}"))
            self.assertEqual(response.status_code, 302, name)
            self.assertIn(reverse("accounts:login"), response["Location"])

    def test_doctor_sees_only_own_queue(self):
        other = make_doctor("drtwo", "222")
        self.walk_in(patient=make_patient("Mine"))
        self.walk_in(patient=make_patient("Theirs"), doctor=other)
        self.client.force_login(self.doctor.user)
        response = self.client.get(reverse("clinic:doctor_queue"))
        self.assertContains(response, "Mine Test")
        self.assertNotContains(response, "Theirs Test")

    def test_patient_sees_own_number_and_history_only(self):
        mine = self.walk_in(patient=self.patient)
        self.walk_in(patient=make_patient("Stranger"))
        self.client.force_login(self.patient.user)
        response = self.client.get(reverse("clinic:my_queue"))
        self.assertContains(response, f"#{mine.queue_no}")
        self.assertContains(response, "You are next.")
        self.assertNotContains(response, "Stranger")

    def test_queue_shows_on_role_dashboards(self):
        self.walk_in(patient=self.patient)
        cases = [
            (self.patient.user, "patient_dashboard", "View my queue"),
            (self.receptionist, "receptionist_dashboard", "Open queue"),
            (self.doctor.user, "doctor_dashboard", "Open my queue"),
        ]
        for user, page, text in cases:
            self.client.force_login(user)
            self.assertContains(self.client.get(reverse(f"accounts:{page}")), text)
