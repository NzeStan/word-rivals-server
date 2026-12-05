"""Sign in with Google or GitHub, for the app and any web client.

Flow (no secret ever reaches the client):
  1. The app opens  GET /api/v1/auth/social/<provider>/start/?redirect_uri=wordrivals://auth  in a browser.
  2. The server sends the browser to the provider, which returns to /callback/.
  3. The server finds or creates the user and sends the browser to
     redirect_uri?code=<one-time code>   (or ?error=<reason>).
  4. The app POSTs the code to /api/v1/auth/social/exchange/ and gets the usual JWT pair.

Apps that already have a Google ID token (native Google Sign-In) can POST it to
/api/v1/auth/social/google/token/ instead.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import re
import secrets
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect

from .models import SocialAccount

logger = logging.getLogger("accounts")
User = get_user_model()
STATE_TTL = 600
CODE_TTL = 120


class SocialError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


class AppRedirect(HttpResponseRedirect):
    """Django only allows http(s)/ftp redirects by default; apps need their own scheme."""

    @property
    def allowed_schemes(self):
        return ["http", "https", *getattr(settings, "SOCIAL_AUTH_APP_SCHEMES", [])]


# ---------------------------------------------------------------------------
# providers
# ---------------------------------------------------------------------------
PROVIDERS = {
    "google": {
        "authorize": "https://accounts.google.com/o/oauth2/v2/auth",
        "token": "https://oauth2.googleapis.com/token",
        "scope": "openid email profile",
        "pkce": True,
    },
    "github": {
        "authorize": "https://github.com/login/oauth/authorize",
        "token": "https://github.com/login/oauth/access_token",
        "scope": "read:user user:email",
        "pkce": False,
    },
}


def credentials(provider: str) -> tuple[str, str]:
    cfg = getattr(settings, "SOCIAL_AUTH", {}).get(provider) or {}
    return cfg.get("CLIENT_ID", ""), cfg.get("CLIENT_SECRET", "")


def enabled_providers() -> list[str]:
    return [p for p in PROVIDERS if all(credentials(p))]


def callback_url(request, provider: str) -> str:
    base = getattr(settings, "PUBLIC_URL", "").rstrip("/")
    path = f"/api/v1/auth/social/{provider}/callback/"
    return f"{base}{path}" if base else request.build_absolute_uri(path)


def redirect_allowed(uri: str) -> bool:
    return bool(uri) and any(uri.startswith(prefix) for prefix in settings.SOCIAL_AUTH_REDIRECT_URIS)


def with_params(uri: str, **params) -> str:
    return uri + ("&" if "?" in uri else "?") + urlencode({k: v for k, v in params.items() if v is not None})


def authorize_url(request, provider: str, redirect_uri: str) -> str:
    client_id, _ = credentials(provider)
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    cache.set(f"social:state:{state}", {"provider": provider, "redirect_uri": redirect_uri, "verifier": verifier},
              STATE_TTL)
    p = PROVIDERS[provider]
    params = {"client_id": client_id, "redirect_uri": callback_url(request, provider), "response_type": "code",
              "scope": p["scope"], "state": state}
    if p["pkce"]:
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        params.update(code_challenge=challenge, code_challenge_method="S256", prompt="select_account")
    if provider == "github":
        params["allow_signup"] = "true"
    return f"{p['authorize']}?{urlencode(params)}"


def take_state(state: str) -> dict | None:
    key = f"social:state:{state}"
    data = cache.get(key)
    if data is None or not cache.delete(key):  # single use
        return None
    return data


def fetch_identity(request, provider: str, code: str, verifier: str) -> dict:
    """Swap the provider's code for a verified identity: {uid, email, email_verified, name, avatar, login}."""
    client_id, client_secret = credentials(provider)
    data = {"client_id": client_id, "client_secret": client_secret, "code": code,
            "redirect_uri": callback_url(request, provider), "grant_type": "authorization_code"}
    if PROVIDERS[provider]["pkce"]:
        data["code_verifier"] = verifier
    try:
        resp = requests.post(PROVIDERS[provider]["token"], data=data, headers={"Accept": "application/json"},
                             timeout=10)
        token = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise SocialError("provider_error", "Could not reach the sign-in provider.") from exc
    if provider == "google":
        if "id_token" not in token:
            raise SocialError("provider_error", token.get("error_description") or "Google sign-in failed.")
        return google_identity(token["id_token"], [client_id])
    access = token.get("access_token")
    if not access:
        raise SocialError("provider_error", token.get("error_description") or "GitHub sign-in failed.")
    return github_identity(access)


