import threading
from decimal import Decimal as D

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase

from inventory import services
from inventory.models import PurchaseOrder, ReorderRule, StockMovement

from .base import Fixtures


class StockRuleTests(Fixtures, TestCase):
    def setUp(self):
        self.make_fixtures()

    def test_receiving_goods_increases_stock(self):
        self.receive(10)
        self.assertEqual(services.stock_at(self.product, self.a), 10)

    def test_issuing_goods_decreases_stock(self):
        self.receive(10)
        self.issue(4)
        self.assertEqual(services.stock_at(self.product, self.a), 6)

    def test_transfer_moves_stock_and_keeps_total(self):
        self.receive(10)
        services.post_movement(type="transfer", product=self.product, quantity=3, source=self.a,
                               destination=self.b)
        self.assertEqual(services.stock_at(self.product, self.a), 7)
        self.assertEqual(services.stock_at(self.product, self.b), 3)

    def test_adjustment_up_and_down_needs_a_note(self):
        with self.assertRaises(ValidationError):
            services.post_movement(type="adjust", product=self.product, quantity=1, destination=self.a)
        services.post_movement(type="adjust", product=self.product, quantity=5, destination=self.a, note="count")
        services.post_movement(type="adjust", product=self.product, quantity=2, source=self.a, note="damaged")
        self.assertEqual(services.stock_at(self.product, self.a), 3)

    def test_negative_stock_is_blocked(self):
        self.receive(2)
        with self.assertRaisesMessage(ValidationError, "Not enough stock"):
            self.issue(3)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_stock_elsewhere_does_not_cover_a_shortage(self):
        self.receive(10, location=self.b)
        with self.assertRaises(ValidationError):
            self.issue(1, location=self.a)

    def test_negative_stock_allowed_only_when_flagged(self):
        self.product.allow_negative = True
        self.product.save()
        self.issue(3)
        self.assertEqual(services.stock_at(self.product, self.a), -3)

    def test_invalid_quantities_and_locations_are_rejected(self):
        for qty in (0, -1, "1.005", "NaN"):
            with self.subTest(qty=qty), self.assertRaises(ValidationError):
                self.receive(qty)
        with self.assertRaises(ValidationError):
            services.post_movement(type="transfer", product=self.product, quantity=1, source=self.a,
                                   destination=self.a)

    def test_database_constraint_rejects_malformed_movement(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            StockMovement.objects.create(type="in", product=self.product, source=self.a, quantity=1, unit_cost=1)

    def test_movements_are_immutable(self):
        movement = self.receive(1)
        with self.assertRaises(ValueError):
            movement.save()
        with self.assertRaises(ValueError):
            movement.delete()

    def test_weighted_average_valuation(self):
        self.receive(10, cost=2)
        self.receive(10, cost=4)
        self.assertEqual(services.average_costs()[self.product.pk], (D("20"), D("3")))
        out = self.issue(5)
        self.assertEqual(out.unit_cost, D("3"))
        self.receive(5, cost=7)  # (15*3 + 5*7) / 20 = 4
        self.assertEqual(services.stock_rows()[0]["value"], D("80.00"))

    def test_low_stock_overall_and_per_warehouse(self):
        ReorderRule.objects.create(product=self.product, warehouse=self.wh2, level=2)
        self.receive(5)  # total 5 == level -> alert; W2 has 0 <= 2 -> alert
        self.assertEqual([a["scope"] for a in services.low_stock()], ["All warehouses", "W2"])
        self.receive(10, location=self.b)
        self.assertEqual(services.low_stock(), [])


class PurchaseOrderTests(Fixtures, TestCase):
    def setUp(self):
        self.make_fixtures()
        self.order = PurchaseOrder.objects.create(supplier=self.supplier)
        self.line = self.order.lines.create(product=self.product, quantity=10, unit_cost=3)

    def test_partial_then_full_receipt(self):
        services.place_order(self.order)
        services.receive_order(self.order, self.a, {self.line.pk: 4}, self.user)
        self.order.refresh_from_db()
        self.assertEqual((self.order.status, self.line.outstanding), ("partial", 6))
        services.receive_order(self.order, self.a, {self.line.pk: 6}, self.user)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "received")
        self.assertEqual(services.stock_at(self.product, self.a), 10)

    def test_over_receipt_and_draft_receipt_are_blocked(self):
        with self.assertRaises(ValidationError):
            services.receive_order(self.order, self.a, {self.line.pk: 1})
        services.place_order(self.order)
        with self.assertRaises(ValidationError):
            services.receive_order(self.order, self.a, {self.line.pk: 11})
        self.assertEqual(StockMovement.objects.count(), 0)


class ConcurrencyTests(Fixtures, TransactionTestCase):
    def test_two_simultaneous_issues_cannot_oversell(self):
        self.make_fixtures()
        self.receive(10)
        results, barrier = [], threading.Barrier(2)

        def worker():
            barrier.wait()
            try:
                self.issue(7)
                results.append("posted")
            except ValidationError:
                results.append("rejected")
            finally:
                connection.close()

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        self.assertEqual(sorted(results), ["posted", "rejected"])
        self.assertEqual(services.stock_at(self.product, self.a), 3)
