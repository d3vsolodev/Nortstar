import io
from django.db import connection
from django.test.utils import CaptureQueriesContext
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from inventory import excel, services, tasks
from inventory.models import BackgroundTask, Product, PurchaseOrder, StockMovement

from .base import Fixtures

SAMPLE = settings.BASE_DIR / "sample_data" / "sample_inventory.xlsx"


class ExcelTests(TestCase):
    def test_sample_imports_and_reimport_does_not_double_stock(self):
        excel.import_workbook(SAMPLE)
        self.assertEqual((Product.objects.count(), StockMovement.objects.count()), (6, 6))
        counts = excel.import_workbook(SAMPLE)
        self.assertEqual((counts["skipped"], StockMovement.objects.count()), (6, 6))

    def test_one_bad_row_rejects_the_whole_file(self):
        data = excel.build_workbook([("Products", ["sku", "name", "category", "cost_price"],
                                      [["A", "Good", "C", 1], ["B", "Bad", "C", "abc"]])])
        with self.assertRaisesMessage(ValidationError, "Products row 3"):
            excel.import_workbook(io.BytesIO(data))
        self.assertEqual(Product.objects.count(), 0)

    def test_unreadable_file_is_rejected(self):
        with self.assertRaises(ValidationError):
            excel.import_workbook(io.BytesIO(b"not a workbook"))

    def test_export_keeps_formula_like_text_as_text(self):
        data = excel.build_workbook([("S", ["x"], [["=1+1"]])])
        self.assertEqual(load_workbook(io.BytesIO(data))["S"]["A2"].data_type, "s")


class TaskTests(TestCase):
    def run_due(self, task):
        BackgroundTask.objects.filter(pk=task.pk).update(run_after=timezone.now())
        tasks.run_next()
        task.refresh_from_db()

    def test_retries_then_succeeds(self):
        task = tasks.enqueue("retry_demo")
        self.run_due(task)
        self.assertEqual((task.status, task.attempts), ("retrying", 1))
        self.assertGreater(task.run_after, timezone.now())
        self.assertIsNone(tasks.run_next())  # backoff is respected
        self.run_due(task)
        self.run_due(task)
        self.assertEqual((task.status, task.attempts), ("succeeded", 3))

    def test_gives_up_after_max_attempts(self):
        task = tasks.enqueue("retry_demo", {"fail_times": 9}, max_attempts=2)
        self.run_due(task)
        self.run_due(task)
        self.assertEqual((task.status, task.attempts), ("failed", 2))

    def test_task_abandoned_by_a_dead_worker_is_picked_up(self):
        task = tasks.enqueue("low_stock_report")
        tasks.claim_next()
        BackgroundTask.objects.filter(pk=task.pk).update(started_at=timezone.now() - timedelta(minutes=10))
        tasks.run_next()
        task.refresh_from_db()
        self.assertEqual((task.status, task.attempts), ("succeeded", 2))
        self.assertTrue(task.output)


