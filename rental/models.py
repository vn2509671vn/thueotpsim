from django.conf import settings
from django.db import models

COUNTRY_DISPLAY_MAP: dict[str, str] = {
    "usa": "Mỹ (+1)",
    "us": "Mỹ (+1)",
    "england": "Anh (+44)",
    "uk": "Anh (+44)",
    "czech": "Séc (+420)",
    "spain": "Tây Ban Nha (+34)",
    "indonesia": "Indonesia (+62)",
    "germany": "Đức (+49)",
    "malaysia": "Malaysia (+60)",
    "netherlands": "Hà Lan (+31)",
    "argentina": "Argentina (+54)",
    "austria": "Áo (+43)",
    "georgia": "Georgia (+995)",
    "philippines": "Philippines (+63)",
    "kazakhstan": "Kazakhstan (+7)",
    "canada": "Canada (+1)",
    "brazil": "Brazil (+55)",
    "poland": "Ba Lan (+48)",
    "vietnam": "Việt Nam (+84)",
    "thailand": "Thái Lan (+66)",
    "russia": "Nga (+7)",
    "france": "Pháp (+33)",
    "italy": "Ý (+39)",
    "india": "Ấn Độ (+91)",
    "australia": "Úc (+61)",
    "japan": "Nhật Bản (+81)",
    "korea": "Hàn Quốc (+82)",
    "singapore": "Singapore (+65)",
    "taiwan": "Đài Loan (+886)",
    "hongkong": "Hồng Kông (+852)",
    "mexico": "Mexico (+52)",
    "colombia": "Colombia (+57)",
    "chile": "Chile (+56)",
    "peru": "Peru (+51)",
    "ukraine": "Ukraine (+380)",
    "romania": "Romania (+40)",
    "portugal": "Bồ Đào Nha (+351)",
    "sweden": "Thụy Điển (+46)",
    "norway": "Na Uy (+47)",
    "denmark": "Đan Mạch (+45)",
    "finland": "Phần Lan (+358)",
    "switzerland": "Thụy Sĩ (+41)",
    "belgium": "Bỉ (+32)",
    "ireland": "Ireland (+353)",
    "turkey": "Thổ Nhĩ Kỳ (+90)",
}


def get_country_display(country_slug: str | None) -> str:
    """Return Vietnamese country name + dial code for a 5sim country slug."""
    slug = (country_slug or "").strip()
    if not slug:
        return ""
    return COUNTRY_DISPLAY_MAP.get(slug.lower(), slug.title())


class PhoneRental(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Đang chờ SMS"
        RECEIVED = "RECEIVED", "Đã nhận SMS"
        CANCELED = "CANCELED", "Đã hủy"
        TIMEOUT = "TIMEOUT", "Hết hạn"
        BANNED = "BANNED", "Bị khóa số"
        FINISHED = "FINISHED", "Hoàn tất"
        FAILED = "FAILED", "Thất bại"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="rentals",
        verbose_name="Người dùng",
        db_index=True,
    )
    provider_order_id = models.BigIntegerField(
        "Mã đơn 5sim",
        null=True,
        blank=True,
        db_index=True,
    )
    service = models.CharField("Dịch vụ", max_length=50, default="roblox")
    country = models.CharField("Quốc gia", max_length=50, default="usa")
    operator = models.CharField("Nhà mạng", max_length=50, default="any")
    phone = models.CharField("Số điện thoại", max_length=32, blank=True, default="")
    price_charged = models.BigIntegerField("Giá thuê (VNĐ)")
    cost_rub = models.DecimalField(
        "Chi phí gốc (RUB)",
        max_digits=10,
        decimal_places=4,
        null=True,
        blank=True,
    )
    status = models.CharField(
        "Trạng thái",
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    sms_code = models.CharField("Mã OTP", max_length=32, blank=True, default="")
    sms_text = models.TextField("Nội dung SMS", blank=True, default="")
    expires_at = models.DateTimeField("Hết hạn lúc", null=True, blank=True)
    created_at = models.DateTimeField("Tạo lúc", auto_now_add=True, db_index=True)
    finished_at = models.DateTimeField("Kết thúc lúc", null=True, blank=True)

    class Meta:
        verbose_name = "Đơn thuê số"
        verbose_name_plural = "Danh sách thuê số"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["user", "status"], name="rental_user_status_idx"),
            models.Index(fields=["status", "expires_at"], name="rental_status_expires_idx"),
        ]

    @property
    def country_display(self) -> str:
        """Return Vietnamese name + dial code for the rental's country."""
        return get_country_display(self.country)

    @property
    def display_phone(self) -> str:
        """
        Strip country code (+1 / 1) only for US/Canada numbers for cleaner UX with Roblox.
        For all other countries, return the full international number with country code.
        """
        if not self.phone:
            return ""
        raw = str(self.phone).strip()
        is_nanp = (self.country or "").lower() in ("usa", "us", "canada")
        if is_nanp:
            if raw.startswith("+1"):
                return raw[2:].strip()
            if raw.startswith("1") and len(raw) in (11, 12):
                return raw[1:]
        return raw

    def __str__(self) -> str:
        phone_display = self.display_phone or self.phone or "chưa có số"
        return f"#{self.pk} {self.user.username} - {phone_display} ({self.status})"
