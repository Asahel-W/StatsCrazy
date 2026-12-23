from time import monotonic, sleep

from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections
from neo4j.exceptions import DriverError, Neo4jError

from League.player_tracking import check_player_updates
from League.stat_publication import publish_daily_stat


class Command(BaseCommand):
    help = "Publish one new graph stat per local calendar day."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true", help="Check continuously for the next publication day.")

    def handle(self, *args, **options):
        if not options["watch"]:
            post, created = publish_daily_stat()
            check_player_updates()
            if post is None:
                self.stdout.write("No unpublished stat is available today.")
            elif not created:
                self.stdout.write(f"{post.publication_date} already has a stat.")
            else:
                self.report(post)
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
