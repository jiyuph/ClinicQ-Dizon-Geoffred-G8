"""
Tests for visit status updates (SDD feature F5): call, finish, no-show,
the no-show booking block, and cancellation. Uses the same fixed Monday
10:00 AM clock as the daily queue tests.
"""

import datetime

from django.urls import reverse

from accounts.models import User

from . import queue, status
from .models import Appointment
from .tests import MONDAY, NOW, QueueTestCase, at, make_doctor, make_patient

S = Appointment.Status


class CallAndFinishTests(QueueTestCase):
    def test_call_next_follows_call_order(self):
        """BR-12: the booked patient whose slot has arrived goes before an earlier walk-in."""
        self.walk_in()
        due = queue.check_in(self.booking(slot=datetime.time(9, 30)), moment=NOW)
        called = status.call_next(self.doctor, moment=NOW)
        self.assertEqual(called, due)
        self.assertEqual(Appointment.objects.get(pk=due.pk).status, S.IN_CONSULTATION)

    def test_one_patient_in_consultation_at_a_time(self):
        self.walk_in()
        self.walk_in()
        status.call_next(self.doctor, moment=NOW)
        with self.assertRaisesMessage(queue.QueueError, "Finish the current consultation"):
            status.call_next(self.doctor, moment=NOW)

    def test_call_next_with_empty_queue(self):
        with self.assertRaisesMessage(queue.QueueError, "No patients are waiting"):
            status.call_next(self.doctor, moment=NOW)

    def test_finish_moves_to_done(self):
        self.walk_in()
        appt = status.call_next(self.doctor, moment=NOW)
        status.finish(appt, self.doctor)
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, S.DONE)

    def test_only_assigned_doctor_can_finish(self):
        self.walk_in()
        appt = status.call_next(self.doctor, moment=NOW)
        with self.assertRaisesMessage(queue.QueueError, "Only the assigned doctor"):
            status.finish(appt, make_doctor("drtwo", "222"))

    def test_cannot_finish_waiting_patient(self):
        """BR-15: Waiting → Done skips In Consultation."""
        appt = self.walk_in()
        with self.assertRaisesMessage(queue.QueueError, "cannot become Done"):
            status.finish(appt, self.doctor)


class StatusRuleTests(QueueTestCase):
    def test_final_statuses_cannot_change(self):
        """BR-15: Done, Cancelled and No-show are final."""
        for final in Appointment.FINAL_STATUSES:
            appt = Appointment(status=final)
            for target in S.values:
                self.assertFalse(appt.can_change_to(target), f"{final} → {target}")

    def test_status_never_moves_backwards(self):
        """BR-15"""
        self.assertFalse(Appointment(status=S.IN_CONSULTATION).can_change_to(S.WAITING))
        self.assertFalse(Appointment(status=S.WAITING).can_change_to(S.BOOKED))

    def test_only_booked_can_be_cancelled_or_no_show(self):
        """BR-15"""
        for current in (S.WAITING, S.IN_CONSULTATION):
            self.assertFalse(Appointment(status=current).can_change_to(S.CANCELLED))
            self.assertFalse(Appointment(status=current).can_change_to(S.NO_SHOW))


class NoShowTests(QueueTestCase):
    def test_no_show_only_after_15_minutes(self):
        """BR-13"""
        appt = self.booking(slot=datetime.time(9, 50))
        with self.assertRaisesMessage(queue.QueueError, "15 minutes after"):
            status.mark_no_show(appt, moment=NOW)  # 10:00 is only 10 minutes late
        status.mark_no_show(appt, moment=at(10, 5))
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, S.NO_SHOW)

    def test_overdue_bookings_marked_automatically(self):
        """BR-13"""
        late = self.booking(slot=datetime.time(9, 30))
        on_time = self.booking(patient=make_patient("OnTime"), slot=datetime.time(9, 50))
        self.assertEqual(status.mark_overdue_no_shows(moment=NOW), 1)
        self.assertEqual(Appointment.objects.get(pk=late.pk).status, S.NO_SHOW)
        self.assertEqual(Appointment.objects.get(pk=on_time.pk).status, S.BOOKED)

    def test_no_show_counts_up(self):
        """BR-14"""
        status.mark_no_show(self.booking(slot=datetime.time(8, 0)), moment=NOW)
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.no_show_count, 1)
        self.assertIsNone(self.patient.blocked_until)

    def test_third_no_show_blocks_for_30_days_and_resets_count(self):
        """BR-14"""
        self.patient.no_show_count = 2
        self.patient.save()
        status.mark_no_show(self.booking(slot=datetime.time(8, 0)), moment=NOW)
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.no_show_count, 0)
        self.assertEqual(self.patient.blocked_until, MONDAY + datetime.timedelta(days=30))

    def test_blocked_patient_can_still_walk_in(self):
        """BR-14: walk-ins are still allowed."""
        self.patient.blocked_until = MONDAY + datetime.timedelta(days=30)
        self.patient.save()
        self.assertEqual(self.walk_in(patient=self.patient).status, S.WAITING)

    def test_checked_in_patient_is_not_no_show(self):
        appt = queue.check_in(self.booking(slot=datetime.time(9, 0)), moment=NOW)
        self.assertEqual(status.mark_overdue_no_shows(moment=NOW), 0)
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, S.WAITING)


