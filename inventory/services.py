"""All stock rules live here. Every write to the ledger goes through post_movement()."""
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum

from .models import (ZERO, Product, PurchaseOrder, PurchaseOrderLine, ReorderRule,
                     StockLocation, StockMovement)

Type = StockMovement.Type


def stock_levels(**filters):
    """Return {(product_id, location_id): quantity} = incoming minus outgoing."""
    levels = defaultdict(lambda: ZERO)
    for field, sign in (("destination", 1), ("source", -1)):
        rows = (StockMovement.objects.filter(**filters, **{f"{field}__isnull": False})
                .values("product_id", f"{field}_id").annotate(total=Sum("quantity")).order_by())
        for row in rows:
            levels[row["product_id"], row[f"{field}_id"]] += sign * row["total"]
    return levels


def stock_at(product, location):
    return stock_levels(product=product).get((product.pk, location.pk), ZERO)


def average_costs(product_ids=None):
    """Moving weighted average cost per product, replayed from the ledger.

    Returns {product_id: (quantity_on_hand, average_cost)}.
    """
    qs = StockMovement.objects.all()
    if product_ids is not None:
        qs = qs.filter(product_id__in=product_ids)
    state = {}
    rows = qs.order_by("id").values_list("product_id", "source_id", "destination_id", "quantity", "unit_cost")
    # Larger batches reduce cursor round trips while preserving the exact ledger order
    # and Decimal arithmetic of the weighted-average replay.
    for product_id, source, destination, qty, cost in rows.iterator(chunk_size=5000):
        on_hand, average = state.get(product_id, (ZERO, ZERO))
        if source and destination:  # transfer: total and cost unchanged
            pass
        elif destination:
            if on_hand <= 0:
                average = cost
            else:
                average = (on_hand * average + qty * cost) / (on_hand + qty)
            on_hand += qty
        else:
            on_hand -= qty
        state[product_id] = (on_hand, average)
    return state


@transaction.atomic
def post_movement(*, type, product, quantity, source=None, destination=None, unit_cost=None,
                  reference="", note="", user=None, po_line=None):
    quantity = Decimal(str(quantity))
    if not quantity.is_finite() or quantity <= 0 or quantity != quantity.quantize(Decimal("0.01")):
        raise ValidationError("Quantity must be greater than zero, with at most 2 decimal places.")

    needs = {Type.IN: (False, True), Type.OUT: (True, False), Type.TRANSFER: (True, True)}
    if type == Type.ADJUST:
        if bool(source) == bool(destination):
            raise ValidationError("An adjustment needs exactly one location: destination to add, source to remove.")
    elif type not in needs:
        raise ValidationError("Unknown movement type.")
    elif (bool(source), bool(destination)) != needs[type]:
        raise ValidationError(f"Wrong locations for {Type(type).label.lower()}.")
    if source and destination and source.pk == destination.pk:
        raise ValidationError("Source and destination must be different.")
    if type == Type.ADJUST and not note.strip():
        raise ValidationError("An adjustment needs a note explaining why.")

    # Row lock: concurrent postings for one product run one at a time.
    product = Product.objects.select_for_update().get(pk=product.pk)

    if source and not product.allow_negative:
        available = stock_at(product, source)
        if quantity > available:
            raise ValidationError(
                f"Not enough stock of {product.sku} at {source}: {available:.2f} available, {quantity} requested.")

    # Only stock entering the business can set a new cost; the rest moves at average.
    entering = destination and not source
    if not entering or unit_cost is None:
        on_hand, average = average_costs([product.pk]).get(product.pk, (ZERO, ZERO))
        unit_cost = average if on_hand > 0 else product.cost_price
    unit_cost = Decimal(str(unit_cost)).quantize(Decimal("0.0001"), ROUND_HALF_UP)
    if unit_cost < 0:
        raise ValidationError("Unit cost cannot be negative.")

    return StockMovement.objects.create(
        type=type, product=product, source=source, destination=destination, quantity=quantity,
        unit_cost=unit_cost, reference=reference, note=note, created_by=user, po_line=po_line)


@transaction.atomic
def place_order(order):
    order = PurchaseOrder.objects.select_for_update().get(pk=order.pk)
    if order.status != PurchaseOrder.Status.DRAFT:
        raise ValidationError("Only a draft order can be placed.")
    if not order.lines.exists():
        raise ValidationError("Add at least one line first.")
    order.status = PurchaseOrder.Status.ORDERED
    order.save(update_fields=["status"])


