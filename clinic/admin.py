from django.contrib import admin

from .models import Appointment, Doctor, DoctorSchedule, Patient


class DoctorScheduleInline(admin.TabularInline):
    model = DoctorSchedule
    extra = 0


@admin.register(Doctor)
class DoctorAdmin(admin.ModelAdmin):
    """Receptionists set up doctors and their weekly schedules here (SDD F1/F2)."""

    list_display = ("__str__", "license_no", "user")
    search_fields = ("first_name", "last_name", "license_no")
    inlines = [DoctorScheduleInline]


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ("full_name", "sex", "birth_date", "contact_no", "user", "no_show_count", "blocked_until")
    search_fields = ("first_name", "last_name", "contact_no")


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("appointment_date", "queue_no", "patient", "doctor", "type", "status", "slot_time")
    list_filter = ("appointment_date", "status", "type", "doctor")
    list_select_related = ("patient", "doctor")
    search_fields = ("patient__first_name", "patient__last_name")
    # Status and queue numbers only change through the queue pages, which enforce
    # BR-11 and BR-15. Editing them here would skip those rules.
    readonly_fields = ("queue_no", "status", "cancelled_at", "created_at")
