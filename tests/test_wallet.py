from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.models import Sum
from django.test import TestCase

from wallet.models import Transaction
from wallet.services import InsufficientBalanceError, apply as wallet_apply

User = get_user_model()


class WalletServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="walletuser", password="StrongPassword123!")

    def test_apply_positive_and_negative_updates_balance_and_ledger(self):
        tx1 = wallet_apply(
            self.user,
            50000,
            Transaction.Type.TOPUP_CARD,
            ref_type="CardTopup",
            ref_id="1",
            note="Nap 50k",
        )
        self.user.refresh_from_db()
        self.assertEqual(self.user.balance, 50000)
        self.assertEqual(tx1.amount, 50000)
        self.assertEqual(tx1.balance_after, 50000)

        tx2 = wallet_apply(
            self.user,
            -30000,
            Transaction.Type.RENT_PHONE,
            ref_type="PhoneRental",
            ref_id="10",
            note="Thue so",
        )
        self.user.refresh_from_db()
        self.assertEqual(self.user.balance, 20000)
        self.assertEqual(tx2.amount, -30000)
        self.assertEqual(tx2.balance_after, 20000)

    def test_insufficient_balance_raises_and_leaves_balance_unchanged(self):
        wallet_apply(self.user, 10000, Transaction.Type.TOPUP_MANUAL, note="Seed")

        with self.assertRaises(InsufficientBalanceError):
            wallet_apply(self.user, -15000, Transaction.Type.RENT_PHONE, note="Too expensive")

        self.user.refresh_from_db()
        self.assertEqual(self.user.balance, 10000)
        self.assertEqual(Transaction.objects.filter(user=self.user).count(), 1)

    def test_invalid_transaction_type_raises_value_error(self):
        with self.assertRaises(ValueError):
            wallet_apply(self.user, 1000, "INVALID_TYPE")
        self.assertEqual(Transaction.objects.filter(user=self.user).count(), 0)

    def test_sequential_ledger_consistency(self):
        deltas = [100000, -30000, -30000, 30000, -25000, 50000, -10000]
        for idx, delta in enumerate(deltas):
            tx_type = (
                Transaction.Type.TOPUP_CARD
                if delta > 0
                else Transaction.Type.RENT_PHONE
            )
            wallet_apply(self.user, delta, tx_type, ref_type="Test", ref_id=str(idx))

        self.user.refresh_from_db()
        ledger_sum = (
            Transaction.objects.filter(user=self.user).aggregate(total=Sum("amount"))["total"] or 0
        )
        self.assertEqual(self.user.balance, sum(deltas))
        self.assertEqual(self.user.balance, ledger_sum)

    def test_reconcile_balances_passes_with_zero_mismatches(self):
        wallet_apply(self.user, 45000, Transaction.Type.TOPUP_MANUAL, note="Init")
        wallet_apply(self.user, -15000, Transaction.Type.RENT_PHONE, note="Rent")

        out = StringIO()
        call_command("reconcile_balances", stdout=out)
        output = out.getvalue()
        self.assertIn("Reconciliation OK", output)
        self.assertIn("0 mismatches", output)

    def test_reconcile_balances_detects_tampered_balance(self):
        wallet_apply(self.user, 20000, Transaction.Type.TOPUP_MANUAL, note="Init")
        User.objects.filter(pk=self.user.pk).update(balance=99999)

        out = StringIO()
        err = StringIO()
        with self.assertRaises(CommandError):
            call_command("reconcile_balances", stdout=out, stderr=err)
        self.assertIn("MISMATCH", err.getvalue())
