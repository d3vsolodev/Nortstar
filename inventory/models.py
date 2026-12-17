from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

ZERO = Decimal("0")
NOT_NEGATIVE = [MinValueValidator(ZERO)]


def qty_field(**kwargs):
    return models.DecimalField(max_digits=12, decimal_places=2, **kwargs)


def cost_field(**kwargs):
    return models.DecimalField(max_digits=12, decimal_places=4, **kwargs)


class Category(models.Model):
    name = models.CharField(max_length=80, unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class Supplier(models.Model):
    name = models.CharField(max_length=120, unique=True)
    contact_name = models.CharField(max_length=80, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Warehouse(models.Model):
    code = models.CharField(max_length=12, unique=True)
    name = models.CharField(max_length=80)
    address = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class StockLocation(models.Model):
    warehouse = models.ForeignKey(Warehouse, models.PROTECT, related_name="locations")
    code = models.CharField(max_length=20)
    description = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["warehouse__code", "code"]
        constraints = [models.UniqueConstraint(fields=["warehouse", "code"], name="uniq_location_code")]

    def __str__(self):
        return f"{self.warehouse.code}/{self.code}"


class Product(models.Model):
    sku = models.CharField("SKU", max_length=40, unique=True)
    name = models.CharField(max_length=120)
    category = models.ForeignKey(Category, models.PROTECT, related_name="products")
    supplier = models.ForeignKey(Supplier, models.PROTECT, null=True, blank=True, related_name="products")
    unit = models.CharField(max_length=20, default="pcs")
    cost_price = cost_field(default=ZERO, validators=NOT_NEGATIVE, help_text="Default cost for new receipts.")
    reorder_level = qty_field(default=ZERO, validators=NOT_NEGATIVE,
                              help_text="Alert when total stock is at or below this. 0 turns it off.")
    allow_negative = models.BooleanField("allow negative stock", default=False)
    is_active = models.BooleanField("active", default=True)

    class Meta:
        ordering = ["sku"]

    def __str__(self):
        return f"{self.sku} - {self.name}"


class ReorderRule(models.Model):
    """Optional reorder level for one product in one warehouse."""
    product = models.ForeignKey(Product, models.CASCADE, related_name="reorder_rules")
    warehouse = models.ForeignKey(Warehouse, models.CASCADE)
    level = qty_field(validators=NOT_NEGATIVE)

    class Meta:
        ordering = ["product__sku", "warehouse__code"]
        constraints = [
            models.UniqueConstraint(fields=["product", "warehouse"], name="uniq_reorder_rule"),
            models.CheckConstraint(condition=Q(level__gte=0), name="reorder_level_not_negative"),
        ]

    def __str__(self):
        return f"{self.product.sku} @ {self.warehouse.code}: {self.level}"


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ORDERED = "ordered", "Ordered"
        PARTIAL = "partial", "Partially received"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    supplier = models.ForeignKey(Supplier, models.PROTECT, related_name="purchase_orders")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    expected_date = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["-id"]

    @property
    def number(self):
        return f"PO-{self.pk:05d}"

    def __str__(self):
        return self.number


class PurchaseOrderLine(models.Model):
    order = models.ForeignKey(PurchaseOrder, models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, models.PROTECT)
    quantity = qty_field(validators=[MinValueValidator(Decimal("0.01"))])
    unit_cost = cost_field(validators=NOT_NEGATIVE)

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="po_line_qty_positive")]

    @property
    def received(self):
        # List/detail views annotate this value to avoid a query per line.
        if hasattr(self, "received_total"):
            return self.received_total or ZERO
        return self.movements.aggregate(t=models.Sum("quantity"))["t"] or ZERO

    @property
    def outstanding(self):
        return self.quantity - self.received

    def __str__(self):
        return f"{self.product.sku} x {self.quantity}"


class StockMovement(models.Model):
    """Append-only ledger. It is the only source of stock quantities."""

    class Type(models.TextChoices):
        IN = "in", "Stock in"
        OUT = "out", "Stock out"
        TRANSFER = "transfer", "Transfer"
        ADJUST = "adjust", "Adjustment"

    type = models.CharField(max_length=10, choices=Type.choices)
    product = models.ForeignKey(Product, models.PROTECT, related_name="movements")
    source = models.ForeignKey(StockLocation, models.PROTECT, null=True, blank=True, related_name="outgoing")
    destination = models.ForeignKey(StockLocation, models.PROTECT, null=True, blank=True, related_name="incoming")
    quantity = qty_field()
    unit_cost = cost_field()
    reference = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=200, blank=True)
    po_line = models.ForeignKey(PurchaseOrderLine, models.PROTECT, null=True, blank=True, related_name="movements")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["product", "source"]), models.Index(fields=["product", "destination"]),
                   models.Index(fields=["created_at"], name="movement_created_idx"),
                   models.Index(fields=["product", "created_at"], name="movement_product_time_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="movement_qty_positive"),
            models.CheckConstraint(condition=Q(unit_cost__gte=0), name="movement_cost_not_negative"),
            models.CheckConstraint(
                name="movement_locations_match_type",
                condition=(
                    Q(type="in", source__isnull=True, destination__isnull=False)
                    | Q(type="out", source__isnull=False, destination__isnull=True)
                    | (Q(type="transfer", source__isnull=False, destination__isnull=False)
                       & ~Q(source=models.F("destination")))
                    | Q(type="adjust", source__isnull=True, destination__isnull=False)
                    | Q(type="adjust", source__isnull=False, destination__isnull=True)
                ),
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Stock movements are immutable. Post a correcting movement instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Stock movements cannot be deleted. Post a correcting movement instead.")

    def __str__(self):
        return f"#{self.pk} {self.get_type_display()} {self.quantity} {self.product.sku}"


class BackgroundTask(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RUNNING = "running", "Running"
        RETRYING = "retrying", "Waiting to retry"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    name = models.CharField(max_length=40)
    payload = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=3)
    run_after = models.DateTimeField(default=timezone.now)
    log = models.TextField(blank=True)
    result = models.TextField(blank=True)
    output = models.BinaryField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]

    @property
    def is_finished(self):
        return self.status in (self.Status.SUCCEEDED, self.Status.FAILED)
