from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User

from . import queue, status
from .forms import WalkInForm
from .models import Appointment, Doctor, DoctorSchedule


def _doctors_on_duty_today(today):
    """Doctors with an active schedule today (BR-10 is re-checked on submit)."""
    day = DoctorSchedule.day_code(today)
    if day is None:
        return Doctor.objects.none()
    return Doctor.objects.filter(schedules__day_of_week=day, schedules__is_active=True).distinct()


# ---------- Receptionist ----------

def _apply_no_show_rule(request, moment):
    """BR-13 runs whenever a queue screen is opened, so the queue is never stale."""
    marked = status.mark_overdue_no_shows(moment)
    if marked and request.user.is_receptionist:
        messages.info(request, f"{marked} booking{'s' if marked != 1 else ''} marked as no-show (15 minutes past the slot).")


@role_required(User.Role.RECEPTIONIST)
def receptionist_queue(request):
    """F4: today's queue for every doctor on duty."""
    moment = queue.now_local()
    _apply_no_show_rule(request, moment)
    today = moment.date()
    queues = [queue.doctor_queue(d, today, moment) for d in _doctors_on_duty_today(today)]
    return render(request, "clinic/receptionist_queue.html", {"queues": queues, "today": today})


@role_required(User.Role.RECEPTIONIST)
def walk_in_create(request):
    """F4: register a walk-in (new or existing patient) and give them a queue number."""
    moment = queue.now_local()
    doctors = _doctors_on_duty_today(moment.date())

    if request.method == "POST":
        form = WalkInForm(request.POST, doctors=doctors)
        if form.is_valid():
            try:
                # ISS-01: the new patient and the walk-in are saved together. If a
                # business rule refuses the walk-in, the new patient is rolled back too.
                with transaction.atomic():
                    patient = form.get_or_create_patient()
                    appt = queue.add_walk_in(
                        patient=patient, doctor=form.cleaned_data["doctor"], booked_by=request.user, moment=moment
                    )
            except queue.QueueError as error:
                form.add_error(None, str(error))
            else:
                messages.success(
                    request, f"{patient} was added to {appt.doctor}'s queue as number {appt.queue_no}."
                )
                return redirect("clinic:receptionist_queue")
        messages.error(request, "The walk-in was not added. Please fix the errors below.")
    else:
        form = WalkInForm(doctors=doctors)

    return render(request, "clinic/walk_in_form.html", {"form": form, "has_doctors": doctors.exists()})


@require_POST
@role_required(User.Role.RECEPTIONIST)
def check_in(request, pk):
    """F4: a booked patient arrives and receives a queue number."""
    appt = get_object_or_404(Appointment.objects.select_related("patient", "doctor"), pk=pk)
    try:
        queue.check_in(appt)
    except queue.QueueError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"{appt.patient} is checked in as number {appt.queue_no}.")
    return redirect("clinic:receptionist_queue")


@require_POST
@role_required(User.Role.RECEPTIONIST)
def no_show(request, pk):
    """F5: mark a booked patient who did not arrive (BR-13, BR-14)."""
    appt = get_object_or_404(Appointment, pk=pk)
    try:
        status.mark_no_show(appt)
    except queue.QueueError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"{appt.patient} was marked as a no-show.")
    return redirect("clinic:receptionist_queue")


@require_POST
@login_required
def cancel(request, pk):
    """
    F5: Booked → Cancelled. Receptionists can cancel any booking. Patients
    can only find their own appointments (others give 404) and must cancel
    at least 2 hours ahead (BR-09). Doctors cannot cancel.
    """
    if request.user.is_receptionist:
        appt = get_object_or_404(Appointment, pk=pk)
        back = "clinic:receptionist_queue"
    elif request.user.is_patient:
        appt = get_object_or_404(Appointment, pk=pk, patient__user=request.user)
        back = "clinic:my_queue"
    else:
        raise PermissionDenied

    try:
        status.cancel(appt, request.user)
    except queue.QueueError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"The appointment on {appt.appointment_date:%b %d} was cancelled.")
    return redirect(back)


# ---------- Doctor ----------

@role_required(User.Role.DOCTOR)
def doctor_queue(request):
    """F4: a doctor sees only their own queue for today."""
    doctor = getattr(request.user, "doctor_profile", None)
    if doctor is None:
        return render(request, "clinic/doctor_queue.html", {"not_set_up": True})
    moment = queue.now_local()
    _apply_no_show_rule(request, moment)
    data = queue.doctor_queue(doctor, moment.date(), moment)
    return render(request, "clinic/doctor_queue.html", {"q": data, "today": moment.date()})


@require_POST
@role_required(User.Role.DOCTOR)
def call_next(request):
    """F5: the doctor calls the next patient into consultation."""
    doctor = get_object_or_404(Doctor, user=request.user)
    try:
        appt = status.call_next(doctor)
    except queue.QueueError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Now serving #{appt.queue_no} {appt.patient}.")
    return redirect("clinic:doctor_queue")


@require_POST
@role_required(User.Role.DOCTOR)
def finish(request, pk):
    """F5: the doctor ends the consultation. Only their own patients can be found."""
    doctor = get_object_or_404(Doctor, user=request.user)
    appt = get_object_or_404(Appointment, pk=pk, doctor=doctor)
    try:
        status.finish(appt, doctor)
    except queue.QueueError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Consultation with {appt.patient} is done.")
    return redirect("clinic:doctor_queue")


# ---------- Patient ----------

@role_required(User.Role.PATIENT)
def my_queue(request):
    """F4: a patient sees their own queue number and status, and their past visits."""
    patient = getattr(request.user, "patient_profile", None)
    context = {"patient": patient, "today_appt": None, "history": [], "today": queue.now_local().date()}
    if patient is not None:
        moment = queue.now_local()
        _apply_no_show_rule(request, moment)
        appts = patient.appointments.select_related("doctor")
        today_appt = appts.filter(
            appointment_date=moment.date(), status__in=Appointment.ACTIVE_STATUSES
        ).first()
        history = list(appts.order_by("-appointment_date", "-created_at"))
        for appt in history:
            appt.patient_can_cancel = status.can_patient_cancel(appt, moment)
        context.update(
            today_appt=today_appt,
            position=queue.position_in_queue(today_appt, moment) if today_appt else None,
            history=history,
        )
    return render(request, "clinic/my_queue.html", context)
