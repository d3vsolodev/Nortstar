from django.conf import settings


def _can_manage_inventory(user):
    return bool(user.is_authenticated and (
        user.is_staff or user.groups.filter(name__in=("Admin", "Warehouse staff")).exists()
    ))


def assistant_status(request):
    return {
        "assistant_ai_enabled": bool(settings.OPENAI_API_KEY),
        "app_name": settings.APP_NAME,
        "can_manage_inventory": _can_manage_inventory(request.user),
    }
