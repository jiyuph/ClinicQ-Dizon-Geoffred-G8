"""
Daily queue logic (SDD feature F4). Business rules live here so that views
stay small and each rule can be tested directly.

Functions raise QueueError with a message that is safe to show the user.
"""

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from .models import Appointment, Doctor


class QueueError(Exception):
    """A business rule was broken. str(error) is shown to the user."""


def now_local():
    return timezone.localtime()


def has_active_appointment(patient, date):
    """BR-07: at most one Booked / Waiting / In Consultation appointment per day."""
    return Appointment.objects.filter(
        patient=patient, appointment_date=date, status__in=Appointment.ACTIVE_STATUSES
    ).exists()


def check_doctor_on_duty(doctor, moment):
    """BR-10: walk-ins are accepted only during the doctor's schedule hours that day."""
    schedule = doctor.schedule_for(moment.date())
    if schedule is None:
        raise QueueError(f"{doctor} has no clinic schedule today.")
    if not schedule.covers(moment.time()):
        raise QueueError(
            f"{doctor} only accepts walk-ins from {schedule.start_time:%I:%M %p} "
            f"to {schedule.end_time:%I:%M %p} today."
        )


def _next_queue_no(doctor, date):
    """
    BR-11: queue numbers start at 1 per doctor per day, in order of check-in.
    Callers lock the doctor row first, so two check-ins at the same moment
    cannot get the same number.
    """
    last = Appointment.objects.filter(doctor=doctor, appointment_date=date).aggregate(m=Max("queue_no"))["m"]
    return (last or 0) + 1


def _lock_doctor(doctor):
    Doctor.objects.select_for_update().get(pk=doctor.pk)


def lock_appointment(appointment):
    """
    Re-read the appointment from the database and lock its row until the
    surrounding transaction ends. Status rules are then checked against the
    current status, not a copy loaded earlier, so a double-click or two staff
    acting at once cannot move an appointment twice. Call inside
    transaction.atomic().
    """
    appointment.refresh_from_db(from_queryset=Appointment.objects.select_for_update())


CONFLICT_MESSAGE = (
    "This change conflicts with another appointment that was saved at the same time. "
    "Please refresh the page and try again."
)


def add_walk_in(*, patient, doctor, booked_by, moment=None):
    """F4: the receptionist adds a walk-in for today. Walk-ins start at Waiting."""
    moment = moment or now_local()
    today = moment.date()

    check_doctor_on_duty(doctor, moment)

    try:
        with transaction.atomic():
            _lock_doctor(doctor)
            # Checked after the lock, so a double-submitted form cannot slip through (BR-07)
            if has_active_appointment(patient, today):
                raise QueueError(f"{patient} already has an active appointment today.")
            return Appointment.objects.create(
                patient=patient,
                doctor=doctor,
                booked_by=booked_by,
                appointment_date=today,
                type=Appointment.Type.WALK_IN,
                status=Appointment.Status.WAITING,
                queue_no=_next_queue_no(doctor, today),
            )
    except IntegrityError:
        # The database constraints are the last line of defence (BR-07, BR-11)
        raise QueueError(CONFLICT_MESSAGE) from None


def check_in(appointment, moment=None):
    """F4: a booked patient arrives. Booked → Waiting, and they get a queue number."""
    moment = moment or now_local()

    if appointment.appointment_date != moment.date():
        raise QueueError("Patients can only be checked in on the day of their appointment.")

    with transaction.atomic():
        _lock_doctor(appointment.doctor)
        lock_appointment(appointment)
        if not appointment.can_change_to(Appointment.Status.WAITING):
            raise QueueError(f"This appointment is already {appointment.get_status_display()}.")
        appointment.status = Appointment.Status.WAITING
        appointment.queue_no = _next_queue_no(appointment.doctor, appointment.appointment_date)
        appointment.save(update_fields=["status", "queue_no"])
    return appointment


def call_order(waiting, moment=None):
    """
    BR-12: booked patients whose slot time has arrived go first (earliest slot
    first), then all other waiting patients by queue number.
    """
    moment = moment or now_local()

    def key(appt):
        slot_due = (
            appt.type == Appointment.Type.SCHEDULED
            and appt.appointment_date == moment.date()
            and appt.slot_time <= moment.time()
        )
        if slot_due:
            return (0, appt.slot_time.hour * 60 + appt.slot_time.minute, appt.queue_no)
        return (1, 0, appt.queue_no)

    return sorted(waiting, key=key)


def doctor_queue(doctor, date, moment=None):
    """Everything a queue screen needs for one doctor on one day."""
    appts = list(Appointment.objects.filter(doctor=doctor, appointment_date=date).select_related("patient"))
    by_status = {s: [a for a in appts if a.status == s] for s in Appointment.Status.values}
    S = Appointment.Status
    return {
        "doctor": doctor,
        "serving": by_status[S.IN_CONSULTATION],
        "waiting": call_order(by_status[S.WAITING], moment),
        "booked": sorted(by_status[S.BOOKED], key=lambda a: a.slot_time),
        "finished": by_status[S.DONE] + by_status[S.CANCELLED] + by_status[S.NO_SHOW],
    }


def position_in_queue(appointment, moment=None):
    """How many waiting patients will be called before this one (0 means next)."""
    if appointment.status != Appointment.Status.WAITING:
        return None
    waiting = Appointment.objects.filter(
        doctor=appointment.doctor,
        appointment_date=appointment.appointment_date,
        status=Appointment.Status.WAITING,
    )
    return [a.pk for a in call_order(waiting, moment)].index(appointment.pk)
