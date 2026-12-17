"""Sign-in with Firebase Authentication (Google provider, verified Gmail only).

The browser gets an ID token from Firebase. The server checks its signature and
claims before creating a Django session; nothing the browser says is trusted.
"""
import logging
import time

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST
from google.auth.exceptions import GoogleAuthError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

logger = logging.getLogger(__name__)
MAX_SIGN_IN_AGE = 300  # seconds: an old captured token cannot start a new session


def configured():
    return all([settings.FIREBASE_API_KEY, settings.FIREBASE_PROJECT_ID, settings.FIREBASE_AUTH_DOMAIN])


def verify_token(token):
    """Return the token's claims, or raise PermissionDenied with a reason for the user."""
    project = settings.FIREBASE_PROJECT_ID
    try:
        claims = id_token.verify_firebase_token(token, google_requests.Request(), audience=project)
    except (ValueError, GoogleAuthError) as exc:
        logger.warning("Rejected Firebase token: %s", exc)
        raise PermissionDenied("Sign-in could not be verified. Please try again.")
    if not claims or claims.get("iss") != f"https://securetoken.google.com/{project}" or not claims.get("sub"):
        raise PermissionDenied("Sign-in could not be verified. Please try again.")
    if claims.get("firebase", {}).get("sign_in_provider") != "google.com":
        raise PermissionDenied("Please sign in with Google.")
    email = claims.get("email", "").lower()
    if claims.get("email_verified") is not True or not email.endswith("@gmail.com"):
        raise PermissionDenied("Only verified @gmail.com accounts can sign in.")
    if time.time() - claims.get("auth_time", 0) > MAX_SIGN_IN_AGE:
        raise PermissionDenied("Sign-in expired. Please try again.")
    if settings.ALLOWED_EMAILS and email not in settings.ALLOWED_EMAILS | settings.STAFF_EMAILS:
        raise PermissionDenied("This Gmail account is not on the access list.")
    return claims


def user_for(claims):
    """Find or create the Django user for this Firebase account (keyed by its uid)."""
    email = claims["email"].lower()
    user, created = get_user_model().objects.get_or_create(username=claims["sub"], defaults={"email": email})
    if created:
        user.set_unusable_password()
    user.email = email
    user.first_name = claims.get("name", "")[:150]
    # The allowlist is authoritative on every Firebase sign-in, so removing an
    # address revokes its administrative role on the next authenticated session.
    user.is_staff = user.is_superuser = email in settings.STAFF_EMAILS
    user.save()
    if not user.is_active:
        raise PermissionDenied("This account has been disabled.")
    return user


@login_not_required
@ensure_csrf_cookie
def login_page(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    return render(request, "registration/login.html", {
        "configured": configured(),
        "firebase_config": {"apiKey": settings.FIREBASE_API_KEY, "authDomain": settings.FIREBASE_AUTH_DOMAIN,
                            "projectId": settings.FIREBASE_PROJECT_ID},
    })


@login_not_required
@require_POST
def firebase_login(request):
    try:
        if not configured():
            raise PermissionDenied("Firebase is not configured on the server.")
        token = request.POST.get("id_token", "")
        if not token or len(token) > 8192:
            return JsonResponse({"error": "Sign-in could not be verified. Please try again."}, status=400)
        login(request, user_for(verify_token(token)))
    except PermissionDenied as exc:
        return JsonResponse({"error": str(exc)}, status=403)
    return JsonResponse({"ok": True})
