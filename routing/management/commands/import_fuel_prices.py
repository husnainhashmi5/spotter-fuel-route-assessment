from django.core.management.base import BaseCommand

from routing.data import import_price_csv


class Command(BaseCommand):
    help = (
        "Import US fuel stations, choosing the minimum observed price per OPIS ID. "
        "Existing coordinates are preserved. Prices are assumed USD per US gallon."
    )

    def add_arguments(self, parser):
        parser.add_argument("path", nargs="?", default="fuel-prices-for-be-assessment.csv")

    def handle(self, *args, **options):
        summary = import_price_csv(options["path"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {summary['imported_stations']} US stations "
                f"from {summary['source_rows']} rows; "
                f"excluded {summary['excluded_rows']} non-US rows and combined "
                f"{summary['duplicate_rows']} duplicate rows. "
                "Price policy: minimum observed quote; no quote dates supplied."
            )
        )
