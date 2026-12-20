from django.urls import path

from . import api

app_name = "appointments_api"

urlpatterns = [
    path(
        "appointments/",
        api.AppointmentCollectionAPIView.as_view(),
        name="appointment_list",
    ),
    path(
        "appointments/<uuid:public_id>/",
        api.AppointmentDetailAPIView.as_view(),
        name="appointment_detail",
    ),
    path(
        "appointments/<uuid:public_id>/remind/",
        api.AppointmentReminderAPIView.as_view(),
        name="appointment_remind",
    ),
    path(
        "services/",
        api.ServiceCollectionAPIView.as_view(),
        name="service_list",
    ),
    path(
        "services/<int:pk>/",
        api.ServiceDetailAPIView.as_view(),
        name="service_detail",
    ),
    path(
        "professionals/",
        api.ProfessionalCollectionAPIView.as_view(),
        name="professional_list",
    ),
    path(
        "professionals/<int:pk>/",
        api.ProfessionalDetailAPIView.as_view(),
        name="professional_detail",
    ),
    path(
        "availabilities/",
        api.AvailabilityCollectionAPIView.as_view(),
        name="availability_list",
    ),
    path(
        "availabilities/<int:pk>/",
        api.AvailabilityDetailAPIView.as_view(),
        name="availability_detail",
    ),
]
