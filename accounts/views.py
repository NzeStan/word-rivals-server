"""Account endpoints: register, login (JWT), refresh, logout, email verification,
password reset, and Google / GitHub sign-in (see social.py). The game package
only needs request.user, so a host project may swap any of this out.
"""
from django.conf import settings
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.tokens import PasswordResetTokenGenerator, default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.shortcuts import render
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.cache import never_cache
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from . import social

User = get_user_model()


class AuthThrottle(AnonRateThrottle):
    scope = "auth"


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    def _make_hash_value(self, user, timestamp):
        return f"{user.pk}{timestamp}{user.email}{getattr(user, 'is_active', True)}{user.last_login}"


email_token = EmailVerificationTokenGenerator()


class RegisterSerializer(serializers.Serializer):
    username = serializers.RegexField(r"^[A-Za-z0-9_.]{3,30}$")
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate_username(self, v):
        if User.objects.filter(username__iexact=v).exists():
            raise serializers.ValidationError("That username is taken.")
        return v

    def validate_email(self, v):
        if User.objects.filter(email__iexact=v).exists():
            raise serializers.ValidationError("An account with this email exists.")
        return v.lower()

    def validate(self, attrs):
        password_validation.validate_password(attrs["password"], User(username=attrs["username"],
                                                                      email=attrs["email"]))
        return attrs


class SafeTokenRefreshSerializer(TokenRefreshSerializer):
    """simplejwt raises User.DoesNotExist (a 500) when the account was deleted; that's just an invalid token."""

    def validate(self, attrs):
        try:
            return super().validate(attrs)
        except User.DoesNotExist as exc:
            raise InvalidToken("This account no longer exists.") from exc


class SafeTokenRefreshView(TokenRefreshView):
    serializer_class = SafeTokenRefreshSerializer


def _tokens(user):
    refresh = RefreshToken.for_user(user)
    return {"refresh": str(refresh), "access": str(refresh.access_token)}


def _send_verification(user):
    if not user.email:
        return
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    link = f"{settings.FRONTEND_URL}/verify-email?uid={uid}&token={email_token.make_token(user)}"
    send_mail(f"Verify your {settings.GAME_NAME} account", f"Confirm your email: {link}",
              settings.DEFAULT_FROM_EMAIL, [user.email])


class RegisterView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AuthThrottle]

    def post(self, request):
        ser = RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = User.objects.create_user(**ser.validated_data)
        _send_verification(user)
        return Response({"user_id": str(user.pk), **_tokens(user)}, status=status.HTTP_201_CREATED)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            RefreshToken(request.data.get("refresh")).blacklist()
        except Exception:
            return Response({"error": {"code": "INVALID_TOKEN", "message": "Invalid refresh token."}}, status=400)
        return Response(status=status.HTTP_205_RESET_CONTENT)


def _user_from_uid(uid):
    try:
        return User.objects.get(pk=force_str(urlsafe_base64_decode(uid)))
    except (User.DoesNotExist, ValueError, TypeError, OverflowError):
        return None


def _verify_email(uid, token) -> bool:
    user = _user_from_uid(uid or "")
    if user is None or not email_token.check_token(user, token or ""):
        return False
    from word_battle.services.players import profile_for

    profile = profile_for(user)
    profile.extra = {**profile.extra, "email_verified": True}
    profile.save(update_fields=["extra", "updated_at"])
    return True


def _reset_password(user, password):
    """Validates, sets the password and logs out every device. Raises ValidationError when weak."""
    password_validation.validate_password(password, user)
    user.set_password(password)
    user.save(update_fields=["password"])
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

    BlacklistedToken.objects.bulk_create(
        [BlacklistedToken(token=t) for t in OutstandingToken.objects.filter(user=user, blacklistedtoken=None)],
        ignore_conflicts=True)


class VerifyEmailView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AuthThrottle]

    def post(self, request):
        if not _verify_email(request.data.get("uid"), request.data.get("token")):
            return Response({"error": {"code": "INVALID_TOKEN", "message": "Invalid or expired link."}}, status=400)
        return Response({"verified": True})


