import re

from django import forms

from .models import CardTopup

ALLOWED_CARD_AMOUNTS = [
    10000,
    20000,
    30000,
    50000,
    100000,
    200000,
    300000,
    500000,
    1000000,
]

_ALNUM_RE = re.compile(r"^[A-Za-z0-9]+$")


class CardTopupForm(forms.Form):
    telco = forms.ChoiceField(
        label="Nhà mạng",
        choices=CardTopup.Telco.choices,
    )
    declared_amount = forms.TypedChoiceField(
        label="Mệnh giá thẻ",
        choices=[(amt, f"{amt:,}đ") for amt in ALLOWED_CARD_AMOUNTS],
        coerce=int,
        empty_value=None,
    )
    serial = forms.CharField(
        label="Số seri",
        min_length=5,
        max_length=30,
        strip=True,
    )
    code = forms.CharField(
        label="Mã thẻ",
        min_length=5,
        max_length=30,
        strip=True,
    )

    def clean_serial(self) -> str:
        serial = self.cleaned_data["serial"].strip()
        if not _ALNUM_RE.match(serial):
            raise forms.ValidationError("Số seri chỉ được chứa chữ cái và chữ số.")
        return serial

    def clean_code(self) -> str:
        code = self.cleaned_data["code"].strip()
        if not _ALNUM_RE.match(code):
            raise forms.ValidationError("Mã thẻ chỉ được chứa chữ cái và chữ số.")
        return code
