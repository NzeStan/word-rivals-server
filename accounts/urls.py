from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView

from . import pages, views

urlpatterns = [
    path("register/", views.RegisterView.as_view()),
    path("token/", TokenObtainPairView.as_view(throttle_classes=[views.AuthThrottle])),
    path("token/refresh/", views.SafeTokenRefreshView.as_view()),
    path("logout/", views.LogoutView.as_view()),
    path("verify-email/", views.VerifyEmailView.as_view()),
    path("verify-email/resend/", views.ResendVerificationView.as_view()),
    path("password-reset/", views.PasswordResetRequestView.as_view()),
    path("password-reset/confirm/", views.PasswordResetConfirmView.as_view()),
    path("social/providers/", views.SocialProvidersView.as_view()),
    path("social/exchange/", views.SocialExchangeView.as_view()),
    path("social/google/token/", views.GoogleIdTokenView.as_view()),
    path("social/<str:provider>/start/", views.SocialStartView.as_view()),
    path("social/<str:provider>/callback/", views.SocialCallbackView.as_view()),
]

# Plain web pages opened from email links (mounted at /account/ by config.urls).
page_urlpatterns = [
    path("verify-email", views.verify_email_page, name="verify-email-page"),
    path("reset-password", views.reset_password_page, name="reset-password-page"),
]

# Public site pages (mounted at the root by config.urls). Use these links in the Play Console.
site_urlpatterns = [
    path("", pages.home, name="home"),
    path("privacy", pages.privacy, name="privacy"),
    path("terms", pages.terms, name="terms"),
    path("delete-account", pages.delete_account, name="delete-account"),
]