class ResendVerificationView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [AuthThrottle]

    def post(self, request):
        _send_verification(request.user)
        return Response(status=status.HTTP_202_ACCEPTED)


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AuthThrottle]

    def post(self, request):
        email = (request.data.get("email") or "").lower()
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            link = f"{settings.FRONTEND_URL}/reset-password?uid={uid}&token={default_token_generator.make_token(user)}"
            send_mail(f"Reset your {settings.GAME_NAME} password", f"Reset link: {link}",
                      settings.DEFAULT_FROM_EMAIL, [user.email])
        return Response(status=status.HTTP_202_ACCEPTED)  # same answer either way (no account enumeration)


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AuthThrottle]

    def post(self, request):
        user = _user_from_uid(request.data.get("uid", ""))
        if user is None or not default_token_generator.check_token(user, request.data.get("token", "")):
            return Response({"error": {"code": "INVALID_TOKEN", "message": "Invalid or expired link."}}, status=400)
        try:
            _reset_password(user, request.data.get("password", ""))
        except DjangoValidationError as exc:
            return Response({"error": {"code": "WEAK_PASSWORD", "message": " ".join(exc.messages)}}, status=400)
        return Response({"reset": True})


# ---- Google / GitHub ------------------------------------------------------------
class SocialProvidersView(APIView):
    """Which sign-in buttons the app should show."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response({"providers": social.enabled_providers()})


class SocialStartView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [AuthThrottle]

    def get(self, request, provider):
        redirect_uri = request.query_params.get("redirect_uri", "")
        if not social.redirect_allowed(redirect_uri):
            return _page(request, "That sign-in link is not allowed.", status=400)
        if provider not in social.enabled_providers():
            return social.AppRedirect(social.with_params(redirect_uri, error="not_configured"))
        return social.AppRedirect(social.authorize_url(request, provider, redirect_uri))


class SocialCallbackView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, provider):
        state = social.take_state(request.query_params.get("state", ""))
        if state is None or state["provider"] != provider:
            return _page(request, "This sign-in expired. Go back to the app and try again.", status=400)
        back = state["redirect_uri"]
        if request.query_params.get("error"):
            return social.AppRedirect(social.with_params(back, error="cancelled"))
        try:
            identity = social.fetch_identity(request, provider, request.query_params.get("code", ""),
                                             state["verifier"])
            user, created = social.user_for_identity(provider, identity)
        except social.SocialError as exc:
            return social.AppRedirect(social.with_params(back, error=exc.code))
        return social.AppRedirect(social.with_params(back, code=social.issue_login_code(user, created)))


class SocialExchangeView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [AuthThrottle]

    def post(self, request):
        data = social.redeem_login_code(str(request.data.get("code") or ""))
        user = User.objects.filter(pk=data["user_id"], is_active=True).first() if data else None
        if user is None:
            return Response({"error": {"code": "INVALID_CODE", "message": "This sign-in expired. Try again."}},
                            status=400)
        return Response({"user_id": str(user.pk), "created": data["created"], **_tokens(user)})


class GoogleIdTokenView(APIView):
    """For native Google Sign-In: POST {"id_token": "..."}."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [AuthThrottle]

    def post(self, request):
        audiences = [a for a in [social.credentials("google")[0], *settings.GOOGLE_ID_TOKEN_AUDIENCES] if a]
        if not audiences:
            return Response({"error": {"code": "NOT_CONFIGURED", "message": "Google sign-in is not set up."}},
                            status=400)
        try:
            identity = social.google_identity(str(request.data.get("id_token") or ""), audiences)
            user, created = social.user_for_identity("google", identity)
        except social.SocialError as exc:
            return Response({"error": {"code": exc.code.upper(), "message": exc.message}}, status=400)
        return Response({"user_id": str(user.pk), "created": created, **_tokens(user)})


# ---- pages that email links open --------------------------------------------------
def _page(request, message, *, title="", status=200, **ctx):
    return render(request, "accounts/message.html", {"title": title or settings.GAME_NAME, "message": message,
                                                     "game_name": settings.GAME_NAME, **ctx}, status=status)


