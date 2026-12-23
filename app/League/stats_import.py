from neomodel import db


STAT_FIELDS = (
    "passing_attempts", "passing_completions", "passing_yards", "passing_touchdowns",
    "interceptions_thrown", "sacks_taken", "rushing_attempts", "rushing_yards",
    "rushing_touchdowns", "targets", "receptions", "receiving_yards",
    "receiving_touchdowns", "fumbles", "fumbles_lost", "solo_tackles",
    "assisted_tackles", "sacks", "defensive_interceptions", "forced_fumbles",
    "fumble_recoveries", "defensive_touchdowns", "field_goals_attempted", "field_goals_made",
    "extra_points_attempted", "extra_points_made",
)

BOX_STATS = {
    "passingYards": "passing_yards", "passingTouchdowns": "passing_touchdowns",
    "rushingAttempts": "rushing_attempts", "rushingYards": "rushing_yards",
    "rushingTouchdowns": "rushing_touchdowns", "receivingTargets": "targets",
    "receptions": "receptions", "receivingYards": "receiving_yards",
    "receivingTouchdowns": "receiving_touchdowns", "fumbles": "fumbles",
    "fumblesLost": "fumbles_lost", "fumblesRecovered": "fumble_recoveries",
    "soloTackles": "solo_tackles", "sacks": "sacks", "forcedFumbles": "forced_fumbles",
    "defensiveTouchdowns": "defensive_touchdowns",
}

COMBINED_STATS = {
    "completions/passingAttempts": ("passing_completions", "passing_attempts"),
    "fieldGoalsMade/fieldGoalAttempts": ("field_goals_made", "field_goals_attempted"),
    "extraPointsMade/extraPointAttempts": ("extra_points_made", "extra_points_attempted"),
}


def number(value, convert=int):
    try:
        return convert(value)
    except (ValueError, TypeError):
        return None


def boxscore_stats(category, values):
    parsed = {}
    for key, value in values.items():
        if key in BOX_STATS:
            parsed[BOX_STATS[key]] = number(value, float if key == "sacks" else int)
        elif key in COMBINED_STATS:
            for field, part in zip(COMBINED_STATS[key], str(value).split("/")):
                parsed[field] = number(part)
        elif key == "interceptions":
            field = "interceptions_thrown" if category == "passing" else "defensive_interceptions"
            parsed[field] = number(value)
        elif key == "sacks-sackYardsLost":
            parsed["sacks_taken"] = number(str(value).split("-", 1)[0])
    total = number(values.get("totalTackles"))
    solo = parsed.get("solo_tackles")
    if total is not None and solo is not None and total >= solo:
        parsed["assisted_tackles"] = total - solo
    return {field: value for field, value in parsed.items() if value is not None}


def import_boxscore(espn_game_id, boxscore, resolve):
    records = {}
    for team_box in boxscore:
        abbreviation = (team_box.get("team") or {}).get("abbreviation")
        if not abbreviation:
            continue
        for group in team_box.get("statistics") or []:
            for entry in group.get("athletes") or []:
                athlete = entry.get("athlete") or {}
                if not athlete.get("id"):
                    continue
                player_id, team = resolve(athlete, abbreviation)
                if not player_id:
                    continue
                key = (player_id, team)
                record = records.setdefault(key, {
                    "player_id": player_id,
                    "team": team,
                    "jersey_number": number(athlete.get("jersey")),
                    "position": (athlete.get("position") or {}).get("abbreviation"),
                    "started": None,
                    "stats": {},
                })
                if isinstance(entry.get("starter"), bool):
                    record["started"] = entry["starter"]
                values = dict(zip(group["keys"], entry.get("stats") or []))
                record["stats"].update(boxscore_stats(group["name"], values))

    if not records:
        return set()
    rows, _ = db.cypher_query(
        """
        MATCH (g:Game {espn_game_id: $espn_game_id})
        UNWIND $records AS record
        MATCH (p:Player {api_player_id: record.player_id})
        MATCH (team:Team {abbreviation: record.team})-[:PLAYED_IN]->(g)
        MERGE (p)-[appearance:PLAYED_IN]->(g)
        SET appearance.team_id = toString(team.api_team_id),
            appearance.position = coalesce(record.position, p.position, appearance.position),
            appearance.jersey_number = coalesce(record.jersey_number, appearance.jersey_number),
            appearance.started = coalesce(record.started, appearance.started)
        MERGE (stats:PlayerGameStats {
            player_game_stats_id: p.api_player_id + ':' + toString(g.api_game_id) + ':' + toString(team.api_team_id)
        })
        SET stats += record.stats, stats.season = g.season, stats.week = g.week,
            stats.season_type = g.season_type, stats.updated_at = datetime()
        MERGE (p)-[:HAS_GAME_STATS]->(stats)
        MERGE (stats)-[:FOR_GAME]->(g)
        MERGE (stats)-[:FOR_TEAM]->(team)
        RETURN collect(DISTINCT p.api_player_id), g.season, g.season_type
        """,
        {"espn_game_id": espn_game_id, "records": list(records.values())},
    )
    for players, season, season_type in rows:
        if season is not None and season_type is not None:
            refresh_season_stats(players, season, season_type)
    return {player_id for players, _, _ in rows for player_id in players}


