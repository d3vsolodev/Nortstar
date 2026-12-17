from django.contrib import admin

from . import models

for model in (models.Category, models.Supplier, models.Warehouse, models.StockLocation,
              models.Product, models.ReorderRule):
    admin.site.register(model)


@admin.register(models.StockMovement)
class MovementAdmin(admin.ModelAdmin):
    """Read-only: the ledger is written only by services.post_movement()."""
    list_display = ["id", "created_at", "type", "product", "source", "destination", "quantity", "reference"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
