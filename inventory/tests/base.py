from django.contrib.auth.models import User

from inventory import services
from inventory.models import Category, Product, StockLocation, Supplier, Warehouse


class Fixtures:
    def make_fixtures(self):
        self.user = User.objects.create_user("clerk", password="x", is_staff=True)
        self.supplier = Supplier.objects.create(name="Acme")
        self.category = Category.objects.create(name="Parts")
        self.wh1 = Warehouse.objects.create(code="W1", name="One")
        self.wh2 = Warehouse.objects.create(code="W2", name="Two")
        self.a = StockLocation.objects.create(warehouse=self.wh1, code="A")
        self.b = StockLocation.objects.create(warehouse=self.wh2, code="B")
        self.product = Product.objects.create(sku="P1", name="Widget", category=self.category,
                                              supplier=self.supplier, cost_price=2, reorder_level=5)

    def receive(self, qty, cost=None, location=None):
        return services.post_movement(type="in", product=self.product, quantity=qty,
                                      destination=location or self.a, unit_cost=cost)

    def issue(self, qty, location=None):
        return services.post_movement(type="out", product=self.product, quantity=qty,
                                      source=location or self.a)
