"""
Visit status updates (SDD feature F5). Moves appointments through
Booked → Waiting → In Consultation → Done, or Cancelled / No-show.

Check-in (Booked → Waiting) is part of the daily queue, in queue.py.
Functions raise QueueError with a message that is safe to show the user.
"""

import datetime

from django.db import transaction

from .models import Appointment, Patient
from . import queue
from .queue import QueueError, call_order

S = Appointment.Status

NO_SHOW_GRACE = datetime.timedelta(minutes=15)  # BR-13
NO_SHOW_LIMIT = 3  # BR-14
BLOCK_DAYS = 30  # BR-14
PATIENT_CANCEL_CUTOFF = datetime.timedelta(hours=2)  # BR-09


def _change_status(appointment, new_status):
    """BR-15: status only moves forward, and Done / Cancelled / No-show are final."""
    if not appointment.can_change_to(new_status):
        raise QueueError(
            f"A {appointment.get_status_display()} appointment cannot become "
            f"{S(new_status).label}."
        )
    appointment.status = new_status


# ---------- Doctor: call, start, finish ----------

def call_next(doctor, moment=None):
    """
    The doctor calls the next patient (BR-12 order) into consultation:
    Waiting → In Consultation. One patient at a time.
    """
    moment = moment or queue.now_local()
    today = moment.date()

    with transaction.atomic():
        todays = Appointment.objects.select_for_update().filter(doctor=doctor, appointment_date=today)
        if todays.filter(status=S.IN_CONSULTATION).exists():
            raise QueueError("Finish the current consultation before calling the next patient.")
        waiting = call_order(todays.filter(status=S.WAITING), moment)
        if not waiting:
            raise QueueError("No patients are waiting.")
        appointment = waiting[0]
        _change_status(appointment, S.IN_CONSULTATION)
        appointment.save(update_fields=["status"])
    return appointment


def finish(appointment, doctor):
    """The assigned doctor ends the consultation: In Consultation → Done."""
    if appointment.doctor_id != doctor.pk:
        raise QueueError("Only the assigned doctor can finish this consultation.")
    with transaction.atomic():
        queue.lock_appointment(appointment)
        _change_status(appointment, S.DONE)
        appointment.save(update_fields=["status"])
    return appointment


# ---------- No-show (BR-13, BR-14) ----------

def is_overdue(appointment, moment=None):
    """BR-13: a booked patient is a no-show 15 minutes after their slot time."""
    moment = moment or queue.now_local()
    return (
        appointment.status == S.BOOKED
        and appointment.slot_datetime is not None
        and moment >= appointment.slot_datetime + NO_SHOW_GRACE
    )


def mark_no_show(appointment, moment=None):
    """Booked → No-show, and apply the no-show booking block (BR-14)."""
    moment = moment or queue.now_local()
    with transaction.atomic():
        queue.lock_appointment(appointment)
        if appointment.status == S.BOOKED and not is_overdue(appointment, moment):
            raise QueueError(
                f"{appointment.patient} can only be marked as a no-show 15 minutes after "
                f"their {appointment.slot_time:%I:%M %p} slot."
            )
        _change_status(appointment, S.NO_SHOW)
        appointment.save(update_fields=["status"])
        _count_no_show(appointment.patient, moment.date())
    return appointment


def _count_no_show(patient, today):
    """
    BR-14: the 3rd no-show blocks online booking for 30 days (walk-ins are
    still allowed), and the count resets to 0 when the block starts.
    """
    patient = Patient.objects.select_for_update().get(pk=patient.pk)
    patient.no_show_count += 1
    if patient.no_show_count >= NO_SHOW_LIMIT:
        patient.no_show_count = 0
        patient.blocked_until = today + datetime.timedelta(days=BLOCK_DAYS)
    patient.save(update_fields=["no_show_count", "blocked_until"])


def mark_overdue_no_shows(moment=None):
    """
    BR-13 applied automatically: every booking from today or earlier that is
    still Booked 15 minutes after its slot becomes a No-show.
    Returns how many were marked.
    """
    moment = moment or queue.now_local()
    candidates = Appointment.objects.filter(status=S.BOOKED, appointment_date__lte=moment.date())
    marked = 0
    for appointment in candidates.select_related("patient"):
        if is_overdue(appointment, moment):
            try:
                mark_no_show(appointment, moment)
            except QueueError:
                # Someone checked the patient in (or another page marked them)
                # after this list was loaded, so there is nothing to do.
                continue
            marked += 1
    return marked


# ---------- Cancellation (BR-09) ----------

def can_patient_cancel(appointment, moment=None):
    """BR-09: patients may cancel their own booking up to 2 hours before the slot."""
    moment = moment or queue.now_local()
    return (
        appointment.status == S.BOOKED
        and appointment.slot_datetime is not None
        and moment <= appointment.slot_datetime - PATIENT_CANCEL_CUTOFF
    )


def cancel(appointment, user, moment=None):
    """
    Booked → Cancelled. The receptionist can cancel any booking; a patient
    can cancel only their own, and only up to 2 hours before the slot.
    """
    moment = moment or queue.now_local()

    if not (user.is_patient or user.is_receptionist):
        raise QueueError("You are not allowed to cancel appointments.")

    with transaction.atomic():
        queue.lock_appointment(appointment)
        if user.is_patient:
            if appointment.patient.user_id != user.pk:
                raise QueueError("You can only cancel your own appointments.")
            if appointment.status == S.BOOKED and not can_patient_cancel(appointment, moment):
                raise QueueError(
                    "Bookings can only be cancelled online up to 2 hours before the slot. "
                    "Please ask the front desk."
                )
        _change_status(appointment, S.CANCELLED)
        appointment.cancelled_at = moment
        appointment.save(update_fields=["status", "cancelled_at"])
    return appointment
