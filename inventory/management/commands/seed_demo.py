from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from inventory import excel, services
from inventory.models import (Product, PurchaseOrder, ReorderRule, StockLocation, StockMovement,
                              Warehouse)


class Command(BaseCommand):
    help = "Load sample inventory into an empty database (development only)."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_demo loads sample data and only runs with DEBUG on.")
        if StockMovement.objects.exists():
            raise CommandError("The database already has movements; nothing changed.")
        # Owner of the sample records only. It has no password, so nobody can sign in as it.
        admin, created = User.objects.get_or_create(username="demo-data")
        if created:
            admin.set_unusable_password()
            admin.save()

        excel.import_workbook(settings.BASE_DIR / "sample_data" / "sample_inventory.xlsx", admin)
        product = lambda sku: Product.objects.get(sku=sku)
        place = lambda wh, code: StockLocation.objects.get(warehouse__code=wh, code=code)
        ReorderRule.objects.create(product=product("IT-MOU-001"),
                                   warehouse=Warehouse.objects.get(code="SR"), level=10)

        # Receiving through a purchase order (partial delivery).
        order = PurchaseOrder.objects.create(supplier=product("IT-LAP-001").supplier, notes="Restock laptops")
        laptops = order.lines.create(product=product("IT-LAP-001"), quantity=10, unit_cost=465)
        order.lines.create(product=product("IT-MON-001"), quantity=8, unit_cost=118)
        services.place_order(order)
        services.receive_order(order, place("PP", "A-01"), {laptops.pk: 6}, admin)

        move = services.post_movement
        move(type="out", product=product("IT-LAP-001"), quantity=9, source=place("PP", "A-01"),
             reference="SO-1001", user=admin)
        move(type="transfer", product=product("IT-MOU-001"), quantity=15, source=place("PP", "B-01"),
             destination=place("SR", "A-01"), reference="TR-001", user=admin)
        move(type="out", product=product("IT-MOU-001"), quantity=8, source=place("SR", "A-01"),
             reference="SO-1002", user=admin)
        move(type="adjust", product=product("OF-PAP-001"), quantity=3, source=place("PP", "B-01"),
             note="Water damaged, found at stock count", user=admin)
        self.stdout.write(self.style.SUCCESS("Demo data loaded. Sign in with Google."))
