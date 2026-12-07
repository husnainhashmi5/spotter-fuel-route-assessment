from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class FuelStation(models.Model):
    """One US station and its cheapest quote observed in the imported source."""

    opis_id = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=512)
    city = models.CharField(max_length=128)
    state = models.CharField(max_length=2)
    price_per_gallon = models.DecimalField(
        max_digits=10,
        decimal_places=8,
        validators=[MinValueValidator(Decimal("0.00000001"))],
    )
    latitude = models.FloatField(
        null=True,
        blank=True,
        validators=[MinValueValidator(-90), MaxValueValidator(90)],
    )
    longitude = models.FloatField(
        null=True,
        blank=True,
        validators=[MinValueValidator(-180), MaxValueValidator(180)],
    )
    coordinate_source = models.CharField(max_length=255, blank=True)
    price_observations = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["opis_id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(price_per_gallon__gt=0),
                name="station_positive_price",
            ),
            models.CheckConstraint(
                condition=(
                    Q(latitude__isnull=True, longitude__isnull=True)
                    | Q(latitude__isnull=False, longitude__isnull=False)
                ),
                name="station_coordinate_pair",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.city}, {self.state})"
