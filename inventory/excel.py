"""Excel import/export with OpenPyXL."""
import io
import zipfile
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from . import services
from .models import Category, Product, StockLocation, StockMovement, Supplier, Warehouse

# sheet name -> (required columns, optional columns)
SHEETS = {
    "Suppliers": (["name"], ["contact_name", "email", "phone"]),
    "Warehouses": (["code", "name"], ["address"]),
    "Locations": (["warehouse_code", "code"], ["description"]),
    "Products": (["sku", "name", "category"],
                 ["supplier", "unit", "cost_price", "reorder_level", "allow_negative"]),
    "OpeningStock": (["sku", "warehouse_code", "location_code", "quantity", "reference"], ["unit_cost"]),
}


def build_workbook(sheets):
    """sheets = [(title, headers, rows)] -> xlsx bytes."""
    book = Workbook()
    book.remove(book.active)
    for title, headers, rows in sheets:
        sheet = book.create_sheet(title)
        sheet.append(headers)
        for row in rows:
            sheet.append(row)
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"  # never let user text run as a formula
        for index, header in enumerate(headers, 1):
            sheet[f"{get_column_letter(index)}1"].font = Font(bold=True)
            width = max([len(str(header))] + [len(str(r[index - 1] or "")) for r in rows])
            sheet.column_dimensions[get_column_letter(index)].width = min(width + 3, 50)
        sheet.freeze_panes = "A2"
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def valuation_report():
    rows = services.stock_rows()
    data = [[r["product"].sku, r["product"].name, r["location"].warehouse.code, r["location"].code,
             r["quantity"], r["cost"].quantize(Decimal("0.0001")), r["value"]] for r in rows]
    data.append(["TOTAL", "", "", "", None, None, sum((r["value"] for r in rows), Decimal("0"))])
    return build_workbook([("Valuation",
                            ["SKU", "Product", "Warehouse", "Location", "Quantity", "Avg cost", "Value"], data)])


def movements_report(queryset):
    data = []
    for m in queryset.select_related("product", "source__warehouse", "destination__warehouse", "created_by"):
        data.append([m.pk, timezone.localtime(m.created_at).replace(tzinfo=None), m.get_type_display(),
                     m.product.sku, str(m.source or ""), str(m.destination or ""), m.quantity, m.unit_cost,
                     m.reference, m.note, str(m.created_by or "")])
    return build_workbook([("Movements", ["ID", "Date", "Type", "SKU", "From", "To", "Quantity",
                                          "Unit cost", "Reference", "Note", "User"], data)])


def low_stock_report():
    data = [[a["product"].sku, a["product"].name, a["scope"], a["quantity"], a["level"], a["shortfall"],
             str(a["product"].supplier or "")] for a in services.low_stock()]
    return build_workbook([("Low stock", ["SKU", "Product", "Scope", "On hand", "Reorder level",
                                          "Shortfall", "Supplier"], data)])


def _text(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return "" if value is None else str(value).strip()


def _number(value, column):
    try:
        number = Decimal(_text(value))
    except InvalidOperation:
        raise ValidationError(f"{column} must be a number.")
    if not number.is_finite() or number < 0:
        raise ValidationError(f"{column} must be zero or more.")
    return number


def _save(model, lookup, values):
    obj = model.objects.filter(**lookup).first() or model(**lookup)
    for key, value in values.items():
        setattr(obj, key, value)
    obj.full_clean()
    obj.save()


def _import_row(sheet, row, present, user, counts):
    # Blank cells in optional columns leave the existing value alone.
    extra = {k: _text(row[k]) for k in present if _text(row.get(k))}
    if sheet == "Suppliers":
        _save(Supplier, {"name": _text(row["name"])},
              {k: extra[k] for k in ("contact_name", "email", "phone") if k in extra})
    elif sheet == "Warehouses":
        values = {"name": _text(row["name"])}
        if "address" in extra:
            values["address"] = extra["address"]
        _save(Warehouse, {"code": _text(row["code"])}, values)
    elif sheet == "Locations":
        warehouse = Warehouse.objects.get(code=_text(row["warehouse_code"]))
        _save(StockLocation, {"warehouse": warehouse, "code": _text(row["code"])},
              {"description": extra["description"]} if "description" in extra else {})
    elif sheet == "Products":
        name = _text(row["category"])
        category = Category.objects.filter(name=name).first() or Category(name=name)
        if not category.pk:
            category.full_clean()
            category.save()
        values = {"name": _text(row["name"]), "category": category}
        if "supplier" in extra:
            values["supplier"] = Supplier.objects.get(name=extra["supplier"])
        if "unit" in extra:
            values["unit"] = extra["unit"]
        for key in ("cost_price", "reorder_level"):
            if key in extra:
                values[key] = _number(extra[key], key)
        if "allow_negative" in extra:
            flag = extra["allow_negative"].lower()
            if flag not in ("yes", "no", "true", "false", "1", "0"):
                raise ValidationError("allow_negative must be yes or no.")
            values["allow_negative"] = flag in ("yes", "true", "1")
        _save(Product, {"sku": _text(row["sku"])}, values)
    else:
        product = Product.objects.select_for_update().get(sku=_text(row["sku"]))
        location = StockLocation.objects.get(warehouse__code=_text(row["warehouse_code"]),
                                             code=_text(row["location_code"]))
        reference = _text(row["reference"])
        if not reference:
            raise ValidationError("reference is required.")
        if StockMovement.objects.filter(product=product, destination=location, reference=reference,
                                        type=StockMovement.Type.IN).exists():
            counts["skipped"] += 1  # already imported: re-running a file must not double stock
            return
        services.post_movement(
            type=StockMovement.Type.IN, product=product, destination=location, reference=reference,
            quantity=_number(row["quantity"], "quantity"), user=user, note="Excel import",
            unit_cost=_number(extra["unit_cost"], "unit_cost") if "unit_cost" in extra else None)
    counts[sheet] = counts.get(sheet, 0) + 1


def import_workbook(file, user=None):
    """Import all sheets in one transaction. Any bad row rejects the whole file."""
    try:
        book = load_workbook(file, read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, OSError, ValueError):
        raise ValidationError("This is not a readable .xlsx file.")
    if not set(SHEETS) & set(book.sheetnames):
        raise ValidationError(f"No recognised sheets. Expected: {', '.join(SHEETS)}.")
    errors, counts = [], {"skipped": 0}
    with transaction.atomic():
        for sheet, (required, optional) in SHEETS.items():
            if sheet not in book.sheetnames:
                continue
            rows = book[sheet].iter_rows(values_only=True)
            headers = [_text(h).lower() for h in next(rows, [])]
            missing = [c for c in required if c not in headers]
            if missing:
                errors.append(f"{sheet}: missing columns {', '.join(missing)}")
                continue
            for number, values in enumerate(rows, 2):
                if all(v is None for v in values):
                    continue
                row = {h: (values[i] if i < len(values) else None) for i, h in enumerate(headers)}
                try:
                    with transaction.atomic():
                        _import_row(sheet, row, [c for c in optional if c in headers], user, counts)
                except ValidationError as exc:
                    errors.append(f"{sheet} row {number}: {' '.join(exc.messages)}")
                except (Supplier.DoesNotExist, Warehouse.DoesNotExist, Product.DoesNotExist,
                        StockLocation.DoesNotExist) as exc:
                    errors.append(f"{sheet} row {number}: {exc}")
        if errors:
            raise ValidationError(errors[:50])
    return counts
