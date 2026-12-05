"""Public web pages: home, privacy policy, terms, and account deletion (Google Play requires the last one
to work without the app)."""
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.core.cache import cache
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect

User = get_user_model()
DELETE_ATTEMPTS = 5  # per address, per 15 minutes


def _ctx(**extra):
    return {"game_name": settings.GAME_NAME, "operator": settings.OPERATOR_NAME,
            "support_email": settings.WORD_BATTLE.get("SUPPORT_EMAIL", ""), "updated": "5 December 2026", **extra}


def home(request):
    return render(request, "accounts/home.html", _ctx())


def privacy(request):
    return render(request, "accounts/privacy.html", _ctx())


def terms(request):
    return render(request, "accounts/terms.html", _ctx())


def _client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return forwarded.split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")


@never_cache
@csrf_protect
def delete_account(request):
    error = ""
    if request.method == "POST":
        key = f"delete-account:{_client_ip(request)}"
        attempts = cache.get(key, 0)
        if attempts >= DELETE_ATTEMPTS:
            error = "Too many attempts. Please wait 15 minutes and try again."
        else:
            cache.set(key, attempts + 1, 15 * 60)
            login = request.POST.get("login", "").strip()
            password = request.POST.get("password", "")
            if request.POST.get("confirm", "").strip() != "DELETE":
                error = 'Type DELETE in capitals to confirm.'
            else:
                username = login
                if "@" in login:
                    found = User.objects.filter(email__iexact=login).first()
                    username = found.get_username() if found else ""
                user = authenticate(request, username=username, password=password) if username else None
                if user is None:
                    error = "That username/email and password don't match an account."
                else:
                    from word_battle.services.privacy import delete_account as remove

                    remove(user)
                    cache.delete(key)
                    return render(request, "accounts/message.html", _ctx(
                        title="Account deleted",
                        message="Your account and personal data have been deleted. Thanks for playing."))
    return render(request, "accounts/delete_account.html", _ctx(error=error))