class CancelTests(QueueTestCase):
    def test_receptionist_cancels_any_booking(self):
        appt = self.booking(slot=datetime.time(10, 30))
        status.cancel(appt, self.receptionist, moment=NOW)
        appt.refresh_from_db()
        self.assertEqual(appt.status, S.CANCELLED)
        self.assertEqual(appt.cancelled_at, NOW)

    def test_patient_cancels_own_booking_two_hours_ahead(self):
        """BR-09"""
        appt = self.booking(slot=datetime.time(12, 0))
        status.cancel(appt, self.patient.user, moment=NOW)
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, S.CANCELLED)

    def test_patient_cannot_cancel_within_two_hours(self):
        """BR-09"""
        appt = self.booking(slot=datetime.time(11, 30))
        with self.assertRaisesMessage(queue.QueueError, "up to 2 hours before"):
            status.cancel(appt, self.patient.user, moment=NOW)

    def test_patient_cannot_cancel_someone_elses_booking(self):
        stranger = make_patient("Stranger")
        appt = self.booking(patient=stranger, slot=datetime.time(15, 0))
        with self.assertRaisesMessage(queue.QueueError, "your own appointments"):
            status.cancel(appt, self.patient.user, moment=NOW)

    def test_cannot_cancel_waiting_patient(self):
        """BR-15: only Booked appointments can be cancelled."""
        appt = self.walk_in()
        with self.assertRaisesMessage(queue.QueueError, "cannot become Cancelled"):
            status.cancel(appt, self.receptionist, moment=NOW)


class StatusViewTests(QueueTestCase):
    def test_doctor_calls_and_finishes_through_ui(self):
        self.walk_in(patient=self.patient)
        self.client.force_login(self.doctor.user)

        response = self.client.post(reverse("clinic:call_next"), follow=True)
        self.assertContains(response, "Now serving #1")
        appt = self.patient.appointments.get()
        self.assertEqual(appt.status, S.IN_CONSULTATION)

        response = self.client.post(reverse("clinic:finish", args=[appt.pk]), follow=True)
        self.assertContains(response, "is done")
        appt.refresh_from_db()
        self.assertEqual(appt.status, S.DONE)

    def test_call_next_error_is_shown(self):
        self.client.force_login(self.doctor.user)
        response = self.client.post(reverse("clinic:call_next"), follow=True)
        self.assertContains(response, "No patients are waiting.")

    def test_doctor_cannot_finish_another_doctors_patient(self):
        other = make_doctor("drtwo", "222")
        appt = self.walk_in(doctor=other)
        status.call_next(other, moment=NOW)
        self.client.force_login(self.doctor.user)
        response = self.client.post(reverse("clinic:finish", args=[appt.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, S.IN_CONSULTATION)

    def test_receptionist_no_show_view_shows_rule_error(self):
        appt = self.booking(slot=datetime.time(10, 0))
        self.client.force_login(self.receptionist)
        response = self.client.post(reverse("clinic:no_show", args=[appt.pk]), follow=True)
        self.assertContains(response, "15 minutes after")

    def test_receptionist_cancel_view(self):
        appt = self.booking(slot=datetime.time(10, 30))
        self.client.force_login(self.receptionist)
        response = self.client.post(reverse("clinic:cancel", args=[appt.pk]), follow=True)
        self.assertContains(response, "was cancelled")
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, S.CANCELLED)

    def test_patient_cancel_view_and_button(self):
        appt = self.booking(slot=datetime.time(13, 0))
        self.client.force_login(self.patient.user)
        self.assertContains(self.client.get(reverse("clinic:my_queue")), "Cancel")
        response = self.client.post(reverse("clinic:cancel", args=[appt.pk]), follow=True)
        self.assertRedirects(response, reverse("clinic:my_queue"))
        self.assertContains(response, "was cancelled")

    def test_patient_cannot_reach_other_patients_appointment(self):
        appt = self.booking(patient=make_patient("Stranger"), slot=datetime.time(15, 0))
        self.client.force_login(self.patient.user)
        self.assertEqual(self.client.post(reverse("clinic:cancel", args=[appt.pk])).status_code, 404)
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, S.BOOKED)

    def test_doctor_cannot_cancel(self):
        appt = self.booking(slot=datetime.time(15, 0))
        self.client.force_login(self.doctor.user)
        self.assertEqual(self.client.post(reverse("clinic:cancel", args=[appt.pk])).status_code, 403)

    def test_status_actions_are_role_protected(self):
        appt = self.booking(slot=datetime.time(8, 0))
        self.client.force_login(self.patient.user)
        self.assertEqual(self.client.post(reverse("clinic:call_next")).status_code, 403)
        self.assertEqual(self.client.post(reverse("clinic:no_show", args=[appt.pk])).status_code, 403)
        self.client.force_login(self.doctor.user)
        self.assertEqual(self.client.post(reverse("clinic:no_show", args=[appt.pk])).status_code, 403)

    def test_status_actions_require_post(self):
        self.client.force_login(self.doctor.user)
        self.assertEqual(self.client.get(reverse("clinic:call_next")).status_code, 405)

    def test_blocked_patient_sees_notice(self):
        self.patient.blocked_until = MONDAY + datetime.timedelta(days=30)
        self.patient.save()
        self.client.force_login(self.patient.user)
        self.assertContains(self.client.get(reverse("clinic:my_queue")), "online booking is blocked")

    def test_opening_queue_applies_no_show_rule(self):
        """BR-13 runs when the receptionist opens the queue."""
        appt = self.booking(slot=datetime.time(9, 0))
        self.client.force_login(self.receptionist)
        response = self.client.get(reverse("clinic:receptionist_queue"))
        self.assertContains(response, "1 booking marked as no-show")
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, S.NO_SHOW)
