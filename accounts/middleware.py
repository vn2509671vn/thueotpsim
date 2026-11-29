from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse


class LockedUserMiddleware:
    """Log out any authenticated user whose account is locked and redirect to login."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and getattr(request.user, "is_locked", False):
            reason = (request.user.locked_reason or "").strip()
            logout(request)
            msg = "Tài khoản của bạn đã bị khóa."
            if reason:
                msg = f"{msg} Lý do: {reason}"
            messages.error(request, msg)
            login_url = reverse("accounts:login")
            if request.path != login_url:
                return redirect(login_url)
        return self.get_response(request)


class MustChangePasswordMiddleware:
    """Force users with must_change_password=True to update their password."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and getattr(request.user, "must_change_password", False):
            account_url = reverse("accounts:account")
            logout_url = reverse("accounts:logout")
            allowed_prefixes = ("/static/", "/healthz")
            if (
                request.path not in (account_url, logout_url)
                and not request.path.startswith(allowed_prefixes)
            ):
                messages.warning(
                    request,
                    "Bạn cần đổi mật khẩu trước khi tiếp tục sử dụng hệ thống.",
                )
                return redirect(account_url)
        return self.get_response(request)
