from django.urls import path
from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("booking/<int:booking_id>/complete/", views.complete_booking, name="manager_complete_booking"),
    path("booking/<int:booking_id>/cancel/", views.cancel_booking, name="manager_cancel_booking"),
]
