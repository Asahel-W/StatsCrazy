import csv
import gzip
from collections import defaultdict
from datetime import datetime
from io import TextIOWrapper
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from neomodel import db

from .play_import import ESPN_TO_API_SPORTS_TEAM, EVENT_ACTOR_WRITES, game_roster, resolve_player
from .stats_import import number


SCHEDULE = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
PLAY_BY_PLAY = "https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_{season}.csv.gz"


def team_code(source):
    return ESPN_TO_API_SPORTS_TEAM.get(source, source)


def nflverse_game_ids(first, last):
    rows, _ = db.cypher_query(
        """
        MATCH (home:Team)-[:PLAYED_IN {side:'home'}]->(g:Game)<-[:PLAYED_IN {side:'away'}]-(away:Team)
        WHERE g.season >= $first AND g.season <= $last AND g.kickoff_date IS NOT NULL
        RETURN g.api_game_id, g.espn_game_id, g.season, g.kickoff_date, away.abbreviation, home.abbreviation
        """,
        {"first": first, "last": last},
    )
    by_date = defaultdict(set)
    by_espn = {}
    eastern = ZoneInfo("America/New_York")
    for api_id, espn_id, season, kickoff, away, home in rows:
        day = datetime.fromtimestamp(kickoff, eastern).date().isoformat()
        by_date[(season, day, away, home)].add(api_id)
        if espn_id:
            by_espn[espn_id] = api_id

    ids = {}
    with urlopen(SCHEDULE, timeout=60) as response:
        for row in csv.DictReader(TextIOWrapper(response, encoding="utf-8-sig")):
            season = int(row["season"])
            if not first <= season <= last:
                continue
            if row["espn"] in by_espn:
                ids[row["game_id"]] = by_espn[row["espn"]]
                continue
            key = (season, row["gameday"], team_code(row["away_team"]), team_code(row["home_team"]))
            matches = by_date.get(key, ())
            if len(matches) == 1:
                ids[row["game_id"]] = next(iter(matches))
    return ids


def source_actors(row, kind):
    offense = team_code(row["posteam"])
    defense = team_code(row["defteam"])
    roles = {
        "passer_player_name": ("sacked_player" if kind == "sack" else "passer", offense),
        "receiver_player_name": ("receiver" if kind == "pass_complete" else "target", offense),
        "rusher_player_name": ("rusher", offense),
        "interception_player_name": ("interceptor", defense),
        "sack_player_name": ("sacker", defense),
        "half_sack_1_player_name": ("sacker", defense),
        "half_sack_2_player_name": ("sacker", defense),
        "pass_defense_1_player_name": ("defender", defense),
        "pass_defense_2_player_name": ("defender", defense),
        "forced_fumble_player_1_player_name": ("fumble_forcer", None),
        "forced_fumble_player_2_player_name": ("fumble_forcer", None),
    }
    if kind != "sack":
        for prefix, count in (("solo_tackle", 2), ("assist_tackle", 4), ("tackle_with_assist", 2)):
            for index in range(1, count + 1):
                roles[f"{prefix}_{index}_player_name"] = ("tackler", None)
    return {(row[field], role, team) for field, (role, team) in roles.items() if row.get(field)}


def source_play_kind(row):
    if row["sack"] == "1":
        return "sack"
    if row["interception"] == "1":
        return "interception"
    if row["complete_pass"] == "1":
        return "pass_complete"
    if row["incomplete_pass"] == "1":
        return "pass_incomplete"
    if row["rush_attempt"] == "1":
        return "rush"
    return None


def import_play_details(first, last):
    game_ids = nflverse_game_ids(first, last)
    counts = {}
    for season in range(first, last + 1):
        rows, _ = db.cypher_query(
            """
            MATCH (game:Game {season: $season})-[:HAS_PLAY]->(play:Play)-[:OFFENSE]->(team:Team)
            WHERE NOT play.nullified AND (play.pass_attempt OR play.sack OR play.rush_attempt)
            WITH game, play, team, CASE
                WHEN play.sack THEN 'sack'
                WHEN play.interception THEN 'interception'
                WHEN play.complete_pass THEN 'pass_complete'
                WHEN play.pass_attempt THEN 'pass_incomplete'
                ELSE 'rush'
            END AS kind
            RETURN game.api_game_id, play.quarter, play.clock_seconds_remaining, play.down,
                   team.abbreviation, play.yards_gained, kind, play.play_id,
                   play.description, game.espn_game_id
            """,
            {"season": season},
        )
        local = defaultdict(set)
        for *fingerprint, play_id, description, espn_id in rows:
            local[tuple(fingerprint)].add((play_id, description, espn_id))

        source = defaultdict(list)
        with urlopen(PLAY_BY_PLAY.format(season=season), timeout=60) as response:
            with gzip.GzipFile(fileobj=response) as data:
                for row in csv.DictReader(TextIOWrapper(data, encoding="utf-8-sig")):
                    kind = source_play_kind(row)
                    if kind is None:
                        continue
                    key = (
                        game_ids.get(row["game_id"]), number(row["qtr"]),
                        number(row["quarter_seconds_remaining"]), number(row["down"]),
                        team_code(row["posteam"]), number(row["yards_gained"]), kind,
                    )
                    if None not in key and key in local:
                        source[key].append((
                            number(row["air_yards"]), number(row["yards_after_catch"]), source_actors(row, kind),
                        ))

        rosters = {}
        matched = []
        for key, candidates in source.items():
            if len(candidates) != 1 or len(local[key]) != 1:
                continue
            play_id, description, espn_id = next(iter(local[key]))
            if espn_id not in rosters:
                rosters[espn_id] = game_roster(espn_id, season)
            air_yards, yards_after_catch, actors = candidates[0]
            links = []
            for name, role, team in sorted(actors, key=lambda actor: (actor[0], actor[1], actor[2] or "")):
                player_id = resolve_player(name, description, rosters[espn_id], team)
                if player_id:
                    links.append({"player_id": player_id, "role": role})
            matched.append({
                "id": play_id, "air_yards": air_yards, "yards_after_catch": yards_after_catch, "actors": links,
            })
        for offset in range(0, len(matched), 500):
            db.cypher_query(
                """
                UNWIND $plays AS record
                MATCH (game:Game)-[:HAS_PLAY]->(play:Play {play_id: record.id})
                SET play.air_yards = coalesce(play.air_yards, record.air_yards),
                    play.yards_after_catch = coalesce(play.yards_after_catch, record.yards_after_catch)
                WITH game, play, record
                MATCH (play)-[:HAS_EVENT]->(event:Event {sequence: 0})
                """ + EVENT_ACTOR_WRITES,
                {"plays": matched[offset:offset + 500]},
            )
        counts[str(season)] = len(matched)
    return counts

