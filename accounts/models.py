import random
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class Profile(models.Model):
    """Extra fields on top of Django's built-in User (email verified flag etc)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    email_verified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Profile<{self.user.username}>"


class OTP(models.Model):
    PURPOSE_CHOICES = [
        ("signup", "Signup verification"),
        ("reset", "Password reset"),
    ]

    email = models.EmailField()
    code = models.CharField(max_length=6)
    purpose = models.CharField(max_length=10, choices=PURPOSE_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    is_used = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"OTP({self.email}, {self.purpose})"

    @staticmethod
    def generate_code():
        return f"{random.randint(0, 999999):06d}"

    @classmethod
    def create_for(cls, email, purpose, valid_minutes=10):
        # invalidate any older unused OTPs for the same email+purpose first
        cls.objects.filter(email=email, purpose=purpose, is_used=False).update(is_used=True)
        return cls.objects.create(
            email=email,
            code=cls.generate_code(),
            purpose=purpose,
            expires_at=timezone.now() + timedelta(minutes=valid_minutes),
        )

    def is_valid(self):
        return (not self.is_used) and timezone.now() <= self.expires_at
