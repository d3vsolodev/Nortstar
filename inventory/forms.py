from django import forms

from . import models


class Styled:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs["class"] = "form-check-input d-block"
            elif isinstance(widget, forms.Select):
                widget.attrs["class"] = "form-select"
            else:
                widget.attrs["class"] = "form-control"


def model_form(model):
    base = type("Base", (Styled, forms.ModelForm), {})
    return forms.modelform_factory(model, form=base, fields="__all__")


class MovementForm(Styled, forms.Form):
    type = forms.ChoiceField(choices=models.StockMovement.Type.choices)
    product = forms.ModelChoiceField(models.Product.objects.filter(is_active=True))
    source = forms.ModelChoiceField(models.StockLocation.objects.select_related("warehouse"), required=False,
                                    label="From location")
    destination = forms.ModelChoiceField(models.StockLocation.objects.select_related("warehouse"),
                                         required=False, label="To location")
    quantity = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0.01)
    unit_cost = forms.DecimalField(max_digits=12, decimal_places=4, min_value=0, required=False,
                                   help_text="Only used when stock is added. Blank uses current average.")
    reference = forms.CharField(max_length=60, required=False)
    note = forms.CharField(max_length=200, required=False, help_text="Required for adjustments.")


class OrderForm(Styled, forms.ModelForm):
    class Meta:
        model = models.PurchaseOrder
        fields = ["supplier", "expected_date", "notes"]
        widgets = {"expected_date": forms.DateInput(attrs={"type": "date"})}


class LineForm(Styled, forms.ModelForm):
    class Meta:
        model = models.PurchaseOrderLine
        fields = ["product", "quantity", "unit_cost"]


class ImportForm(Styled, forms.Form):
    file = forms.FileField(label="Excel workbook (.xlsx)")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["file"].widget.attrs.update({
            "class": "drop-zone-input",
            "accept": ".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "aria-describedby": "upload-help",
        })

    def clean_file(self):
        file = self.cleaned_data["file"]
        if not file.name.lower().endswith(".xlsx") or file.size > 5 * 1024 * 1024:
            raise forms.ValidationError("Upload an .xlsx file no larger than 5 MB.")
        return file