@transaction.atomic
def cancel_order(order):
    order = PurchaseOrder.objects.select_for_update().get(pk=order.pk)
    if order.status not in (PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.ORDERED):
        raise ValidationError("An order with receipts, or already closed, cannot be cancelled.")
    order.status = PurchaseOrder.Status.CANCELLED
    order.save(update_fields=["status"])


@transaction.atomic
def receive_order(order, location: StockLocation, quantities, user=None):
    """Receive goods against an order. quantities = {line_id: quantity}. All or nothing."""
    order = PurchaseOrder.objects.select_for_update().get(pk=order.pk)
    if order.status not in (PurchaseOrder.Status.ORDERED, PurchaseOrder.Status.PARTIAL):
        raise ValidationError("Goods can only be received against a placed, open order.")
    wanted = {int(k): Decimal(str(v)) for k, v in quantities.items() if v not in (None, "") and Decimal(str(v)) != 0}
    if not wanted:
        raise ValidationError("Enter a quantity for at least one line.")
    lines = {line.pk: line for line in
             PurchaseOrderLine.objects.filter(order=order).select_related("product")
             .annotate(received_total=Sum("movements__quantity"))}
    if set(wanted) - set(lines):
        raise ValidationError("That line does not belong to this order.")
    # Lock products in a stable order to avoid deadlocks between receipts.
    for line_id in sorted(wanted, key=lambda i: lines[i].product_id):
        line, qty = lines[line_id], wanted[line_id]
        if qty > line.outstanding:
            raise ValidationError(f"{line.product.sku}: only {line.outstanding} outstanding.")
        post_movement(type=Type.IN, product=line.product, quantity=qty, destination=location,
                      unit_cost=line.unit_cost, reference=order.number, user=user, po_line=line)
        line.received_total = (line.received_total or ZERO) + qty
    complete = all(line.outstanding <= 0 for line in lines.values())
    order.status = PurchaseOrder.Status.RECEIVED if complete else PurchaseOrder.Status.PARTIAL
    order.save(update_fields=["status"])


def low_stock(levels=None):
    """Active products at or below a reorder level (overall, or per warehouse rule)."""
    if levels is None:
        levels = stock_levels()
    total, by_warehouse = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    warehouse_of = dict(StockLocation.objects.values_list("id", "warehouse_id"))
    for (product_id, location_id), qty in levels.items():
        total[product_id] += qty
        by_warehouse[product_id, warehouse_of[location_id]] += qty

    alerts = []
    for product in Product.objects.filter(is_active=True, reorder_level__gt=0).select_related("supplier"):
        if total[product.pk] <= product.reorder_level:
            alerts.append({"product": product, "scope": "All warehouses", "quantity": total[product.pk],
                           "level": product.reorder_level})
    rules = ReorderRule.objects.filter(product__is_active=True, level__gt=0).select_related(
        "product__supplier", "warehouse")
    for rule in rules:
        qty = by_warehouse[rule.product_id, rule.warehouse_id]
        if qty <= rule.level:
            alerts.append({"product": rule.product, "scope": rule.warehouse.code, "quantity": qty,
                           "level": rule.level})
    for alert in alerts:
        alert["shortfall"] = alert["level"] - alert["quantity"]
    return sorted(alerts, key=lambda a: (a["product"].sku, a["scope"]))


def stock_rows(warehouse=None, query="", levels=None):
    source_levels = stock_levels() if levels is None else levels
    levels = {k: v for k, v in source_levels.items() if v != 0}
    locations = StockLocation.objects.select_related("warehouse").in_bulk()
    products = Product.objects.select_related("category").in_bulk()
    costs = average_costs()
    rows = []
    for (product_id, location_id), qty in levels.items():
        product, location = products[product_id], locations[location_id]
        if warehouse and location.warehouse_id != warehouse.pk:
            continue
        if query and query.lower() not in f"{product.sku} {product.name} {product.category.name}".lower():
            continue
        cost = costs[product_id][1]
        rows.append({"product": product, "location": location, "quantity": qty, "cost": cost,
                     "value": (qty * cost).quantize(Decimal("0.01"), ROUND_HALF_UP)})
    return sorted(rows, key=lambda r: (r["product"].sku, str(r["location"])))
