"""Create deterministic large-data fixtures in an isolated development database."""
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from inventory.models import Category, Product, StockLocation, StockMovement, Supplier, Warehouse


class Command(BaseCommand):
    help = "Seed 5,000 products and 100,000 valid ledger movements in a *_loadtest database."

    def add_arguments(self, parser):
        parser.add_argument("--products", type=int, default=5000)
        parser.add_argument("--movements", type=int, default=100000)
        parser.add_argument("--batch-size", type=int, default=2000)

    def handle(self, *args, **options):
        database_name = settings.DATABASES["default"]["NAME"]
        if settings.DEBUG is False or not database_name.endswith("_loadtest"):
            raise CommandError("Refusing to seed: use DEBUG=1 and a separate database named *_loadtest.")
        product_count, movement_count, batch_size = options["products"], options["movements"], options["batch_size"]
        if product_count < 1 or movement_count < product_count or batch_size < 1:
            raise CommandError("Use positive counts and at least one movement for each product.")
        if Product.objects.exists() or StockMovement.objects.exists():
            raise CommandError("The load-test database must be empty; refusing to mix fixtures with existing data.")

        with transaction.atomic():
            category, _ = Category.objects.get_or_create(name="Load test")
            supplier, _ = Supplier.objects.get_or_create(name="Load test supplier")
            warehouse, _ = Warehouse.objects.get_or_create(code="LOAD", defaults={"name": "Load test warehouse"})
            location, _ = StockLocation.objects.get_or_create(warehouse=warehouse, code="BIN-001")
            products = Product.objects.bulk_create([
                Product(sku=f"LOAD-{number:06d}", name=f"Load test product {number:06d}",
                        category=category, supplier=supplier, unit="pcs", cost_price=Decimal("10.0000"),
                        reorder_level=Decimal("5.00"))
                for number in range(1, product_count + 1)
            ], batch_size=batch_size)
            movements = []
            for index in range(movement_count):
                product = products[index % product_count]
                movements.append(StockMovement(
                    type=StockMovement.Type.IN, product=product, destination=location,
                    quantity=Decimal("10.00"), unit_cost=Decimal("10.0000"), reference="LOADTEST",
                    note="Deterministic load-test receipt",
                ))
                if len(movements) >= batch_size:
                    StockMovement.objects.bulk_create(movements, batch_size=batch_size)
                    movements.clear()
            if movements:
                StockMovement.objects.bulk_create(movements, batch_size=batch_size)
        self.stdout.write(self.style.SUCCESS(
            f"Created {product_count:,} products and {movement_count:,} valid stock receipts in {database_name}."))
