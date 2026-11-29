from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import validate_password

from .models import username_validator

User = get_user_model()

INPUT_CSS = (
    "w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm "
    "text-slate-900 placeholder-slate-400 shadow-sm focus:border-indigo-500 "
    "focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
)


class RegisterForm(forms.Form):
    username = forms.CharField(
        label="Tên đăng nhập",
        min_length=4,
        max_length=20,
        validators=[username_validator],
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CSS,
                "placeholder": "vd: thang_123 (4-20 ký tự a-z, 0-9, _)",
                "autocomplete": "username",
            }
        ),
    )
    email = forms.EmailField(
        label="Email (tuỳ chọn)",
        required=False,
        widget=forms.EmailInput(
            attrs={
                "class": INPUT_CSS,
                "placeholder": "email@example.com (không bắt buộc)",
                "autocomplete": "email",
            }
        ),
    )
    password = forms.CharField(
        label="Mật khẩu",
        min_length=8,
        widget=forms.PasswordInput(
            attrs={
                "class": INPUT_CSS,
                "placeholder": "Tối thiểu 8 ký tự",
                "autocomplete": "new-password",
            }
        ),
    )
    password_confirm = forms.CharField(
        label="Nhập lại mật khẩu",
        min_length=8,
        widget=forms.PasswordInput(
            attrs={
                "class": INPUT_CSS,
                "placeholder": "Nhập lại mật khẩu",
                "autocomplete": "new-password",
            }
        ),
    )

    def clean_username(self):
        username = self.cleaned_data["username"].strip().lower()
        if User.objects.filter(username=username).exists():
            raise forms.ValidationError("Tên đăng nhập này đã tồn tại.")
        return username

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        password_confirm = cleaned.get("password_confirm")
        if password and password_confirm and password != password_confirm:
            self.add_error("password_confirm", "Mật khẩu nhập lại không khớp.")
        if password:
            validate_password(password)
        return cleaned


class LoginForm(forms.Form):
    username = forms.CharField(
        label="Tên đăng nhập",
        max_length=20,
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CSS,
                "placeholder": "Nhập tên đăng nhập",
                "autocomplete": "username",
            }
        ),
    )
    password = forms.CharField(
        label="Mật khẩu",
        widget=forms.PasswordInput(
            attrs={
                "class": INPUT_CSS,
                "placeholder": "Nhập mật khẩu",
                "autocomplete": "current-password",
            }
        ),
    )


class VietnamesePasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["old_password"].label = "Mật khẩu hiện tại"
        self.fields["new_password1"].label = "Mật khẩu mới"
        self.fields["new_password2"].label = "Xác nhận mật khẩu mới"
        for field in self.fields.values():
            field.widget.attrs["class"] = INPUT_CSS
