"""Runs on every deploy (after migrate). Creates the dictionary, game modes and start words the first time;
later runs only add anything new and skip the slow start-word rating."""
from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Idempotent game setup for deploys."

    def handle(self, *args, **opts):
        from word_battle.models import StartWord

        first_time = not StartWord.objects.exists()
        call_command("wb_setup_defaults", skip_start_words=not first_time, stdout=self.stdout)
        self.stdout.write("Game setup done" + (" (first run: start words rated)." if first_time else "."))
