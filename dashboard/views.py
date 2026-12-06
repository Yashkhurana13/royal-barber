from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from .context_processors import shop_hours
from .models import Service
# Create your views here.
from booking.models import CartItem

def home(request):
    services = Service.objects.all()
    cart_ids = set(CartItem.objects.filter(user=request.user).values_list("service_id", flat=True)) if request.user.is_authenticated else set()
    hours = shop_hours(request)
    now = timezone.localtime(timezone.now(), timezone.get_default_timezone()).time()
    return render(request, "home.html", {
        "services": services,
        "cart_ids": cart_ids,
        "shop_is_open": hours["shop_opens_at"] <= now < hours["shop_closes_at"],
        "shop_opens_today": now < hours["shop_opens_at"],
    })


def demo_login(request, role):
    roles = {"customer": ("+919000000001", "/"), "manager": ("+919000000002", "/dashboard/")}
    if not settings.DEMO_MODE or role not in roles:
        raise Http404
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    phone, destination = roles[role]
    user = get_object_or_404(
        get_user_model(), phone=phone, is_active=True,
        is_staff=role == "manager", is_superuser=False,
    )
    login(request, user)
    return redirect(destination)







