from collections import defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from neomodel import db

from League.graph import TEAM_STATS, api_game_status, get_plays, import_game
from League.rosters import import_rosters


class Command(BaseCommand):
    help = "Import NFL schedules into Neo4j and optionally queue play-by-play by ESPN game date."

    def add_arguments(self, parser):
        parser.add_argument("first_season", type=int)
        parser.add_argument("last_season", type=int)
        parser.add_argument("--queue-plays", action="store_true")
        parser.add_argument("--structured-only", action="store_true", help="Queue plays and box scores without AI parsing.")
        parser.add_argument("--refresh-last-season", action="store_true")
        parser.add_argument("--max-days", type=int, help="Maximum new play-by-play dates to queue.")

    def handle(self, *args, **options):
        first = options["first_season"]
        last = options["last_season"]
        max_days = options["max_days"]
        if first > last or (max_days is not None and max_days < 1):
            raise CommandError("Provide an ascending season range and a positive --max-days.")

        kickoff_cutoff = datetime.now(timezone.utc).timestamp()
        eastern = ZoneInfo("America/New_York")
        game_days = defaultdict(set)
        for season in range(first, last + 1):
            source = TEAM_STATS.get_season_games("1", season, refresh=options["refresh_last_season"] and season == last)
            if not source:
                raise CommandError(f"API-Sports returned no NFL games for {season}.")

            games = {}
            for entry in source:
                game = entry["game"]
                kickoff = game["date"]["timestamp"]
                if not kickoff or kickoff > kickoff_cutoff:
                    continue
                if any(not entry["teams"][side]["id"] for side in ("home", "away")):
                    continue
                games[game["id"]] = entry
                status = api_game_status(game)
                has_scores = all(entry["scores"][side]["total"] is not None for side in ("home", "away"))
                is_club_game = all(entry["teams"][side]["id"] in range(1, 33) for side in ("home", "away"))
                may_be_finished = (
                    season == last and status in {"NS", "Q1", "Q2", "Q3", "Q4", "HT", "OT"}
                    and kickoff <= kickoff_cutoff - 8 * 3600
                )
                if is_club_game and (status in {"FT", "AOT"} or (status is None and has_scores) or may_be_finished):
                    game_days[datetime.fromtimestamp(kickoff, eastern).strftime("%Y%m%d")].add(game["id"])

            with db.transaction:
                for entry in games.values():
                    import_game(entry)
            self.stdout.write(f"{season}: imported {len(games)} games with known teams and elapsed kickoffs.")

        rosters, memberships = import_rosters(first, last)
        self.stdout.write(f"Linked {memberships} player memberships across {rosters} team rosters.")
        self.stdout.write(
            f"Found {sum(map(len, game_days.values()))} eligible club games on {len(game_days)} ESPN dates."
        )
        if options["queue_plays"]:
            self.queue_plays(game_days, max_days, enrich=not options["structured_only"])

    def queue_plays(self, game_days, max_days, *, enrich):
        # A failed job remains eligible for retry because the graph writes are idempotent.
        task_result = apps.get_model("django_tasks_database", "DBTaskResult")
        scheduled = set()
        for args_kwargs in task_result.objects.filter(
            task_path="League.graph.get_plays", status__in=["READY", "RUNNING", "SUCCESSFUL"]
        ).values_list("args_kwargs", flat=True):
            args = args_kwargs["args"]
            if len(args) >= 2 and (args[2] if len(args) == 3 else True) == enrich:
                scheduled.add((args[0], tuple(args[1])))

        queued = 0
        for game_date, game_ids in sorted(game_days.items(), reverse=True):
            game_ids = sorted(game_ids)
            if (game_date, tuple(game_ids)) in scheduled:
                continue
            task = get_plays.using(priority=-10) if enrich else get_plays
            result = task.enqueue(game_date, game_ids, enrich)
            self.stdout.write(f"{game_date}: queued {len(game_ids)} games in task {result.id}")
            queued += 1
            if queued == max_days:
                break
        self.stdout.write(f"Queued {queued} new play-by-play dates.")
