from django import forms


class LockUserForm(forms.Form):
    locked_reason = forms.CharField(
        label="Lý do khóa",
        required=False,
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Nhập lý do khóa tài khoản..."}),
    )


class AdjustBalanceForm(forms.Form):
    amount = forms.IntegerField(
        label="Số tiền điều chỉnh (VNĐ)",
        help_text="Số dương để cộng, số âm để trừ.",
    )
    is_bank_topup = forms.BooleanField(
        label="Nạp chuyển khoản",
        required=False,
    )
    note = forms.CharField(
        label="Ghi chú (bắt buộc)",
        max_length=300,
        widget=forms.TextInput(attrs={"placeholder": "VD: CK Discord 50k"}),
    )

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount == 0:
            raise forms.ValidationError("Số tiền điều chỉnh phải khác 0.")
        return amount

    def clean_note(self):
        note = self.cleaned_data["note"].strip()
        if not note:
            raise forms.ValidationError("Vui lòng nhập ghi chú.")
        return note


class SiteSettingsForm(forms.Form):
    rent_price_vnd = forms.IntegerField(label="Giá thuê số (VNĐ)", min_value=1000)
    fivesim_low_balance_alert = forms.IntegerField(
        label="Ngưỡng cảnh báo số dư 5sim (RUB)",
        min_value=0,
    )
    max_cost_rub = forms.IntegerField(label="Giá vốn 5sim tối đa (RUB)", min_value=1)
    rub_to_vnd_rate = forms.IntegerField(label="Tỷ giá quy đổi 1 RUB sang VNĐ", min_value=1)
    discord_contact = forms.CharField(label="Discord liên hệ", max_length=100)
    maintenance_mode = forms.BooleanField(label="Chế độ bảo trì", required=False)
    announcement = forms.CharField(
        label="Thông báo trang chủ",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Để trống nếu không có thông báo"}),
    )
