import json
import logging
import re
import unicodedata
from collections import defaultdict

from neomodel import db

from .ai import DESCRIPTION_SCHEMA, parse_description
from .player_tracking import check_player_updates
from .stats_import import import_boxscore


logger = logging.getLogger(__name__)
ESPN_TO_API_SPORTS_TEAM = {"ARZ": "ARI", "LAR": "LA", "WSH": "WAS"}
ACTOR_FIELDS = DESCRIPTION_SCHEMA["properties"]["actors"]["properties"]
NAME_SUFFIX = re.compile(r"\s+(?:jr\.?|sr\.?|ii|iii|iv|v)$", re.IGNORECASE)


PLAY_FIELDS = (
    "quarter", "clock_seconds_remaining", "down", "yards_to_go", "yardline_100",
    "score_differential", "pass_attempt", "complete_pass", "rush_attempt", "sack",
    "interception", "fumble", "touchdown", "yards_gained", "passing_yards", "rushing_yards",
    "air_yards", "yards_after_catch",
)

EVENT_ACTOR_WRITES = """
    UNWIND record.actors AS actor
    MATCH (player:Player {api_player_id: actor.player_id})
    MERGE (player)-[:PLAYED_IN]->(game)
    FOREACH (_ IN CASE WHEN actor.role = 'target' THEN [1] ELSE [] END |
        MERGE (event)-[:TARGETED]->(player)
    )
    FOREACH (_ IN CASE WHEN actor.role = 'sacked_player' THEN [1] ELSE [] END |
        MERGE (event)-[:AGAINST]->(player)
    )
    FOREACH (_ IN CASE WHEN actor.role = 'fumble_forcer' THEN [1] ELSE [] END |
        MERGE (event)-[:FORCED_BY]->(player)
    )
    FOREACH (_ IN CASE WHEN actor.role IN ['target', 'sacked_player', 'fumble_forcer'] THEN [] ELSE [1] END |
        MERGE (event)-[:ACTOR {role: actor.role}]->(player)
    )
"""


def import_game_plays(espn_game_id, game, *, enrich=True):
    records = []
    for play in game["plays"]:
        source_id = play["play_id"]
        if not source_id:
            logger.warning("Skipping play without an ESPN ID in game %s", espn_game_id)
            continue
        description = play["description"]
        records.append({
            "play_id": f"espn:{espn_game_id}:{source_id}",
            "source_play_id": str(source_id),
            "play_order": int(play["sequence"]) if play.get("sequence") is not None else None,
            "play_type": play["type"],
            "description": description,
            "properties": {
                field: play[field] for field in PLAY_FIELDS
                if field in play and (play[field] is not None or field not in {"air_yards", "yards_after_catch"})
            },
            "offense": play.get("offense"),
            "defense": play.get("defense"),
            "nullified": play.get("nullified", bool(re.search(r"\bno play\b", description, re.IGNORECASE))),
        })

    rows, _ = db.cypher_query(
        """
        MATCH (game:Game {espn_game_id: $espn_game_id})
        UNWIND $plays AS record
        MERGE (play:Play {play_id: record.play_id})
        WITH game, play, record
        OPTIONAL MATCH (play)-[:HAS_EVENT]->(old:Event)
        WHERE play.description <> record.description AND old.event_id STARTS WITH play.play_id + ':'
        WITH game, play, record, collect(old) AS stale_events
        FOREACH (old IN stale_events | DETACH DELETE old)
        SET play.parsed_description = CASE WHEN play.description = record.description
                                          THEN play.parsed_description END,
            play.source = 'ESPN',
            play.source_play_id = record.source_play_id,
            play.play_order = record.play_order,
            play.play_type = record.play_type,
            play.description = record.description,
            play.season = coalesce(game.season, $season),
            play.season_type = game.season_type,
            play.nullified = record.nullified
        SET play += record.properties
        MERGE (game)-[:HAS_PLAY]->(play)
        WITH game, play, record
        OPTIONAL MATCH (offense:Team)-[:PLAYED_IN {side: record.offense}]->(game)
        OPTIONAL MATCH (defense:Team)-[:PLAYED_IN {side: record.defense}]->(game)
        FOREACH (_ IN CASE WHEN offense IS NOT NULL THEN [1] ELSE [] END | MERGE (play)-[:OFFENSE]->(offense))
        FOREACH (_ IN CASE WHEN defense IS NOT NULL THEN [1] ELSE [] END | MERGE (play)-[:DEFENSE]->(defense))
        WITH play
        MERGE (event:Event {event_id: play.play_id + ':0'})
        ON CREATE SET event.event_type = play.play_type, event.sequence = 0,
                      event.description = play.description, event.yards = play.yards_gained
        SET event.touchdown = play.touchdown
        MERGE (play)-[:HAS_EVENT]->(event)
        RETURN DISTINCT play.play_id, play.description, play.parsed_description, play.play_order
        ORDER BY play.play_order
        """,
        {"espn_game_id": espn_game_id, "plays": records, "season": game["season"]},
    )
    if not rows:
        return []

    roster = game_roster(espn_game_id, game["season"])

    def resolve_athlete(athlete, abbreviation):
        team = ESPN_TO_API_SPORTS_TEAM.get(abbreviation, abbreviation)
        name = athlete.get("displayName") or f"{athlete.get('firstName', '')} {athlete.get('lastName', '')}"
        return resolve_player(name, name, roster, team), team

    updated_players = import_boxscore(espn_game_id, game.get("boxscore", []), resolve_athlete)
    if updated_players:
        check_player_updates(updated_players)
    if not enrich:
        return []

    unparsed = []
    for play_id, description, saved_parse, _ in rows:
        try:
            parsed = json.loads(saved_parse if saved_parse is not None else parse_description(description))
            events = build_events(parsed, description, roster)
        except ValueError as error:
            logger.warning("Could not parse ESPN play %s: %s", play_id, error)
            unparsed.append(play_id)
            continue
        save_events(play_id, description, saved_parse or json.dumps(parsed), events)
    return unparsed