def refresh_season_stats(players, season, season_type):
    # Each expression only sums values supplied by the game feed.
    totals = ", ".join(
        f"{field}: CASE WHEN count(game_stats.{field}) > 0 THEN sum(game_stats.{field}) END"
        for field in STAT_FIELDS
    )
    db.cypher_query(
        f"""
        UNWIND $players AS player_id
        MATCH (p:Player {{api_player_id: player_id}})
        MATCH (season:Season {{year: $season}})
        MATCH (p)-[appearance:PLAYED_IN]->(g:Game {{season: $season, season_type: $type}})
        OPTIONAL MATCH (p)-[:HAS_GAME_STATS]->(game_stats:PlayerGameStats)-[:FOR_GAME]->(g)
        WITH DISTINCT p, season, game_stats, g, appearance.started AS started
        MERGE (summary:PlayerSeasonStats {{
            player_season_stats_id: p.api_player_id + ':' + toString(season.year) + ':' + $type
        }})
        WITH p, season, summary, count(DISTINCT g) AS played,
             count(started) AS known_starts, sum(CASE WHEN started THEN 1 ELSE 0 END) AS starts,
             collect(game_stats) AS source
        MERGE (p)-[:HAS_SEASON_STATS]->(summary)
        MERGE (summary)-[:FOR_SEASON]->(season)
        SET summary.season = season.year, summary.season_type = $type,
            summary.games_played = played,
            summary.games_started = CASE WHEN known_starts = played THEN starts END,
            summary.updated_at = datetime()
        WITH summary, CASE WHEN size(source) = 0 THEN [null] ELSE source END AS source
        UNWIND source AS game_stats
        WITH summary, {{{totals}}} AS season_totals
        SET summary += season_totals
        """,
        {"players": players, "season": season, "type": season_type},
    )


def refresh_season_participation(first, last):
    db.cypher_query(
        """
        MATCH (p:Player)-[appearance:PLAYED_IN]->(game:Game)-[:IN_SEASON]->(season:Season)
        WHERE season.year >= $first AND season.year <= $last AND game.season_type IS NOT NULL
        WITH p, season, game.season_type AS type, count(DISTINCT game) AS played,
             count(appearance.started) AS known_starts,
             sum(CASE WHEN appearance.started THEN 1 ELSE 0 END) AS starts
        MERGE (summary:PlayerSeasonStats {
            player_season_stats_id: p.api_player_id + ':' + toString(season.year) + ':' + type
        })
        SET summary.season = season.year, summary.season_type = type, summary.games_played = played,
            summary.games_started = CASE WHEN known_starts = played THEN starts END,
            summary.updated_at = datetime()
        MERGE (p)-[:HAS_SEASON_STATS]->(summary)
        MERGE (summary)-[:FOR_SEASON]->(season)
        """,
        {"first": first, "last": last},
    )
