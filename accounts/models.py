from django.conf import settings
from django.db import models


class SocialAccount(models.Model):
    """A Google or GitHub identity linked to a user."""
    PROVIDERS = [("google", "Google"), ("github", "GitHub")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="social_accounts")
    provider = models.CharField(max_length=20, choices=PROVIDERS)
    uid = models.CharField(max_length=200)
    email = models.EmailField(blank=True)
    extra = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_login_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["provider", "uid"], name="accounts_social_unique")]

    def __str__(self):
        return f"{self.provider}:{self.uid} -> {self.user}"
