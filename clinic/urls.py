from django.urls import path

from . import views

app_name = "clinic"

urlpatterns = [
    # Receptionist
    path("queue/", views.receptionist_queue, name="receptionist_queue"),
    path("queue/walk-in/", views.walk_in_create, name="walk_in_create"),
    path("queue/<int:pk>/check-in/", views.check_in, name="check_in"),
    path("queue/<int:pk>/no-show/", views.no_show, name="no_show"),
    # Doctor
    path("my-patients/", views.doctor_queue, name="doctor_queue"),
    path("my-patients/call-next/", views.call_next, name="call_next"),
    path("my-patients/<int:pk>/finish/", views.finish, name="finish"),
    # Patient
    path("my-queue/", views.my_queue, name="my_queue"),
    # Receptionist (any booking) or patient (own booking)
    path("appointments/<int:pk>/cancel/", views.cancel, name="cancel"),
]
