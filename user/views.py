import logging

from django.http import JsonResponse
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.hashers import make_password
from django.views.decorators.http import require_POST
from django.conf import settings
from . import otp
from .models import CustomUser
from .phone import normalize_phone

logger = logging.getLogger(__name__)


@require_POST
def usersignup(request):
    phone = normalize_phone(request.POST.get("phone", ""))
    email = request.POST.get("email")
    name = request.POST.get("username")
    password = request.POST.get("password")
    confirm_password = request.POST.get("confirm_password")

    if not phone or not password:
        return JsonResponse({"success": False, "error": "Phone and password required"})

    if password != confirm_password:
        return JsonResponse({"success": False, "error": "Passwords do not match"})
    if password and len(password) < 6:
        return JsonResponse(
            {"success": False, "error": "Password must be at least 6 characters"}
        )
    if password and len(password) > 20:
        return JsonResponse(
            {"success": False, "error": "Password must be at most 20 characters"}
        )
    if password and password.isspace():
        return JsonResponse(
            {"success": False, "error": "Password cannot be only spaces"}
        )

    if password and (
        not any(c.islower() for c in password)
        or not any(c.isupper() for c in password)
        or not any(c.isdigit() for c in password)
    ):
        return JsonResponse(
            {
                "success": False,
                "error": "Password must contain at least one lowercase letter, one uppercase letter, and one digit",
            }
        )
    if CustomUser.objects.filter(email=email).exists():
        return JsonResponse({"success": False, "error": "Email already registered"})

    if CustomUser.objects.filter(phone=phone).exists():
        return JsonResponse({"success": False, "error": "Phone already registered"})

    try:
        otp_code = otp.issue_otp(phone)
    except otp.OtpRateLimited:
        return JsonResponse(
            {
                "success": False,
                "error": "Too many OTP requests. Please try again later.",
            },
            status=429,
        )
    except Exception:
        logger.exception("Could not send signup OTP")
        return JsonResponse(
            {"success": False, "error": "Could not send OTP. Please try again."}
        )

    request.session["pending_user"] = {
        "phone": phone,
        "email": email,
        "name": name,
        "password": make_password(password),
    }

    data = {"success": True, "otp_required": True}
    if settings.OTP_BACKEND == "demo" and settings.DEMO_MODE:
        data["demo_otp"] = otp_code
    return JsonResponse(data)


@require_POST
def verify_otp(request):
    phone = normalize_phone(request.POST.get("phone", ""))
    code = request.POST.get("otp", "")
    pending_user = request.session.get("pending_user")
    if not pending_user or pending_user["phone"] != phone:
        return JsonResponse({"success": False, "error": "Session expired"})

    if not otp.verify_otp(phone, code):
        return JsonResponse({"success": False, "error": "Invalid or expired OTP"})

    user = CustomUser(
        phone=pending_user["phone"],
        email=pending_user["email"],
        name=pending_user["name"],
    )
    user.password = pending_user["password"]
    user.save()

    login(request, user)
    del request.session["pending_user"]

    return JsonResponse({"success": True})


@require_POST
def userlogin(request):
    phone = normalize_phone(request.POST.get("phone", ""))
    password = request.POST.get("password")

    if not phone or not password:
        return JsonResponse({"success": False, "error": "Phone and password required"})

    user = authenticate(request, username=phone, password=password)
    if user:
        login(request, user)
        return JsonResponse({"success": True})
    else:
        return JsonResponse({"success": False, "error": "Invalid credentials"})


@require_POST
def userlogout(request):
    logout(request)
    return JsonResponse({"success": True})


def current_user(request):
    return JsonResponse({"is_authenticated": request.user.is_authenticated})
