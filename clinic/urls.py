from django.urls import path

from . import views

app_name = "clinic"

urlpatterns = [
    # Receptionist
    path("queue/", views.receptionist_queue, name="receptionist_queue"),
    path("queue/walk-in/", views.walk_in_create, name="walk_in_create"),
    path("queue/<int:pk>/check-in/", views.check_in, name="check_in"),
    # Doctor
    path("my-patients/", views.doctor_queue, name="doctor_queue"),
    # Patient
    path("my-queue/", views.my_queue, name="my_queue"),
]
