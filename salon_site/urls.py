"""
URL configuration for salon_site project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib.auth import views as auth_views
from django.contrib import admin
from django.urls import path, include
from .views import AjaxPasswordResetView
from manager.views import add_service,add_staff
from booking.views import view_cart
from mybooking.views import my_bookings
from django.conf import settings
from django.views.static import serve
urlpatterns = [
    path("admin/", admin.site.urls),
    path("user/", include("user.urls")),
    path("cart", view_cart, name="view_cart"),
    path("cart/", include("booking.urls")),
    path("booking", my_bookings, name="my_bookings"),
    path("booking/", include("mybooking.urls")),
    path("payments/",include("payment.urls")),
    path("contact",include("contact.urls")),
    path("password-reset/", AjaxPasswordResetView.as_view(), name="password_reset"),
    path("password-reset/done/", auth_views.PasswordResetDoneView.as_view(template_name="password_reset_done.html"), name="password_reset_done"),
    path("reset/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(template_name="password_reset_confirm.html"), name="password_reset_confirm"),
    path("reset/done/", auth_views.PasswordResetCompleteView.as_view(template_name="password_reset_complete.html"), name="password_reset_complete"),
    path("dashboard/",include("manager.urls")),
    path('add-service/', add_service, name='add_service'),
    path('add-staff/', add_staff, name='add_staff'),
    path("ai/", include("assistant.urls")),
    path("", include("dashboard.urls")),  
]
if settings.DEBUG or settings.DEMO_MODE:
    urlpatterns += [
        path(f"{settings.MEDIA_URL.lstrip('/')}<path:path>", serve, {"document_root": settings.MEDIA_ROOT}),
    ]
