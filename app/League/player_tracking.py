import hashlib
import json
import logging
import re
from collections import defaultdict

from django.db import DatabaseError, transaction
from neo4j.exceptions import DriverError, Neo4jError
from neomodel import db

from .models import PlayerStatUpdate, TrackedPlayer
from .stats_import import STAT_FIELDS


logger = logging.getLogger(__name__)
ROSTER_ID = re.compile(r"([0-9]+)_[0-9]+_([0-9]{4})")
SNAPSHOT_FIELDS = (*STAT_FIELDS, "season", "week", "season_type", "games_played", "games_started")
GRAPH_ERRORS = (DriverError, Neo4jError)


def tracking_key(player_id):
    match = ROSTER_ID.fullmatch(player_id)
    return f"source:{match[1]}" if match else f"node:{player_id}"


def read_player_snapshots(keys, *, required_player_id=None):
    rows, _ = db.cypher_query(
        """
        CALL {
            UNWIND $sources AS source
            MATCH (p:Player) WHERE p.api_player_id STARTS WITH source + '_'
            RETURN 'source:' + source AS key, p
            UNION ALL
            UNWIND $nodes AS node
            MATCH (p:Player {api_player_id: node})
            RETURN 'node:' + node AS key, p
        }
        OPTIONAL MATCH (p)-[:HAS_GAME_STATS|HAS_SEASON_STATS]->(s)
        RETURN key, p.api_player_id, p.first_name, p.last_name, properties(s)
        """,
        {
            "sources": [key[7:] for key in keys if key.startswith("source:")],
            "nodes": [key[5:] for key in keys if key.startswith("node:")],
        },
    )
    players = defaultdict(dict)
    records = defaultdict(dict)
    for key, player_id, first, last, stats in rows:
        if tracking_key(player_id) != key:
            continue
        match = ROSTER_ID.fullmatch(player_id)
        season = int(match[2]) if match else 0
        has_stats = bool(stats) or players[key].get(player_id, (0, False))[1]
        name = " ".join(part for part in (first, last) if part) or player_id
        players[key][player_id] = (season, has_stats, name)
        if stats:
            stat_id = stats.get("player_game_stats_id") or stats.get("player_season_stats_id")
            if stat_id:
                records[key][stat_id] = [stats.get(field) for field in SNAPSHOT_FIELDS]

    snapshots = {}
    for key, player_nodes in players.items():
        if required_player_id is not None and required_player_id not in player_nodes:
            continue
        # Link to the latest season with stats, or the latest roster when none exist yet.
        player_id = max(player_nodes, key=lambda node: (player_nodes[node][1], player_nodes[node][0], node))
        content = json.dumps(records[key], sort_keys=True, separators=(",", ":"))
        snapshots[key] = {
            "player_id": player_id,
            "name": player_nodes[player_id][2],
            "fingerprint": hashlib.sha256(content.encode()).hexdigest(),
        }
    return snapshots


def refresh_tracked_players(player_ids=None):
    tracked = TrackedPlayer.objects.all()
    if player_ids is not None:
        tracked = tracked.filter(player_key__in={tracking_key(player_id) for player_id in player_ids})

    last_id = 0
    while True:
        with transaction.atomic():
            batch = list(tracked.select_for_update().filter(id__gt=last_id).order_by("id")[:100])
            if not batch:
                return
            last_id = batch[-1].id
            snapshots = read_player_snapshots({watch.player_key for watch in batch})
            updates = []
            changed = []
            for watch in batch:
                snapshot = snapshots.get(watch.player_key)
                if snapshot is None:
                    continue
                if watch.fingerprint != snapshot["fingerprint"]:
                    updates.append(PlayerStatUpdate(
                        user_id=watch.user_id, player_id=snapshot["player_id"], name=snapshot["name"],
                    ))
                if any(getattr(watch, field) != value for field, value in snapshot.items()):
                    for field, value in snapshot.items():
                        setattr(watch, field, value)
                    changed.append(watch)
            TrackedPlayer.objects.bulk_update(changed, ["player_id", "name", "fingerprint"])
            PlayerStatUpdate.objects.bulk_create(updates)


def check_player_updates(player_ids=None):
    try:
        refresh_tracked_players(player_ids)
    except (DatabaseError, *GRAPH_ERRORS):
        logger.exception("Could not check tracked player stats. The next scheduled check will retry.")
