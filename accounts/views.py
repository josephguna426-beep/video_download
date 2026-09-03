from django.contrib import messages
from django.contrib.auth import authenticate, login as django_login, logout as django_logout
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.conf import settings
from django.db.models import Q
from django.shortcuts import render, redirect
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken

from .models import OTP, Profile


def _send_otp_email(email, code, purpose):
    subject = "Your VideoSaver verification code" if purpose == "signup" else "Your VideoSaver password reset code"
    context = {"code": code, "purpose": purpose, "minutes": 10}

    text_body = render_to_string("accounts/emails/otp_email.txt", context)
    html_body = render_to_string("accounts/emails/otp_email.html", context)

    email_msg = EmailMultiAlternatives(subject, text_body, settings.DEFAULT_FROM_EMAIL, [email])
    email_msg.attach_alternative(html_body, "text/html")
    # Uses EMAIL_BACKEND (console backend in dev — the code is printed to the server log/terminal).
    email_msg.send(fail_silently=True)


def _issue_jwt_cookies(response, user):
    refresh = RefreshToken.for_user(user)
    access = refresh.access_token
    secure = not settings.DEBUG
    response.set_cookie("access_token", str(access), httponly=True, samesite="Lax", secure=secure)
    response.set_cookie("refresh_token", str(refresh), httponly=True, samesite="Lax", secure=secure)
    return response


def _clear_jwt_cookies(response):
    response.delete_cookie("access_token")
    response.delete_cookie("refresh_token")
    return response


# ─── SIGNUP ───────────────────────────────────────────────────────────────

def signup_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    error = ""
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        email    = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")
        confirm  = request.POST.get("confirm_password", "")

        # A previous signup attempt may have left a never-verified (is_active=False)
        # account behind (e.g. OTP email never arrived, or the user gave up before
        # entering the code). Clear it out so the retry isn't blocked and a fresh
        # OTP can be sent, instead of silently failing with "already exists".
        stale_user = User.objects.filter(email=email, is_active=False).first()
        if stale_user:
            stale_user.delete()

        if not username or not email or not password:
            error = "All fields are required."
        elif password != confirm:
            error = "Passwords do not match."
        elif User.objects.filter(username=username).exists():
            error = "That username is already taken."
        elif User.objects.filter(email=email).exists():
            error = "An account with that email already exists."
        else:
            try:
                validate_password(password)
            except ValidationError as e:
                error = " ".join(e.messages)

        if not error:
            user = User.objects.create_user(username=username, email=email, password=password, is_active=False)
            Profile.objects.create(user=user, email_verified=False)

            otp = OTP.create_for(email, "signup")
            _send_otp_email(email, otp.code, "signup")

            request.session["pending_signup_email"] = email
            messages.info(request, "We sent a 6-digit verification code to your email.")
            return redirect("verify_otp")

    return render(request, "accounts/signup.html", {"error": error})


# ─── OTP VERIFICATION (signup) ─────────────────────────────────────────────

def verify_otp_view(request):
    email = request.session.get("pending_signup_email", "")
    error = ""

    if not email:
        messages.error(request, "Nothing to verify — please sign up first.")
        return redirect("signup")

    if request.method == "POST":
        code = request.POST.get("code", "").strip()
        otp = OTP.objects.filter(email=email, purpose="signup", code=code).order_by("-created_at").first()

        if not otp or not otp.is_valid():
            error = "That code is invalid or has expired."
        else:
            otp.is_used = True
            otp.save(update_fields=["is_used"])

            user = User.objects.filter(email=email).first()
            if not user:
                error = "Account not found. Please sign up again."
            else:
                user.is_active = True
                user.save(update_fields=["is_active"])
                Profile.objects.update_or_create(user=user, defaults={"email_verified": True})

                django_login(request, user)
                request.session.pop("pending_signup_email", None)

                response = redirect("dashboard")
                _issue_jwt_cookies(response, user)
                messages.success(request, "Email verified! Welcome to VideoSaver.")
                return response

    return render(request, "accounts/verify_otp.html", {"error": error, "email": email, "purpose": "signup"})


def resend_otp_view(request):
    email = request.session.get("pending_signup_email") or request.session.get("pending_reset_email")
    purpose = "signup" if request.session.get("pending_signup_email") else "reset"
    if email:
        otp = OTP.create_for(email, purpose)
        _send_otp_email(email, otp.code, purpose)
        messages.info(request, "A new code has been sent.")
    return redirect("verify_otp" if purpose == "signup" else "reset_password")


# ─── LOGIN / LOGOUT ─────────────────────────────────────────────────────────

def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    error = ""
    if request.method == "POST":
        identifier = request.POST.get("identifier", "").strip()
        password   = request.POST.get("password", "")

        user_obj = User.objects.filter(Q(username=identifier) | Q(email__iexact=identifier)).first()

        if user_obj and not user_obj.is_active:
            request.session["pending_signup_email"] = user_obj.email
            messages.warning(request, "Please verify your email first — we've sent you a new code.")
            otp = OTP.create_for(user_obj.email, "signup")
            _send_otp_email(user_obj.email, otp.code, "signup")
            return redirect("verify_otp")

        user = authenticate(request, username=user_obj.username, password=password) if user_obj else None

        if user is not None:
            django_login(request, user)
            response = redirect("dashboard")
            _issue_jwt_cookies(response, user)
            return response
        else:
            error = "Invalid username/email or password."

    return render(request, "accounts/login.html", {"error": error})


def logout_view(request):
    django_logout(request)
    response = redirect("login")
    _clear_jwt_cookies(response)
    return response


# ─── FORGOT / RESET PASSWORD (via OTP) ─────────────────────────────────────

def forgot_password_view(request):
    if request.method == "POST":
        email = request.POST.get("email", "").strip().lower()
        user = User.objects.filter(email__iexact=email).first()
        if user:
            otp = OTP.create_for(email, "reset")
            _send_otp_email(email, otp.code, "reset")
            request.session["pending_reset_email"] = email

        # Same message either way, so we don't leak which emails have accounts.
        messages.info(request, "If that email is registered, a reset code has been sent.")
        return redirect("reset_password")

    return render(request, "accounts/forgot_password.html")


def reset_password_view(request):
    email = request.session.get("pending_reset_email", "")
    error = ""

    if not email:
        messages.error(request, "Please request a reset code first.")
        return redirect("forgot_password")

    if request.method == "POST":
        code     = request.POST.get("code", "").strip()
        password = request.POST.get("password", "")
        confirm  = request.POST.get("confirm_password", "")

        otp = OTP.objects.filter(email=email, purpose="reset", code=code).order_by("-created_at").first()

        if not otp or not otp.is_valid():
            error = "That code is invalid or has expired."
        elif password != confirm:
            error = "Passwords do not match."
        else:
            try:
                validate_password(password)
            except ValidationError as e:
                error = " ".join(e.messages)

        if not error:
            otp.is_used = True
            otp.save(update_fields=["is_used"])

            user = User.objects.filter(email__iexact=email).first()
            if user:
                user.set_password(password)
                user.save(update_fields=["password"])
                request.session.pop("pending_reset_email", None)
                messages.success(request, "Password reset! You can now log in.")
                return redirect("login")
            error = "Account not found."

    return render(request, "accounts/reset_password.html", {"error": error, "email": email, "purpose": "reset"})