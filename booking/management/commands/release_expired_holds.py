from django.core.management.base import BaseCommand

from booking.services import expire_holds


class Command(BaseCommand):
    help = "Release expired booking holds."

    def handle(self, *args, **options):
        self.stdout.write(str(expire_holds()))
