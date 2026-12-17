from django.contrib.auth.decorators import login_not_required
from django.urls import path

from . import views

urlpatterns = [
    path("healthz", login_not_required(views.health_check), name="health_check"),
    path("", views.dashboard, name="dashboard"),
    path("assistant/chat/", views.assistant_chat, name="assistant_chat"),
    path("stock/", views.stock_list, name="stock"),
    path("products/<int:pk>/", views.product_detail, name="product_detail"),
    path("products/search/", views.quick_search, name="quick_search"),
    path("stock/availability/", views.availability, name="availability"),
    path("movements/", views.movement_list, name="movement_list"),
    path("movements/new/", views.movement_new, name="movement_new"),
    path("orders/", views.order_list, name="order_list"),
    path("orders/new/", views.order_new, name="order_new"),
    path("orders/<int:pk>/", views.order_detail, name="order_detail"),
    path("reports/", views.reports, name="reports"),
    path("reports/reorder-drafts/", views.create_reorder_drafts, name="create_reorder_drafts"),
    path("reports/<slug:kind>.xlsx", views.export, name="export"),
    path("import/", views.import_view, name="import"),
    path("tasks/", views.task_list, name="task_list"),
    path("tasks/start/", views.task_start, name="task_start"),
    path("tasks/<int:pk>/download/", views.task_download, name="task_download"),
    path("data/<slug:slug>/", views.master_list, name="master_list"),
    path("data/<slug:slug>/new/", views.master_edit, name="master_new"),
    path("data/<slug:slug>/<int:pk>/", views.master_edit, name="master_edit"),
    path("data/<slug:slug>/<int:pk>/delete/", views.master_delete, name="master_delete"),
]
