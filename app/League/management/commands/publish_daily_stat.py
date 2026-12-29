from datetime import date
import subprocess
import sys
from time import monotonic, sleep

from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections
from django.utils import timezone
from neo4j.exceptions import DriverError, Neo4jError

from League.models import TrackedPlayer
from League.player_tracking import check_player_updates
from League.stat_publication import prepare_stat_candidates, publish_daily_stat, unused_candidates


CANDIDATE_RESERVE = 7
MAINTENANCE_TIMEOUT = 180


class Command(BaseCommand):
    help = "Publish one new graph stat per local calendar day."

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--watch", action="store_true", help="Check continuously for the next publication day.")
        mode.add_argument("--date", type=date.fromisoformat, help="Fill a missed publication day (YYYY-MM-DD).")
        mode.add_argument("--maintenance-only", action="store_true", help="Refresh player alerts and the stat reserve without publishing.")

    def handle(self, *args, **options):
        if options["maintenance_only"]:
            cutoff = timezone.now().timestamp()
            prepare_stat_candidates(cutoff, minimum=CANDIDATE_RESERVE)
            check_player_updates()
            return

        if not options["watch"]:
            post, created = publish_daily_stat(options["date"])
            if post is None:
                self.stdout.write("No unpublished stat is available today.")
            elif not created:
                self.stdout.write(f"{post.publication_date} already has a stat.")
            else:
                self.report(post)
            if options["date"] is None:
                self.run_maintenance()
            return

        next_tracking_check = monotonic()
        while True:
            close_old_connections()
            try:
                post, created = publish_daily_stat()
                if created:
                    self.report(post)
                if monotonic() >= next_tracking_check:
                    check_player_updates()
                    next_tracking_check = monotonic() + 300
                sleep(60 if post else 300)
            except (DatabaseError, DriverError, Neo4jError) as error:
                self.stderr.write(f"Daily stat publication failed temporarily: {error}")
                sleep(60)

    def report(self, post):
        self.stdout.write(f"Published {post.publication_date}: {post.snapshot['headline']}")

    def run_maintenance(self):
        if unused_candidates(timezone.now().timestamp()).count() >= CANDIDATE_RESERVE and not TrackedPlayer.objects.exists():
            return
        close_old_connections()
        try:
            subprocess.run(
                [sys.executable, "-m", "django", "publish_daily_stat", "--maintenance-only"],
                check=True,
                timeout=MAINTENANCE_TIMEOUT,
            )
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as error:
            self.stderr.write(f"Stat maintenance will retry on the next run ({type(error).__name__}).")