def game_roster(espn_game_id, season):
    rows, _ = db.cypher_query(
        """
        MATCH (player:Player)-[:MEMBER_OF]->(team:Team)-[:PLAYED_IN]->(:Game {espn_game_id: $espn_game_id})
        RETURN DISTINCT player.api_player_id, player.first_name, player.last_name,
                        team.api_team_id, team.abbreviation
        """,
        {"espn_game_id": espn_game_id},
    )
    roster = defaultdict(list)
    for player_id, first, last, team_id, team in rows:
        if not player_id or not first or not last:
            continue
        id_parts = player_id.rsplit("_", 2)
        if len(id_parts) == 3 and id_parts[1].isdecimal() and id_parts[2].isdecimal():
            if (id_parts[1], id_parts[2]) != (str(team_id), str(season)):
                continue
        roster[normalize_name(last)].append((normalize_name(first), player_id, team))
    return roster


def normalize_name(name):
    name = NAME_SUFFIX.sub("", name.strip()).casefold()
    return "".join(character for character in unicodedata.normalize("NFKD", name) if character.isalnum())


def resolve_player(name, description, roster, team=None):
    if not isinstance(name, str) or not name.strip():
        return None
    name = name.strip()
    if not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", description, re.IGNORECASE):
        return None
    name_parts = [
        (normalize_name(name[:index]), normalize_name(name[index + 1:]))
        for index, character in enumerate(name)
        if character in ". "
    ]
    matches = {
        player_id
        for first, last in name_parts
        for given, player_id, abbreviation in roster.get(last, ())
        if first and given.startswith(first) and (team is None or abbreviation == team)
    }
    return next(iter(matches)) if len(matches) == 1 else None


def build_events(parsed, description, roster):
    if not (
        isinstance(parsed, dict)
        and isinstance(parsed.get("event_type"), str)
        and parsed["event_type"].strip()
        and isinstance(parsed.get("actors"), dict)
        and isinstance(parsed.get("details"), dict)
        and isinstance(parsed.get("penalties"), list)
        and all(isinstance(penalty, dict) and penalty.get("type") for penalty in parsed["penalties"])
    ):
        raise ValueError("Expected event_type, actors, details, and penalties from the play parser.")

    actors = []
    for field, names in parsed["actors"].items():
        if field not in ACTOR_FIELDS:
            continue
        role = field.removesuffix("s")
        for name in names if isinstance(names, list) else [names]:
            player_id = resolve_player(name, description, roster)
            if player_id:
                actors.append({"player_id": player_id, "role": role})

    details = parsed["details"]
    event_type = parsed["event_type"]
    yard_fields = ("return_yards",) if event_type.endswith("_return") else (
        "yards_gained", "kick_yards", "punt_yards",
    )
    yards = next((details[key] for key in yard_fields if type(details.get(key)) is int), None)
    events = [{
        "type": event_type,
        "description": description,
        "yards": yards,
        "points": details.get("points") if type(details.get("points")) is int else None,
        "actors": actors,
    }]
    for penalty in parsed["penalties"]:
        team = penalty.get("team")
        team = team.strip().upper() if isinstance(team, str) else None
        player_id = resolve_player(
            penalty.get("player"), description, roster, ESPN_TO_API_SPORTS_TEAM.get(team, team)
        )
        events.append({
            "type": "penalty",
            "description": penalty["type"],
            "yards": penalty.get("yards") if type(penalty.get("yards")) is int else None,
            "points": None,
            "actors": [{"player_id": player_id, "role": "penalized_player"}] if player_id else [],
        })
    return events


def save_events(play_id, description, parsed_description, events):
    db.cypher_query(
        """
        MATCH (game:Game)-[:HAS_PLAY]->(play:Play {play_id: $play_id})
        SET play.parsed_description = CASE WHEN play.description = $description
                                          THEN coalesce(play.parsed_description, $parsed_description)
                                          ELSE play.parsed_description END
        WITH game, play
        WHERE play.description = $description AND play.parsed_description = $parsed_description
        UNWIND range(0, size($events) - 1) AS sequence
        WITH game, play, sequence, $events[sequence] AS record
        MERGE (event:Event {event_id: play.play_id + ':' + toString(sequence)})
        SET event.event_type = record.type,
            event.sequence = sequence,
            event.description = record.description,
            event.yards = record.yards,
            event.points = record.points,
            event.touchdown = CASE WHEN sequence = 0 THEN play.touchdown END
        MERGE (play)-[:HAS_EVENT]->(event)
        WITH game, event, record
        """ + EVENT_ACTOR_WRITES,
        {
            "play_id": play_id,
            "description": description,
            "parsed_description": parsed_description,
            "events": events,
        },
    )
