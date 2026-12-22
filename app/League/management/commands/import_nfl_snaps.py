import csv
from collections import defaultdict
from io import TextIOWrapper
from urllib.request import urlopen

from django.core.management.base import BaseCommand, CommandError
from neomodel import db

from League.nflverse import nflverse_game_ids, team_code
from League.play_import import normalize_name
from League.stats_import import number
from League.util import parse_name


SNAPS = "https://github.com/nflverse/nflverse-data/releases/download/snap_counts/snap_counts_{season}.csv"


class Command(BaseCommand):
    help = "Load PFR snap counts published by nflverse into player appearances."

    def add_arguments(self, parser):
        parser.add_argument("first_season", type=int)
        parser.add_argument("last_season", type=int)

    def handle(self, *args, **options):
        first, last = options["first_season"], options["last_season"]
        if first > last:
            raise CommandError("Provide an ascending season range.")

        games = nflverse_game_ids(first, last)
        roster = self.player_ids(first, last)
        for season in range(first, last + 1):
            records = []
            unmatched = 0
            with urlopen(SNAPS.format(season=season), timeout=60) as response:
                for row in csv.DictReader(TextIOWrapper(response, encoding="utf-8-sig")):
                    team = team_code(row["team"])
                    game_id = games.get(row["game_id"])
                    first_name, last_name = parse_name(row["player"])
                    if not game_id or not first_name or not last_name:
                        unmatched += 1
                        continue
                    key = (season, team, normalize_name(first_name), normalize_name(last_name))
                    matches = roster.get(key, ())
                    if len(matches) != 1:
                        unmatched += 1
                        continue
                    snaps = [number(row[field]) for field in ("offense_snaps", "defense_snaps", "st_snaps")]
                    if not any(snaps):
                        continue
                    records.append({
                        "game": game_id, "team": team, "player": next(iter(matches)),
                        "position": row["position"] or None,
                        "offensive": snaps[0], "defensive": snaps[1], "special_teams": snaps[2],
                    })
            self.save(records)
            self.stdout.write(f"{season}: wrote {len(records)} snap-count rows; {unmatched} source rows could not be matched.")

    def player_ids(self, first, last):
        rows, _ = db.cypher_query(
            """
            MATCH (player:Player)-[:MEMBER_OF]->(roster:Roster)-[:OWNED_BY]->(team:Team)
            WHERE roster.season >= $first AND roster.season <= $last
              AND player.first_name IS NOT NULL AND player.last_name IS NOT NULL
            RETURN player.api_player_id, roster.season, team.abbreviation, player.first_name, player.last_name
            """,
            {"first": first, "last": last},
        )
        roster = defaultdict(set)
        for player_id, season, team, first_name, last_name in rows:
            roster[(season, team, normalize_name(first_name), normalize_name(last_name))].add(player_id)
        return roster

    def save(self, records):
        for offset in range(0, len(records), 500):
            db.cypher_query(
                """
                UNWIND $records AS record
                MATCH (player:Player {api_player_id: record.player}), (game:Game {api_game_id: record.game})
                MATCH (team:Team {abbreviation: record.team})-[:PLAYED_IN]->(game)
                MERGE (player)-[appearance:PLAYED_IN]->(game)
                SET appearance.team_id = toString(team.api_team_id),
                    appearance.position = coalesce(appearance.position, record.position),
                    appearance.offensive_snaps = record.offensive,
                    appearance.defensive_snaps = record.defensive,
                    appearance.special_teams_snaps = record.special_teams
                """,
                {"records": records[offset:offset + 500]},
            )
