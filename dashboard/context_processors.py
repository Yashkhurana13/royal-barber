from django.conf import settings


def demo_mode(request):
    return {"DEMO_MODE": bool(settings.DEMO_MODE)}
