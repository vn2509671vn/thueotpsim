import hashlib
import json
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import set_setting
from providers.card_provider import CardProviderError, TheSieuReCardProvider
from topup.models import CardTopup
from wallet.models import Transaction

User = get_user_model()


@override_settings(
    SECURE_SSL_REDIRECT=False,
    CARD_API_BASE="https://card-gateway.test",
    CARD_PARTNER_ID="partner_01",
    CARD_PARTNER_KEY="super_secret_partner_key",
)
class TopupTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="topupuser", password="StrongPassword123!")
        self.partner_key = "super_secret_partner_key"

    def _sign(self, code: str, serial: str) -> str:
        return hashlib.md5(f"{self.partner_key}{code}{serial}".encode("utf-8")).hexdigest()

    def test_card_submit_pending_and_masked_code_hides_raw_code(self):
        self.client.force_login(self.user)
        mock_provider = MagicMock(spec=TheSieuReCardProvider)
        mock_provider.submit_card.return_value = {
            "status": "PENDING",
            "real_amount": None,
            "credited_amount": None,
            "fee_percent": None,
            "fee_amount": None,
            "message": "Chờ xử lý",
            "raw": {"status": 99},
        }

        raw_code = "123456789012345"
        raw_serial = "10001234567890"

        with patch("topup.views.get_card_provider", return_value=mock_provider):
            resp = self.client.post(
                reverse("topup:card"),
                {
                    "telco": "VIETTEL",
                    "declared_amount": "50000",
                    "serial": raw_serial,
                    "code": raw_code,
                },
            )

        self.assertRedirects(resp, reverse("topup:history"))
        mock_provider.submit_card.assert_called_once()
        topup = CardTopup.objects.get(user=self.user)
        self.assertEqual(topup.status, CardTopup.Status.PENDING)
        self.assertEqual(topup.masked_code, "****2345")
        self.assertNotIn(raw_code, topup.masked_code)
        self.assertNotEqual(topup.encrypted_code, raw_code)
        self.assertEqual(topup.get_decrypted_code(), raw_code)
        self.assertEqual(topup.raw_code, raw_code)

        # History page displays full raw code so user can verify entered code
        history_resp = self.client.get(reverse("topup:history"))
        self.assertEqual(history_resp.status_code, 200)
        self.assertContains(history_resp, raw_code)
        self.assertContains(history_resp, raw_serial)
        self.assertContains(history_resp, "Ghi chú")
        self.assertContains(history_resp, "Chờ xử lý")

    def test_history_separate_status_and_note_display(self):
        from topup.models import encrypt_card_code

        self.client.force_login(self.user)
        CardTopup.objects.create(
            user=self.user,
            telco="VIETTEL",
            declared_amount=50000,
            serial="SERI111222",
            encrypted_code=encrypt_card_code("123456789012345"),
            masked_code="****2345",
            status=CardTopup.Status.FAILED,
            provider_message="Theo dõi trạng thái thẻ tại lịch sử gạch thẻ. Trong trường hợp kiểm tra k thấy thì là do thẻ bạn gửi đã có người gửi vô web trước nên bên bạn không hiển thị lịch sử",
        )
        resp = self.client.get(reverse("topup:history"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Trạng thái")
        self.assertContains(resp, "Ghi chú")
        self.assertContains(resp, "Thất bại")
        self.assertContains(resp, "Theo dõi trạng thái thẻ tại lịch sử gạch thẻ")

    def test_card_submit_provider_error_marks_failed_and_no_credit(self):
        self.client.force_login(self.user)
        mock_provider = MagicMock(spec=TheSieuReCardProvider)
        mock_provider.submit_card.side_effect = CardProviderError("Timeout")

        with patch("topup.views.get_card_provider", return_value=mock_provider):
            resp = self.client.post(
                reverse("topup:card"),
                {
                    "telco": "VIETTEL",
                    "declared_amount": "50000",
                    "serial": "1000999888777",
                    "code": "999888777666555",
                },
            )

        self.assertRedirects(resp, reverse("topup:card"))
        topup = CardTopup.objects.get(user=self.user)
        self.assertEqual(topup.status, CardTopup.Status.FAILED)
        self.user.refresh_from_db()
        self.assertEqual(self.user.balance, 0)

    def test_callback_rejects_invalid_signature(self):
        topup = CardTopup.objects.create(
            user=self.user,
            telco="VIETTEL",
            declared_amount=50000,
            serial="1000111222333",
            encrypted_code="enc",
            masked_code="****4444",
            status=CardTopup.Status.PENDING,
        )
        payload = {
            "request_id": str(topup.request_id),
            "status": 1,
            "code": "1111222233334444",
            "serial": "1000111222333",
            "value": 50000,
            "amount": 40000,
            "callback_sign": "deadbeefinvalid",
        }
        resp = self.client.post(
            reverse("topup:card_callback"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 403)
        topup.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual(topup.status, CardTopup.Status.PENDING)
        self.assertEqual(self.user.balance, 0)

    def test_callback_valid_signature_credits_once_and_is_idempotent(self):
        raw_code = "1111222233334444"
        serial = "1000111222333"
        topup = CardTopup.objects.create(
            user=self.user,
            telco="VIETTEL",
            declared_amount=50000,
            serial=serial,
            encrypted_code="enc",
            masked_code="****4444",
            status=CardTopup.Status.PENDING,
        )
        payload = {
            "request_id": str(topup.request_id),
            "status": 1,
            "code": raw_code,
            "serial": serial,
            "value": 50000,
            "amount": 40000,
            "message": "Thành công",
            "callback_sign": self._sign(raw_code, serial),
        }

        resp1 = self.client.post(
            reverse("topup:card_callback"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(resp1.status_code, 200)
        self.assertEqual(resp1.json()["status"], CardTopup.Status.SUCCESS)

        # Second identical callback must be idempotent
        resp2 = self.client.post(
            reverse("topup:card_callback"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.json()["status"], CardTopup.Status.SUCCESS)

        self.user.refresh_from_db()
        topup.refresh_from_db()
        self.assertEqual(self.user.balance, 40000)
        self.assertEqual(topup.credited_amount, 40000)
        self.assertEqual(
            Transaction.objects.filter(user=self.user, type=Transaction.Type.TOPUP_CARD).count(),
            1,
        )

    def test_callback_wrong_amount_credits_api_amount(self):
        raw_code = "5555666677778888"
        serial = "2000111222333"
        topup = CardTopup.objects.create(
            user=self.user,
            telco="VINAPHONE",
            declared_amount=100000,
            serial=serial,
            encrypted_code="enc",
            masked_code="****8888",
            status=CardTopup.Status.PENDING,
        )
        payload = {
            "request_id": str(topup.request_id),
            "status": 2,  # WRONG_AMOUNT
            "code": raw_code,
            "serial": serial,
            "value": 50000,
            "amount": 25000,
            "message": "Sai mệnh giá",
            "callback_sign": self._sign(raw_code, serial),
        }
        resp = self.client.post(
            reverse("topup:card_callback"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        topup.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual(topup.status, CardTopup.Status.WRONG_AMOUNT)
        self.assertEqual(topup.real_amount, 50000)
        self.assertEqual(topup.credited_amount, 25000)
        self.assertEqual(self.user.balance, 25000)

    def test_bank_topup_page_shows_discord_contact_and_username(self):
        set_setting("discord_contact", "@thangtgm_support")
        self.client.force_login(self.user)
        resp = self.client.get(reverse("topup:bank"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "@thangtgm_support")
        self.assertContains(resp, self.user.username)
