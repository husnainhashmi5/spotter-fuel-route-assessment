from django.core.management.base import BaseCommand

from routing.data import import_coordinate_file


class Command(BaseCommand):
    help = (
        "Import accurate station coordinates from CSV (opis_id,latitude,longitude,source) "
        "or JSON mapping OPIS IDs to coordinate objects. City centroids are unsupported."
    )

    def add_arguments(self, parser):
        parser.add_argument("path")

    def handle(self, *args, **options):
        count = import_coordinate_file(options["path"])
        self.stdout.write(self.style.SUCCESS(f"Imported coordinates for {count} stations."))
