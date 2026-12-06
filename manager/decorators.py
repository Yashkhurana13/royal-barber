"""Authorization for salon management views."""
from functools import wraps

from django.http import HttpResponseForbidden
from django.shortcuts import redirect


def staff_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("/")
        if not request.user.is_staff:
            return HttpResponseForbidden()
        return view(request, *args, **kwargs)

    return wrapped
