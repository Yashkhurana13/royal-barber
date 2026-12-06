
from django.urls import path
from mybooking import views

urlpatterns = [
    path('<int:booking_id>/cancel/', views.cancel_booking, name='cancel_booking'),
]
