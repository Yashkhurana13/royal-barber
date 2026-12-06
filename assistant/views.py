import json
import logging
import time

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from google import genai

from dashboard.context_processors import salon_details

from .prompt import build_prompt

logger = logging.getLogger(__name__)
_client = None


def get_client():
    global _client
    if _client is None:
        _client = genai.Client(api_key=settings.GEMINI_API_KEY)
    return _client


@require_POST
def ask_ai(request):
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        data = None
    msg = data.get("message") if isinstance(data, dict) else None
    if not isinstance(msg, str) or not msg.strip() or len(msg) > 500:
        return JsonResponse({
            "success": False, "answer": "Please enter a message of 1 to 500 characters.",
        }, status=400)
    now = time.time()
    requests = [stamp for stamp in request.session.get("assistant_requests", [])
                if now - stamp < 3600]
    if len(requests) >= 20:
        return JsonResponse({
            "success": False, "answer": "Too many messages. Please try again later.",
        }, status=429)
    request.session["assistant_requests"] = [*requests, now]
    if not settings.GEMINI_API_KEY:
        return JsonResponse({
            "success": True,
            "answer": f"Please contact us directly at {salon_details(request)['salon_phone']} for salon details and bookings.",
        })
    try:
        response = get_client().models.generate_content(
            model=settings.GEMINI_MODEL, contents=build_prompt(msg),
            config={"temperature": 0},
        )
        return JsonResponse({"success": True, "answer": response.text.strip()})
    except Exception:
        logger.exception("Assistant generation failed")
        return JsonResponse({
            "success": False,
            "answer": "Sorry, the assistant is unavailable. Please contact us for help.",
        })