def _app_link(path, **params):
    from urllib.parse import urlencode

    return f"{settings.APP_SCHEME}://{path}?{urlencode(params)}" if settings.APP_SCHEME else ""


@never_cache
def verify_email_page(request):
    if _verify_email(request.GET.get("uid"), request.GET.get("token")):
        return _page(request, "Your email is confirmed. You can close this page and keep playing.",
                     title="Email confirmed",
                     app_link=f"{settings.APP_SCHEME}://" if settings.APP_SCHEME else "")
    return _page(request, "This link is invalid or has expired. Ask the app for a new one.",
                 title="Link expired", status=400)


@never_cache
def reset_password_page(request):
    uid, token = request.GET.get("uid", ""), request.GET.get("token", "")
    user = _user_from_uid(uid)
    if user is None or not default_token_generator.check_token(user, token):
        return _page(request, "This reset link is invalid or has expired. Request a new one from the app.",
                     title="Link expired", status=400)
    error = ""
    if request.method == "POST":
        pw1, pw2 = request.POST.get("password", ""), request.POST.get("password2", "")
        if pw1 != pw2:
            error = "The two passwords do not match."
        else:
            try:
                _reset_password(user, pw1)
                return _page(request, "Your password is changed. Sign in with it in the app.",
                             title="Password changed")
            except DjangoValidationError as exc:
                error = " ".join(exc.messages)
    return render(request, "accounts/reset_password.html", {
        "game_name": settings.GAME_NAME, "error": error,
        "app_link": _app_link("reset-password", uid=uid, token=token)})


# ---- OpenAPI annotations ------------------------------------------------------
from drf_spectacular.types import OpenApiTypes  # noqa: E402
from drf_spectacular.utils import extend_schema, extend_schema_view, inline_serializer  # noqa: E402

_uid_token = {"uid": serializers.CharField(), "token": serializers.CharField()}
extend_schema_view(post=extend_schema(request=RegisterSerializer, responses={201: OpenApiTypes.OBJECT},
                                      tags=["auth"]))(RegisterView)
extend_schema_view(post=extend_schema(request=inline_serializer("Logout", {"refresh": serializers.CharField()}),
                                      responses={205: None}, tags=["auth"]))(LogoutView)
extend_schema_view(post=extend_schema(request=inline_serializer("VerifyEmail", _uid_token),
                                      responses=OpenApiTypes.OBJECT, tags=["auth"]))(VerifyEmailView)
extend_schema_view(post=extend_schema(request=None, responses={202: None}, tags=["auth"]))(ResendVerificationView)
extend_schema_view(post=extend_schema(request=inline_serializer("PasswordReset", {"email": serializers.EmailField()}),
                                      responses={202: None}, tags=["auth"]))(PasswordResetRequestView)
extend_schema_view(post=extend_schema(
    request=inline_serializer("PasswordResetConfirm", {**_uid_token, "password": serializers.CharField()}),
    responses=OpenApiTypes.OBJECT, tags=["auth"]))(PasswordResetConfirmView)
extend_schema_view(get=extend_schema(responses=OpenApiTypes.OBJECT, tags=["auth"]))(SocialProvidersView)
extend_schema_view(get=extend_schema(responses={302: None}, tags=["auth"],
                                     description="Open in a browser; ends at redirect_uri?code=..."))(SocialStartView)
extend_schema_view(get=extend_schema(responses={302: None}, tags=["auth"]))(SocialCallbackView)
extend_schema_view(post=extend_schema(request=inline_serializer("SocialExchange", {"code": serializers.CharField()}),
                                      responses=OpenApiTypes.OBJECT, tags=["auth"]))(SocialExchangeView)
extend_schema_view(post=extend_schema(
    request=inline_serializer("GoogleIdToken", {"id_token": serializers.CharField()}),
    responses=OpenApiTypes.OBJECT, tags=["auth"]))(GoogleIdTokenView)
