from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User

from . import queue
from .forms import WalkInForm
from .models import Appointment, Doctor, DoctorSchedule


def _doctors_on_duty_today(today):
    """Doctors with an active schedule today (BR-10 is re-checked on submit)."""
    day = DoctorSchedule.day_code(today)
    if day is None:
        return Doctor.objects.none()
    return Doctor.objects.filter(schedules__day_of_week=day, schedules__is_active=True).distinct()


# ---------- Receptionist ----------

@role_required(User.Role.RECEPTIONIST)
def receptionist_queue(request):
    """F4: today's queue for every doctor on duty."""
    moment = queue.now_local()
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
            patient = form.get_or_create_patient()
            try:
                appt = queue.add_walk_in(
                    patient=patient, doctor=form.cleaned_data["doctor"], booked_by=request.user, moment=moment
                )
            except queue.QueueError as error:
                # A brand-new patient record is kept; it can be picked next time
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
    appt = get_object_or_404(Appointment, pk=pk)
    try:
        queue.check_in(appt)
    except queue.QueueError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"{appt.patient} is checked in as number {appt.queue_no}.")
    return redirect("clinic:receptionist_queue")


# ---------- Doctor ----------

@role_required(User.Role.DOCTOR)
def doctor_queue(request):
    """F4: a doctor sees only their own queue for today."""
    doctor = getattr(request.user, "doctor_profile", None)
    if doctor is None:
        return render(request, "clinic/doctor_queue.html", {"not_set_up": True})
    moment = queue.now_local()
    data = queue.doctor_queue(doctor, moment.date(), moment)
    return render(request, "clinic/doctor_queue.html", {"q": data, "today": moment.date()})


# ---------- Patient ----------

@role_required(User.Role.PATIENT)
def my_queue(request):
    """F4: a patient sees their own queue number and status, and their past visits."""
    patient = getattr(request.user, "patient_profile", None)
    context = {"patient": patient, "today_appt": None, "history": []}
    if patient is not None:
        moment = queue.now_local()
        appts = patient.appointments.select_related("doctor")
        today_appt = appts.filter(
            appointment_date=moment.date(), status__in=Appointment.ACTIVE_STATUSES
        ).first()
        context.update(
            today_appt=today_appt,
            position=queue.position_in_queue(today_appt, moment) if today_appt else None,
            history=appts.order_by("-appointment_date", "-created_at"),
        )
    return render(request, "clinic/my_queue.html", context)
