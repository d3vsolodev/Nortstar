import json
import logging
from datetime import date
from decimal import Decimal
from functools import wraps

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, ProtectedError, Q, Sum
from django.db import connection
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import excel, forms, models, services, tasks

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
logger = logging.getLogger(__name__)


def staff_only(view):
    """Allow legacy staff plus the explicitly assigned operational roles."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not can_manage_inventory(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


def can_manage_inventory(user):
    return bool(user.is_authenticated and (
        user.is_staff or user.groups.filter(name__in=("Admin", "Warehouse staff")).exists()
    ))


def xlsx_response(content, filename):
    response = HttpResponse(content, content_type=XLSX)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def page(request, queryset, size=25):
    return Paginator(queryset, size).get_page(request.GET.get("page"))


def error_403(request, exception=None):
    return render(request, "403.html", status=403)


def error_404(request, exception=None):
    return render(request, "404.html", status=404)


def error_500(request):
    return render(request, "500.html", status=500)


def dashboard(request):
    balances = services.stock_levels()
    rows = services.stock_rows(levels=balances)
    alerts = services.low_stock(levels=balances)
    category_totals = {}
    for row in rows:
        category = row["product"].category.name
        category_totals[category] = category_totals.get(category, 0) + row["value"]
    top_categories = sorted(category_totals.items(), key=lambda item: item[1], reverse=True)[:6]
    category_max = max((abs(value) for _, value in top_categories), default=0)
    category_chart = [{"name": name, "value": value,
                       "width": round(float(abs(value) / category_max * 240)) if category_max else 0,
                       "y": index * 38 + 10}
                      for index, (name, value) in enumerate(top_categories)]

    today = timezone.localdate()
    month_keys = []
    for offset in range(5, -1, -1):
        month = today.month - offset
        year = today.year
        while month <= 0:
            month += 12
            year -= 1
        month_keys.append((year, month))
    first_year, first_month = month_keys[0]
    movement_counts = {(item["created_at__year"], item["created_at__month"]): item["count"]
                       for item in models.StockMovement.objects.filter(
                           created_at__date__gte=date(first_year, first_month, 1)
                       ).values("created_at__year", "created_at__month").annotate(count=Count("pk"))}
    movement_series = [{"label": date(year, month, 1).strftime("%b"),
                        "count": movement_counts.get((year, month), 0), "x": index * 72}
                       for index, (year, month) in enumerate(month_keys)]
    movement_max = max((item["count"] for item in movement_series), default=0)
    chart_width, chart_height = 360, 120
    for item in movement_series:
        item["y"] = round(chart_height - (item["count"] / movement_max * 95 if movement_max else 0))
    movement_points = " ".join(
        f"{round(20 + index * chart_width / max(len(movement_series) - 1, 1))},"
        f"{item['y'] + 10}"
        for index, item in enumerate(movement_series)
    )
    return render(request, "inventory/dashboard.html", {
        "product_count": models.Product.objects.filter(is_active=True).count(),
        "stock_value": sum(r["value"] for r in rows),
        "category_chart": category_chart,
        "movement_series": movement_series,
        "movement_total": sum(item["count"] for item in movement_series),
        "movement_points": movement_points,
        "alerts": alerts,
        "open_orders": models.PurchaseOrder.objects.filter(status__in=["ordered", "partial"]).count(),
        "recent": models.StockMovement.objects.select_related(
            "product", "source__warehouse", "destination__warehouse")[:8],
    })


def product_detail(request, pk):
    product = get_object_or_404(models.Product.objects.select_related("category", "supplier"), pk=pk)
    balances = services.stock_levels(product=product)
    locations = models.StockLocation.objects.filter(pk__in=[location_id for (_, location_id) in balances]) \
        .select_related("warehouse").in_bulk()
    quantity = sum(balances.values(), models.ZERO)
    average = services.average_costs([product.pk]).get(product.pk, (models.ZERO, product.cost_price))[1]
    stock_by_location = [
        {"location": locations[location_id], "quantity": qty}
        for (_, location_id), qty in balances.items() if qty
    ]
    stock_by_location.sort(key=lambda row: (row["location"].warehouse.code, row["location"].code))
    return render(request, "inventory/product_detail.html", {
        "product": product, "stock_by_location": stock_by_location, "quantity": quantity,
        "average_cost": average, "inventory_value": (quantity * average).quantize(Decimal("0.01")),
        "recent": product.movements.select_related(
            "source__warehouse", "destination__warehouse", "created_by")[:30],
        "is_low_stock": any(alert["product"].pk == product.pk for alert in services.low_stock()),
    })


def quick_search(request):
    term = request.GET.get("q", "").strip()[:80]
    results = []
    if len(term) >= 2:
        products = models.Product.objects.filter(Q(sku__icontains=term) | Q(name__icontains=term)) \
            .order_by("sku")[:6]
        results.extend({"label": f"{p.sku} · {p.name}", "kind": "Product",
                        "url": reverse("product_detail", args=[p.pk])} for p in products)
        orders = models.PurchaseOrder.objects.select_related("supplier").filter(
            Q(supplier__name__icontains=term) | Q(notes__icontains=term))
        if term.upper().startswith("PO-") and term[3:].isdigit():
            orders = orders | models.PurchaseOrder.objects.filter(pk=int(term[3:]))
        results.extend({"label": f"{o.number} · {o.supplier.name}", "kind": "Purchase order",
                        "url": reverse("order_detail", args=[o.pk])} for o in orders.distinct().order_by("-pk")[:6])
    return JsonResponse({"results": results[:10]})


@staff_only
@require_POST
def create_reorder_drafts(request):
    balances = services.stock_levels()
    totals = {}
    for (product_id, _location_id), quantity in balances.items():
        totals[product_id] = totals.get(product_id, models.ZERO) + quantity
    products = models.Product.objects.filter(is_active=True, reorder_level__gt=0,
                                              supplier__isnull=False).select_related("supplier")
    by_supplier = {}
    for product in products:
        shortfall = product.reorder_level - totals.get(product.pk, models.ZERO)
        if shortfall > 0:
            by_supplier.setdefault(product.supplier, []).append((product, shortfall))
    created = 0
    for supplier, suggestions in by_supplier.items():
        order = models.PurchaseOrder.objects.create(supplier=supplier,
            notes="Drafted from current reorder levels; review before placing.")
        models.PurchaseOrderLine.objects.bulk_create([
            models.PurchaseOrderLine(order=order, product=product, quantity=shortfall,
                                     unit_cost=product.cost_price)
            for product, shortfall in suggestions
        ])
        created += 1
    if created:
        messages.success(request, f"Created {created} draft reorder order(s) for review.")
    else:
        messages.info(request, "No reorder drafts were created. Check low-stock items have a supplier and reorder level.")
    return redirect("reports")


@require_POST
def assistant_chat(request):
    from .assistant import answer_inventory_question

    question = request.POST.get("message", "").strip()
    if not question or len(question) > 1200:
        return JsonResponse({"error": "Enter a question under 1,200 characters."}, status=400)
    now = timezone.now().timestamp()
    stored_calls = request.session.get("assistant_requests", [])
    recent_calls = [stamp for stamp in stored_calls if isinstance(stamp, (int, float)) and 0 <= now - stamp < 60]
    if len(recent_calls) >= 12:
        return JsonResponse({"error": "Please wait a minute before asking more questions."}, status=429)
    recent_calls.append(now)
    request.session["assistant_requests"] = recent_calls
    try:
        history = json.loads(request.POST.get("history", "[]"))
    except (TypeError, json.JSONDecodeError):
        history = []
    if not isinstance(history, list):
        history = []
    try:
        answer = answer_inventory_question(question, history)
    except Exception:
        logger.exception("Inventory assistant request failed")
        return JsonResponse({"error": "The assistant is unavailable right now. Please try again."}, status=503)
    response = JsonResponse({"answer": answer})
    response["Cache-Control"] = "no-store"
    return response


def health_check(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()
    return JsonResponse({"status": "ok"})


# --- master data -----------------------------------------------------------
# slug: (model, list columns)
MASTER = {
    "products": (models.Product, ["sku", "name", "category", "supplier", "reorder_level", "is_active"]),
    "categories": (models.Category, ["name"]),
    "suppliers": (models.Supplier, ["name", "contact_name", "email", "phone"]),
    "warehouses": (models.Warehouse, ["code", "name", "address"]),
    "locations": (models.StockLocation, ["warehouse", "code", "description"]),
    "reorder-rules": (models.ReorderRule, ["product", "warehouse", "level"]),
}


def master(slug):
    if slug not in MASTER:
        raise Http404
    return MASTER[slug]


def master_list(request, slug):
    model, columns = master(slug)
    queryset = model.objects.all()
    query = request.GET.get("q", "").strip()
    if query:
        condition = Q()
        for column in columns:
            field = model._meta.get_field(column)
            path = f"{column}__name" if field.is_relation else column
            if field.is_relation or field.get_internal_type() in ("CharField", "TextField", "EmailField"):
                condition |= Q(**{f"{path}__icontains": query})
        queryset = queryset.filter(condition)
    sort = request.GET.get("sort", "")
    allowed_sort = {field.name for field in model._meta.fields if field.name in columns}
    if sort.lstrip("-") in allowed_sort:
        queryset = queryset.order_by(sort)
    else:
        queryset = queryset.order_by(*[f"{name}__name" if model._meta.get_field(name).is_relation else name
                                       for name in columns[:1]])
    queryset = queryset.select_related(*[name for name in columns
                                         if model._meta.get_field(name).is_relation])
    objects = page(request, queryset)
    rows = [(obj, [getattr(obj, c) for c in columns]) for obj in objects]
    headers = [{"label": model._meta.get_field(c).verbose_name, "field": c,
                "next_sort": c if request.GET.get("sort") != c else f"-{c}"}
               for c in columns]
    query_params = request.GET.copy()
    query_params.pop("page", None)
    return render(request, "inventory/master_list.html", {
        "slug": slug, "title": model._meta.verbose_name_plural, "headers": headers, "rows": rows,
        "page_obj": objects, "query": query_params.urlencode(), "sort": sort})


@staff_only
def master_edit(request, slug, pk=None):
    model, _ = master(slug)
    instance = get_object_or_404(model, pk=pk) if pk else None
    form = forms.model_form(model)(request.POST or None, instance=instance)
    if form.is_valid():
        form.save()
        messages.success(request, "Saved.")
        return redirect("master_list", slug=slug)
    return render(request, "inventory/form.html", {
        "form": form, "title": f"{'Edit' if pk else 'New'} {model._meta.verbose_name}",
        "delete_url": reverse("master_delete", args=[slug, pk]) if pk else None})


@staff_only
@require_POST
def master_delete(request, slug, pk):
    model, _ = master(slug)
    try:
        get_object_or_404(model, pk=pk).delete()
        messages.success(request, "Deleted.")
    except ProtectedError:
        messages.error(request, "This record is in use and cannot be deleted.")
    return redirect("master_list", slug=slug)


# --- stock and movements ---------------------------------------------------
def stock_list(request):
    warehouse_id = request.GET.get("warehouse", "")
    warehouse = models.Warehouse.objects.filter(pk=warehouse_id).first() if warehouse_id.isdigit() else None
    rows = services.stock_rows(warehouse, request.GET.get("q", "").strip())
    query = request.GET.copy()
    query.pop("page", None)
    context = {"rows": rows, "page_obj": page(request, rows), "query": query.urlencode(),
               "total": sum(r["value"] for r in rows),
               "warehouses": models.Warehouse.objects.all()}
    partial = request.headers.get("HX-Request")
    return render(request, "inventory/_stock_table.html" if partial else "inventory/stock.html", context)


def filtered_movements(request):
    queryset = models.StockMovement.objects.select_related(
        "product", "source__warehouse", "destination__warehouse", "created_by")
    params = request.GET
    if params.get("type") in models.StockMovement.Type.values:
        queryset = queryset.filter(type=params["type"])
    if params.get("sku"):
        queryset = queryset.filter(product__sku__icontains=params["sku"].strip())
    for key, lookup in (("start", "created_at__date__gte"), ("end", "created_at__date__lte")):
        try:
            queryset = queryset.filter(**{lookup: date.fromisoformat(params.get(key, ""))})
        except ValueError:
            pass
    return queryset


def movement_list(request):
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "inventory/movements.html", {
        "page_obj": page(request, filtered_movements(request)),
        "types": models.StockMovement.Type.choices, "query": query.urlencode()})


@staff_only
def movement_new(request):
    initial = {"type": request.GET.get("type", "in")}
    form = forms.MovementForm(request.POST or None, initial=initial)
    if form.is_valid():
        data = form.cleaned_data
        # Ignore fields hidden for this movement type.
        if data["type"] == "in":
            data["source"] = None
        elif data["type"] == "out":
            data["destination"] = None
        try:
            movement = services.post_movement(user=request.user, **data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, f"Posted {movement}.")
            return redirect("movement_list")
    return render(request, "inventory/movement_form.html", {"form": form})


def availability(request):
    """HTMX fragment: stock of the chosen product by location."""
    product_id = request.GET.get("product", "")
    rows = []
    if product_id.isdigit():
        levels = services.stock_levels(product_id=product_id)
        locations = models.StockLocation.objects.select_related("warehouse").in_bulk()
        rows = sorted(((str(locations[loc]), qty) for (_, loc), qty in levels.items() if qty),
                      key=lambda r: r[0])
    return render(request, "inventory/_availability.html", {"rows": rows, "chosen": bool(product_id)})


# --- purchase orders -------------------------------------------------------
def order_list(request):
    query = request.GET.copy()
    queryset = models.PurchaseOrder.objects.select_related("supplier")
    term = request.GET.get("q", "").strip()
    if term:
        search = Q(supplier__name__icontains=term) | Q(notes__icontains=term)
        if term.upper().startswith("PO-") and term[3:].isdigit():
            search |= Q(pk=int(term[3:]))
        queryset = queryset.filter(search)
    status = request.GET.get("status", "")
    if status in models.PurchaseOrder.Status.values:
        queryset = queryset.filter(status=status)
    query.pop("page", None)
    return render(request, "inventory/orders.html", {
        "page_obj": page(request, queryset), "query": query.urlencode(),
        "statuses": models.PurchaseOrder.Status.choices})


@staff_only
def order_new(request):
    form = forms.OrderForm(request.POST or None)
    if form.is_valid():
        return redirect("order_detail", pk=form.save().pk)
    return render(request, "inventory/form.html", {"form": form, "title": "New purchase order"})


def order_detail(request, pk):
    order = get_object_or_404(models.PurchaseOrder.objects.select_related("supplier"), pk=pk)
    line_form = forms.LineForm()
    if request.method == "POST":
        if not can_manage_inventory(request.user):
            raise PermissionDenied
        action = request.POST.get("action")
        try:
            if action == "add_line":
                if order.status != order.Status.DRAFT:
                    raise ValidationError("Lines can only be added to a draft.")
                line_form = forms.LineForm(request.POST)
                if not line_form.is_valid():
                    raise ValidationError("Check the line fields.")
                line = line_form.save(commit=False)
                line.order = order
                line.save()
            elif action == "place":
                services.place_order(order)
            elif action == "cancel":
                services.cancel_order(order)
            elif action == "receive":
                location_id = request.POST.get("location", "")
                location = models.StockLocation.objects.filter(pk=location_id).first() \
                    if location_id.isdigit() else None
                if not location:
                    raise ValidationError("Choose a receiving location.")
                quantities = {k[4:]: v for k, v in request.POST.items() if k.startswith("qty_")}
                services.receive_order(order, location, quantities, request.user)
                messages.success(request, "Goods received.")
            return redirect("order_detail", pk=pk)
        except (ValidationError, ArithmeticError, ValueError) as exc:
            messages.error(request, " ".join(getattr(exc, "messages", ["Enter valid numbers."])))
            order.refresh_from_db()
    lines = list(order.lines.select_related("product").annotate(received_total=Sum("movements__quantity")))
    return render(request, "inventory/order_detail.html", {
        "order": order, "lines": lines, "line_form": line_form,
        "locations": models.StockLocation.objects.select_related("warehouse")})


# --- reports, import, tasks ------------------------------------------------
def reports(request):
    alerts = services.low_stock()
    alerts_page = page(request, alerts)
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "inventory/reports.html", {
        "alerts": alerts_page, "page_obj": alerts_page, "query": query.urlencode()})


def export(request, kind):
    if kind == "valuation":
        if models.Product.objects.filter(is_active=True).count() > 1000:
            tasks.enqueue("valuation_report")
            messages.info(request, "Large valuation export queued. Download it from Background tasks when it completes.")
            return redirect("task_list")
        return xlsx_response(excel.valuation_report(), "valuation.xlsx")
    if kind == "movements":
        queryset = filtered_movements(request)
        if queryset.count() > 10000:
            tasks.enqueue("movement_report", {
                key: request.GET.get(key, "")[:80] for key in ("type", "sku", "start", "end")
            })
            messages.info(request, "Large movement export queued. Download it from Background tasks when it completes.")
            return redirect("task_list")
        return xlsx_response(excel.movements_report(queryset), "movements.xlsx")
    if kind == "low-stock":
        if models.Product.objects.filter(is_active=True).count() > 1000:
            tasks.enqueue("low_stock_report")
            messages.info(request, "Large low-stock export queued. Download it from Background tasks when it completes.")
            return redirect("task_list")
        return xlsx_response(excel.low_stock_report(), "low-stock.xlsx")
    raise Http404


@staff_only
def import_view(request):
    form = forms.ImportForm(request.POST or None, request.FILES or None)
    errors, counts = [], None
    if form.is_valid():
        try:
            counts = excel.import_workbook(form.cleaned_data["file"], request.user)
        except ValidationError as exc:
            errors = exc.messages
    return render(request, "inventory/import.html", {"form": form, "errors": errors, "counts": counts})


def task_list(request):
    items = list(models.BackgroundTask.objects.defer("output")[:20])
    for item in items:
        item.label = tasks.REGISTRY.get(item.name, (item.name,))[0]
    context = {"tasks": items, "registry": [(k, v[0]) for k, v in tasks.REGISTRY.items()]}
    partial = request.headers.get("HX-Request")
    return render(request, "inventory/_task_table.html" if partial else "inventory/tasks.html", context)


@staff_only
@require_POST
def task_start(request):
    name = request.POST.get("name")
    if name in tasks.REGISTRY:
        tasks.enqueue(name)
        messages.success(request, "Task queued.")
    return redirect("task_list")


def task_download(request, pk):
    task = get_object_or_404(models.BackgroundTask, pk=pk, status="succeeded", output__isnull=False)
    return xlsx_response(bytes(task.output), f"{task.name}-{task.pk}.xlsx")
