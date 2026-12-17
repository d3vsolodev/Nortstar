"""Measure representative authenticated page response times on the isolated load fixture."""
from statistics import median
from time import perf_counter

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.test import Client
from django.urls import reverse

from inventory.models import Product, StockMovement


class Command(BaseCommand):
    help = "Report warm authenticated page timings from the *_loadtest database."

    def add_arguments(self, parser):
        parser.add_argument("--runs", type=int, default=5)

    def handle(self, *args, **options):
        db = settings.DATABASES["default"]["NAME"]
        if not settings.DEBUG or not db.endswith("_loadtest"):
            raise CommandError("Benchmark requires DEBUG=1 and a separate *_loadtest database.")
        if Product.objects.count() < 5000 or StockMovement.objects.count() < 100000:
            raise CommandError("Seed the default 5,000 products and 100,000 movements first.")
        user, created = get_user_model().objects.get_or_create(
            username="benchmark-readonly", defaults={"email": "benchmark@invalid.local"})
        client = Client(HTTP_HOST="localhost")
        client.force_login(user)
        urls = {
            "dashboard": reverse("dashboard"),
            "stock": reverse("stock"),
            "movements": reverse("movement_list"),
            "purchase orders": reverse("order_list"),
            "catalog search": reverse("master_list", args=["products"]) + "?q=LOAD-000001",
            "reports": reverse("reports"),
        }
        runs = max(1, options["runs"])
        try:
            for label, url in urls.items():
                client.get(url)  # warm the connection and template/static caches
                timings = []
                for _ in range(runs):
                    started = perf_counter()
                    response = client.get(url)
                    elapsed = (perf_counter() - started) * 1000
                    if response.status_code != 200:
                        raise CommandError(f"{label} returned HTTP {response.status_code}.")
                    timings.append(elapsed)
                self.stdout.write(f"{label}: median {median(timings):.1f} ms over {runs} runs")
        finally:
            if created:
                user.delete()
