from functools import wraps

from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Sum
from django.shortcuts import redirect, render

from .forms import LoginForm, RegisterForm, VietnamesePasswordChangeForm

User = get_user_model()


def get_client_ip(request) -> str:
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "") or "0.0.0.0"


def _login_ratelimit_key(group, request) -> str:
    username = (request.POST.get("username") or "").strip().lower()
    return f"{get_client_ip(request)}:{username}"


try:
    from django_ratelimit.decorators import ratelimit
except ImportError:
    def ratelimit(key="ip", rate="5/h", method="POST", block=False):
        """Lightweight cache-based fallback when django-ratelimit is unavailable."""
        count_str, period_str = rate.split("/")
        limit = int(count_str)
        if period_str.endswith("m"):
            timeout = int(period_str[:-1] or 1) * 60
        elif period_str.endswith("h"):
            timeout = int(period_str[:-1] or 1) * 3600
        else:
            timeout = 3600

        def decorator(view_func):
            @wraps(view_func)
            def _wrapped(request, *args, **kwargs):
                request.limited = False
                if request.method == method:
                    raw_key = key(None, request) if callable(key) else get_client_ip(request)
                    cache_key = f"rl:{view_func.__name__}:{raw_key}"
                    current = cache.get(cache_key, 0)
                    if current >= limit:
                        request.limited = True
                    else:
                        cache.set(cache_key, current + 1, timeout=timeout)
                return view_func(request, *args, **kwargs)

            return _wrapped

        return decorator


@ratelimit(key="ip", rate="5/h", method="POST", block=False)
def register_view(request):
    if request.user.is_authenticated:
        return redirect("core:home")

    if request.method == "POST":
        if getattr(request, "limited", False):
            messages.error(
                request,
                "Bạn đã đăng ký quá nhiều lần. Vui lòng thử lại sau 1 giờ.",
            )
            return render(request, "accounts/register.html", {"form": RegisterForm(request.POST)}, status=429)

        form = RegisterForm(request.POST)
        if form.is_valid():
            user = User.objects.create_user(
                username=form.cleaned_data["username"],
                email=form.cleaned_data.get("email", ""),
                password=form.cleaned_data["password"],
                last_login_ip=get_client_ip(request),
            )
            login(request, user)
            messages.success(request, f"Đăng ký thành công! Chào mừng {user.username}.")
            return redirect("core:home")
    else:
        form = RegisterForm()

    return render(request, "accounts/register.html", {"form": form})


@ratelimit(key=_login_ratelimit_key, rate="5/15m", method="POST", block=False)
def login_view(request):
    if request.user.is_authenticated:
        return redirect("core:home")

    if request.method == "POST":
        if getattr(request, "limited", False):
            messages.error(
                request,
                "Đăng nhập sai quá nhiều lần. Vui lòng thử lại sau 15 phút.",
            )
            return render(request, "accounts/login.html", {"form": LoginForm(request.POST)}, status=429)

        form = LoginForm(request.POST)
        if form.is_valid():
            username = form.cleaned_data["username"].strip().lower()
            password = form.cleaned_data["password"]
            user = authenticate(request, username=username, password=password)
            if user is None:
                messages.error(request, "Tên đăng nhập hoặc mật khẩu không đúng.")
            elif user.is_locked:
                reason = (user.locked_reason or "").strip()
                msg = "Tài khoản của bạn đã bị khóa."
                if reason:
                    msg = f"{msg} Lý do: {reason}"
                messages.error(request, msg)
            else:
                login(request, user)
                user.last_login_ip = get_client_ip(request)
                user.save(update_fields=["last_login_ip"])
                next_url = request.GET.get("next") or request.POST.get("next")
                if next_url and next_url.startswith("/"):
                    return redirect(next_url)
                return redirect("core:home")
    else:
        form = LoginForm()

    return render(request, "accounts/login.html", {"form": form})


def logout_view(request):
    logout(request)
    messages.info(request, "Bạn đã đăng xuất.")
    return redirect("accounts:login")


@login_required
def account_view(request):
    if request.method == "POST":
        pw_form = VietnamesePasswordChangeForm(request.user, request.POST)
        if pw_form.is_valid():
            user = pw_form.save()
            if user.must_change_password:
                user.must_change_password = False
                user.save(update_fields=["must_change_password"])
            update_session_auth_hash(request, user)
            messages.success(request, "Đổi mật khẩu thành công.")
            return redirect("accounts:account")
    else:
        pw_form = VietnamesePasswordChangeForm(request.user)

    tx_qs = request.user.transactions.all()
    total_topup = (
        tx_qs.filter(type__in=["TOPUP_CARD", "TOPUP_MANUAL"]).aggregate(total=Sum("amount"))["total"] or 0
    )
    total_spent = abs(
        tx_qs.filter(type="RENT_PHONE").aggregate(total=Sum("amount"))["total"] or 0
    )
    tx_count = tx_qs.count()

    return render(
        request,
        "accounts/account.html",
        {
            "pw_form": pw_form,
            "total_topup": total_topup,
            "total_spent": total_spent,
            "tx_count": tx_count,
        },
    )
