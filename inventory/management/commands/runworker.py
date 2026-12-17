import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from inventory import tasks


class Command(BaseCommand):
    help = "Process background tasks."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Exit when no task is due.")

    def handle(self, *args, once=False, **options):
        self.stdout.write("Worker started. Ctrl+C to stop.")
        try:
            while True:
                close_old_connections()
                task = tasks.run_next()
                if task:
                    self.stdout.write(f"Task {task.pk} {task.name}: {task.status} (attempt {task.attempts})")
                elif once:
                    return
                else:
                    time.sleep(1)
        except KeyboardInterrupt:
            self.stdout.write("Worker stopped.")
