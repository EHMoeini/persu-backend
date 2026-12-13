"""Close expired holds and completed reservations; safe to run on a schedule."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.reservations.services import (
    complete_past_reservations,
    expire_stale_reservations,
)


class Command(BaseCommand):
    help = (
        "Expire unpaid reservation holds past their deadline and mark "
        "confirmed reservations whose end time has passed as completed."
    )

    def handle(self, *args, **options) -> None:
        expired = expire_stale_reservations()
        completed = complete_past_reservations()
        self.stdout.write(
            self.style.SUCCESS(
                f"Expired {expired} reservation(s); "
                f"completed {completed} reservation(s)."
            )
        )
