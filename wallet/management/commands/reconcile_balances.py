from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum

User = get_user_model()


class Command(BaseCommand):
    help = "Verify that user.balance equals the sum of all wallet.Transaction amounts for every user."

    def handle(self, *args, **options):
        mismatches = []
        users = User.objects.annotate(tx_sum=Sum("transactions__amount")).iterator()
        total = 0

        for user in users:
            total += 1
            expected = user.tx_sum or 0
            if user.balance != expected:
                mismatches.append((user.id, user.username, user.balance, expected))

        if mismatches:
            for uid, username, actual, expected in mismatches:
                self.stderr.write(
                    self.style.ERROR(
                        f"MISMATCH user={username} (id={uid}): balance={actual}, sum(tx)={expected}"
                    )
                )
            raise CommandError(
                f"Reconciliation failed: {len(mismatches)} mismatch(es) out of {total} user(s)."
            )

        self.stdout.write(
            self.style.SUCCESS(f"Reconciliation OK: {total} user(s) verified, 0 mismatches.")
        )