def google_identity(id_token: str, audiences: list[str]) -> dict:
    from google.auth.transport.requests import Request
    from google.oauth2 import id_token as google_id_token

    claims = None
    for aud in [a for a in audiences if a]:
        try:
            claims = google_id_token.verify_oauth2_token(id_token, Request(), aud)
            break
        except ValueError:
            continue
    if claims is None or claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise SocialError("invalid_token", "That Google sign-in could not be verified.")
    return {"uid": claims["sub"], "email": (claims.get("email") or "").lower(),
            "email_verified": bool(claims.get("email_verified")), "name": claims.get("name") or "",
            "avatar": claims.get("picture") or "", "login": ""}


def github_identity(access_token: str) -> dict:
    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    try:
        user = requests.get("https://api.github.com/user", headers=headers, timeout=10).json()
        emails = requests.get("https://api.github.com/user/emails", headers=headers, timeout=10).json()
    except (requests.RequestException, ValueError) as exc:
        raise SocialError("provider_error", "Could not reach GitHub.") from exc
    if "id" not in user:
        raise SocialError("provider_error", "GitHub sign-in failed.")
    verified = [e for e in emails if isinstance(e, dict) and e.get("verified")] if isinstance(emails, list) else []
    primary = next((e for e in verified if e.get("primary")), verified[0] if verified else None)
    return {"uid": str(user["id"]), "email": (primary or {}).get("email", "").lower(),
            "email_verified": primary is not None, "name": user.get("name") or "",
            "avatar": user.get("avatar_url") or "", "login": user.get("login") or ""}


# ---------------------------------------------------------------------------
# users
# ---------------------------------------------------------------------------
def _username_from(identity: dict) -> str:
    raw = identity.get("login") or identity.get("name") or identity.get("email", "").split("@")[0] or "player"
    base = re.sub(r"[^A-Za-z0-9_.]", "", raw.replace(" ", "_"))[:24] or "player"
    if len(base) < 3:
        base = f"{base}player"
    name, n = base, 1
    while User.objects.filter(username__iexact=name).exists():
        n += 1
        name = f"{base[:24]}{n}"
    return name


def _set_display_name(user, identity: dict):
    from word_battle.models import PlayerProfile
    from word_battle.services.players import profile_for

    profile = profile_for(user)
    wanted = (identity.get("name") or identity.get("login") or "").strip()[:40]
    changed = False
    if len(wanted) >= 3 and not PlayerProfile.objects.filter(display_name__iexact=wanted).exclude(
            pk=profile.pk).exists():
        profile.display_name, changed = wanted, True
    if identity.get("email_verified"):
        profile.extra = {**profile.extra, "email_verified": True}
        changed = True
    if identity.get("avatar"):
        profile.extra = {**profile.extra, "avatar_url": identity["avatar"]}
        changed = True
    if changed:
        profile.save(update_fields=["display_name", "extra", "updated_at"])


def user_for_identity(provider: str, identity: dict) -> tuple:
    """Returns (user, created). Links by verified email to an existing account."""
    with transaction.atomic():
        link = SocialAccount.objects.select_related("user").filter(provider=provider, uid=identity["uid"]).first()
        if link:
            link.email = identity.get("email") or link.email
            link.extra = {k: identity.get(k) for k in ("name", "avatar", "login")}
            link.save(update_fields=["email", "extra", "last_login_at"])
            user, created = link.user, False
        else:
            user = None
            if identity.get("email") and identity.get("email_verified"):
                user = User.objects.filter(email__iexact=identity["email"]).order_by("pk").first()
            created = user is None
            if created:
                user = User(username=_username_from(identity), email=identity.get("email", ""))
                user.set_unusable_password()
                try:
                    with transaction.atomic():
                        user.save()
                except IntegrityError:  # username race: try once more
                    user.username = _username_from(identity)
                    user.save()
            SocialAccount.objects.create(user=user, provider=provider, uid=identity["uid"],
                                         email=identity.get("email", ""),
                                         extra={k: identity.get(k) for k in ("name", "avatar", "login")})
        if not user.is_active:
            raise SocialError("account_disabled", "This account is disabled.")
        if created:
            _set_display_name(user, identity)
        elif identity.get("email_verified"):
            from word_battle.services.players import profile_for

            profile = profile_for(user)
            if not profile.extra.get("email_verified"):
                profile.extra = {**profile.extra, "email_verified": True}
                profile.save(update_fields=["extra", "updated_at"])
    return user, created


def issue_login_code(user, created: bool) -> str:
    code = secrets.token_urlsafe(32)
    cache.set(f"social:login:{code}", {"user_id": user.pk, "created": created}, CODE_TTL)
    return code


def redeem_login_code(code: str) -> dict | None:
    key = f"social:login:{code}"
    data = cache.get(key)
    if data is None or not cache.delete(key):
        return None
    return data