class PageTests(Fixtures, TestCase):
    def setUp(self):
        self.make_fixtures()
        self.receive(10)
        self.client.force_login(self.user)

    def test_every_page_renders(self):
        order = PurchaseOrder.objects.create(supplier=self.supplier)
        order.lines.create(product=self.product, quantity=1, unit_cost=1)
        tasks.enqueue("low_stock_report")
        tasks.run_next()
        urls = ["/", "/stock/", "/movements/", "/movements/new/", "/orders/", "/orders/new/",
                f"/orders/{order.pk}/", "/reports/", "/import/", "/tasks/",
                reverse("product_detail", args=[self.product.pk]),
                f"/stock/availability/?product={self.product.pk}",
                "/reports/valuation.xlsx", "/reports/movements.xlsx", "/reports/low-stock.xlsx",
                f"/tasks/{BackgroundTask.objects.get().pk}/download/"]
        for slug in ("products", "categories", "suppliers", "warehouses", "locations", "reorder-rules"):
            urls += [f"/data/{slug}/", f"/data/{slug}/new/"]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_posting_a_movement_from_the_form(self):
        data = {"type": "out", "product": self.product.pk, "source": self.a.pk, "quantity": "4"}
        self.assertRedirects(self.client.post(reverse("movement_new"), data), reverse("movement_list"))
        response = self.client.post(reverse("movement_new"), {**data, "quantity": "100"})
        self.assertContains(response, "Not enough stock")
        self.assertEqual(services.stock_at(self.product, self.a), 6)

    def test_protected_record_cannot_be_deleted(self):
        self.client.post(f"/data/products/{self.product.pk}/delete/")
        self.assertTrue(Product.objects.filter(pk=self.product.pk).exists())

    def test_viewer_can_read_but_not_write(self):
        self.client.force_login(User.objects.create_user("viewer"))
        self.assertEqual(self.client.get("/stock/").status_code, 200)
        denied = self.client.get("/movements/new/")
        self.assertEqual(denied.status_code, 403)
        self.assertContains(denied, "You don’t have access to this action", status_code=403)
        self.assertEqual(self.client.post("/tasks/start/", {"name": "retry_demo"}).status_code, 403)

    def test_warehouse_staff_group_can_post_but_viewer_group_cannot(self):
        warehouse_staff = User.objects.create_user("warehouse-staff")
        warehouse_staff.groups.add(Group.objects.create(name="Warehouse staff"))
        self.client.force_login(warehouse_staff)
        self.assertEqual(self.client.get(reverse("movement_new")).status_code, 200)
        viewer = User.objects.create_user("group-viewer")
        viewer.groups.add(Group.objects.create(name="Viewer"))
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(reverse("movement_new")).status_code, 403)

    def test_product_detail_and_quick_search_use_catalog_records(self):
        detail = self.client.get(reverse("product_detail", args=[self.product.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, self.product.sku)
        result = self.client.get(reverse("quick_search"), {"q": self.product.sku})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["results"][0]["url"], reverse("product_detail", args=[self.product.pk]))

    def test_order_detail_aggregates_receipts_without_querying_per_line(self):
        order = PurchaseOrder.objects.create(supplier=self.supplier, status="ordered")
        for index in range(6):
            product = Product.objects.create(sku=f"Q{index}", name=f"Query product {index}",
                category=self.category, cost_price=1)
            line = order.lines.create(product=product, quantity=2, unit_cost=1)
            if index == 0:
                services.post_movement(type="in", product=product, quantity=1,
                    destination=self.a, unit_cost=1, po_line=line)
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(reverse("order_detail", args=[order.pk]))
        self.assertEqual(response.status_code, 200)
        movement_queries = [query for query in captured if "inventory_stockmovement" in query["sql"].lower()]
        self.assertLessEqual(len(movement_queries), 1)

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"], STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    })
    def test_custom_not_found_page_renders(self):
        response = self.client.get("/no-such-page/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "We couldn’t find that page", status_code=404)

    def test_reorder_suggestions_create_reviewable_draft_order(self):
        self.product.reorder_level = 20
        self.product.save(update_fields=["reorder_level"])
        response = self.client.post(reverse("create_reorder_drafts"))
        self.assertRedirects(response, reverse("reports"))
        order = PurchaseOrder.objects.get()
        self.assertEqual(order.status, PurchaseOrder.Status.DRAFT)
        line = order.lines.get()
        self.assertEqual((line.product_id, line.quantity), (self.product.pk, 10))

    def test_worker_builds_movement_export(self):
        self.receive(2)
        task = tasks.enqueue("movement_report", {"sku": self.product.sku})
        BackgroundTask.objects.filter(pk=task.pk).update(run_after=timezone.now())
        tasks.run_next()
        task.refresh_from_db()
        self.assertEqual(task.status, "succeeded", task.log)
        workbook = load_workbook(io.BytesIO(bytes(task.output)), read_only=True)
        self.assertEqual(workbook["Movements"].max_row, 3)

    def test_anonymous_user_is_sent_to_login(self):
        self.client.logout()
        self.assertRedirects(self.client.get("/"), "/login/?next=/")


@override_settings(DEBUG=True)
class SeedTests(TestCase):
    def test_demo_data_loads(self):
        call_command("seed_demo", stdout=io.StringIO())
        self.assertTrue(services.low_stock())

    @override_settings(DEBUG=True, DATABASES={"default": {"NAME": "inventory", "ENGINE": "django.db.backends.postgresql"}})
    def test_bulk_seed_refuses_the_regular_database(self):
        from django.core.management.base import CommandError

        with self.assertRaisesMessage(CommandError, "separate database"):
            call_command("seed_bulk", stdout=io.StringIO())

    def test_setup_roles_is_idempotent(self):
        call_command("setup_roles", stdout=io.StringIO())
        call_command("setup_roles", stdout=io.StringIO())
        self.assertCountEqual(Group.objects.values_list("name", flat=True),
                              ["Admin", "Warehouse staff", "Viewer"])
