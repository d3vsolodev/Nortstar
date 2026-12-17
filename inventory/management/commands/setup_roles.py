"""Idempotently create the inventory role groups used by server-side guards."""
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create Admin, Warehouse staff, and Viewer groups for inventory access."

    def handle(self, *args, **options):
        for name in ("Admin", "Warehouse staff", "Viewer"):
            _, created = Group.objects.get_or_create(name=name)
            self.stdout.write(f"{'Created' if created else 'Ready'} group: {name}")
