from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.urls import include, path
from django.views.generic import RedirectView

from inventory import auth

urlpatterns = [
    # No password sign-in anywhere, including the admin site.
    path("admin/login/", login_not_required(RedirectView.as_view(pattern_name="login"))),
    path("admin/", admin.site.urls),
    path("login/", auth.login_page, name="login"),
    path("auth/firebase/", auth.firebase_login, name="firebase_login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", include("inventory.urls")),
]

handler403 = "inventory.views.error_403"
handler404 = "inventory.views.error_404"
handler500 = "inventory.views.error_500"
