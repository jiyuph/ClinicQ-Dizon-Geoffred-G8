from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from clinic.models import Appointment

from .decorators import role_required
from .forms import LoginForm, ProfileForm, RegistrationForm
from .models import User


# ---------- Registration ----------

def register(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    if request.method == "POST":
        form = RegistrationForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Your account was created. You can now log in.")
            return redirect("accounts:login")
        messages.error(request, "Please fix the errors below.")
    else:
        form = RegistrationForm()

    return render(request, "accounts/register.html", {"form": form})


# ---------- Login / Logout ----------

class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, f"Welcome back, {self.request.user.first_name or self.request.user.username}!")
        return response


class LogoutView(auth_views.LogoutView):
    """Logs out on POST only (Django default) and ends the session."""

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        messages.info(request, "You have been logged out.")
        return response


# ---------- Dashboards ----------

@login_required
def dashboard(request):
    """Sends each user to the dashboard for their role."""
    return redirect(request.user.dashboard_url_name)


@role_required(User.Role.PATIENT)
def patient_dashboard(request):
    patient = getattr(request.user, "patient_profile", None)
    today_appt = None
    if patient is not None:
        today_appt = (
            patient.appointments.select_related("doctor")
            .filter(appointment_date=timezone.localdate(), status__in=Appointment.ACTIVE_STATUSES)
            .first()
        )
    return render(request, "accounts/dashboards/patient.html", {"today_appt": today_appt})


@role_required(User.Role.RECEPTIONIST)
def receptionist_dashboard(request):
    counts = {
        "patients": User.objects.filter(role=User.Role.PATIENT).count(),
        "doctors": User.objects.filter(role=User.Role.DOCTOR).count(),
        "receptionists": User.objects.filter(role=User.Role.RECEPTIONIST).count(),
    }
    recent_patients = User.objects.filter(role=User.Role.PATIENT).order_by("-date_joined")[:5]
    today = Appointment.objects.filter(appointment_date=timezone.localdate())
    queue_counts = {
        "waiting": today.filter(status=Appointment.Status.WAITING).count(),
        "booked": today.filter(status=Appointment.Status.BOOKED).count(),
    }
    return render(
        request,
        "accounts/dashboards/receptionist.html",
        {"counts": counts, "recent_patients": recent_patients, "queue_counts": queue_counts},
    )


@role_required(User.Role.DOCTOR)
def doctor_dashboard(request):
    doctor = getattr(request.user, "doctor_profile", None)
    queue_counts = None
    if doctor is not None:
        today = doctor.appointments.filter(appointment_date=timezone.localdate())
        queue_counts = {
            "waiting": today.filter(status=Appointment.Status.WAITING).count(),
            "serving": today.filter(status=Appointment.Status.IN_CONSULTATION).count(),
        }
    return render(request, "accounts/dashboards/doctor.html", {"queue_counts": queue_counts})


# ---------- Profile ----------
# Both views only ever use request.user, so there is no URL that can
# point at someone else's profile.

@login_required
def profile(request):
    return render(request, "accounts/profile.html", {"profile_user": request.user})


@login_required
def profile_edit(request):
    if request.method == "POST":
        form = ProfileForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Your profile was updated.")
            return redirect("accounts:profile")
        messages.error(request, "Please fix the errors below.")
    else:
        form = ProfileForm(instance=request.user)

    return render(request, "accounts/profile_edit.html", {"form": form})
