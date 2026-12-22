from django.core.cache import cache
from neomodel import db


CACHE_SECONDS = 240
POSTS_PER_PATTERN = 5

GAME_EVENTS = """
MATCH (:Season {year: $season})<-[:IN_SEASON]-(game:Game)-[:HAS_PLAY]->(play:Play)-[:HAS_EVENT]->(event:Event {sequence: 0})
WHERE game.status IN ['FT', 'AOT'] AND game.season_type IN ['REG', 'POST'] AND play.nullified = false
  AND coalesce(game.espn_kickoff_date, game.kickoff_date) IS NOT NULL
"""


def stat_seasons():
    def read_seasons():
        rows, _ = db.cypher_query("""
            MATCH (season:Season)
            WHERE EXISTS {
                MATCH (season)<-[:IN_SEASON]-(game:Game)-[:HAS_PLAY]->(:Play)-[:HAS_EVENT]->(:Event)-[:ACTOR]->(:Player)
                WHERE game.status IN ['FT', 'AOT'] AND game.season_type IN ['REG', 'POST']
            }
            RETURN season.year ORDER BY season.year DESC
        """)
        return tuple(year for (year,) in rows)

    return cache.get_or_set("stat-feed:seasons", read_seasons, CACHE_SECONDS)


def player_name(player):
    return " ".join(part for part in (player.get("first_name"), player.get("last_name")) if part) or "Unknown player"


def game_time(game):
    return game.get("espn_kickoff_date") or game["kickoff_date"]


def post(key, topic, label, headline, detail, players, games, season, *, season_total=False):
    last_game = max(games, key=game_time)
    player_refs = [
        {"kind": "PLAYER", "id": player["api_player_id"], "label": player_name(player)}
        for player in players
    ]
    game_refs = [
        {"kind": "GAME", "id": str(game["api_game_id"]), "label": "View game"}
        for game in sorted(games, key=game_time, reverse=True)
    ]
    identity = [str(season if season_total else last_game["api_game_id"]), *(p["id"] for p in player_refs)]
    return {
        "id": ":".join((key, *identity)),
        "topic": topic,
        "label": label,
        "headline": headline,
        "detail": detail,
        "occurredAt": game_time(last_game),
        "seasonTotal": season_total,
        "season": season,
        "references": [*game_refs, *player_refs],
    }


def single_game_rows(pattern):
    return GAME_EVENTS + pattern + """
    WITH game, first, second, count(DISTINCT play) AS plays
    WHERE plays >= $minimum
    RETURN game, first, second, plays
    ORDER BY plays DESC, coalesce(game.espn_kickoff_date, game.kickoff_date) DESC,
             game.api_game_id, first.api_player_id, second.api_player_id
    LIMIT $limit
    """


RECEIVER_TACKLES = single_game_rows("""
    WITH game, play, event WHERE play.complete_pass = true
    MATCH (event)-[:ACTOR {role: 'tackler'}]->(first:Player),
          (event)-[:ACTOR {role: 'receiver'}]->(second:Player)
    WHERE first <> second
""")

LATE_DOWN_PASSES = single_game_rows("""
    WITH game, play, event WHERE play.complete_pass = true AND play.down IN [3, 4]
      AND play.yards_to_go > 0 AND play.yards_gained >= play.yards_to_go
    MATCH (event)-[:ACTOR {role: 'passer'}]->(first:Player),
          (event)-[:ACTOR {role: 'receiver'}]->(second:Player)
    WHERE first <> second
""")

TACKLE_RANGE = GAME_EVENTS + """
    WITH game, play, event WHERE play.complete_pass OR play.rush_attempt
    MATCH (event)-[:ACTOR {role: 'tackler'}]->(defender:Player)
    MATCH (event)-[role:ACTOR]->(carrier:Player)
    WHERE defender <> carrier AND (
        (play.complete_pass AND role.role = 'receiver') OR (play.rush_attempt AND role.role = 'rusher')
    )
    WITH game, defender, count(DISTINCT carrier) AS carriers, count(DISTINCT play) AS plays
    WHERE carriers >= 4
    RETURN game, defender, carriers, plays
    ORDER BY carriers DESC, plays DESC, coalesce(game.espn_kickoff_date, game.kickoff_date) DESC,
             game.api_game_id, defender.api_player_id
    LIMIT $limit
"""

SHARED_TACKLES = GAME_EVENTS + """
    MATCH (event)-[:ACTOR {role: 'tackler'}]->(first:Player),
          (event)-[:ACTOR {role: 'tackler'}]->(second:Player)
    WHERE first.api_player_id < second.api_player_id
    WITH game, first, second, count(DISTINCT play) AS plays
    ORDER BY coalesce(game.espn_kickoff_date, game.kickoff_date) DESC, game.api_game_id
    WITH first, second, sum(plays) AS total, count(game) AS games_played, collect(game)[..3] AS recent_games
    WHERE games_played >= 3
    RETURN first, second, total, games_played, recent_games
    ORDER BY total DESC, games_played DESC, first.api_player_id, second.api_player_id
    LIMIT $limit
"""

REVERSE_PASSES = GAME_EVENTS + """
    WITH game, play, event WHERE play.complete_pass = true
    MATCH (event)-[:ACTOR {role: 'passer'}]->(passer:Player),
          (event)-[:ACTOR {role: 'receiver'}]->(receiver:Player)
    WHERE passer <> receiver
    WITH game, passer, receiver, count(DISTINCT play) AS passes
    ORDER BY coalesce(game.espn_kickoff_date, game.kickoff_date) DESC, game.api_game_id
    WITH CASE WHEN passer.api_player_id < receiver.api_player_id THEN passer ELSE receiver END AS first,
         CASE WHEN passer.api_player_id < receiver.api_player_id THEN receiver ELSE passer END AS second,
         passer, game, passes
    WITH first, second, sum(CASE WHEN passer = first THEN passes ELSE 0 END) AS forward,
         sum(CASE WHEN passer = second THEN passes ELSE 0 END) AS backward,
         collect(CASE WHEN passer = first THEN game END)[0] AS forward_game,
         collect(CASE WHEN passer = second THEN game END)[0] AS backward_game
    WHERE forward > 0 AND backward > 0
    RETURN first, second, forward, backward, forward_game, backward_game
    ORDER BY forward + backward DESC, first.api_player_id, second.api_player_id
    LIMIT $limit
"""

QUARTERBACK_PRESSURE = GAME_EVENTS + """
    WITH game, play, event WHERE play.sack OR play.rush_attempt
    CALL (play, event) {
        WITH play, event WHERE play.sack
        MATCH (event)-[:ACTOR {role: 'sacker'}]->(defender:Player), (event)-[:AGAINST]->(opponent:Player)
        RETURN defender, opponent, 'sack' AS action
        UNION
        WITH play, event WHERE play.rush_attempt
        MATCH (event)-[:ACTOR {role: 'tackler'}]->(defender:Player), (event)-[:ACTOR {role: 'rusher'}]->(opponent:Player)
        RETURN defender, opponent, 'rush' AS action
    }
    WITH game, play, defender, opponent, action WHERE defender <> opponent
    WITH game, defender, opponent, count(DISTINCT CASE WHEN action = 'sack' THEN play END) AS sacks,
         count(DISTINCT CASE WHEN action = 'rush' THEN play END) AS rushes
    WHERE sacks > 0 AND rushes > 0
    RETURN game, defender, opponent, sacks, rushes
    ORDER BY sacks + rushes DESC, coalesce(game.espn_kickoff_date, game.kickoff_date) DESC,
             game.api_game_id, defender.api_player_id, opponent.api_player_id
    LIMIT $limit
"""


def rows(query, season, *, limit, **extra):
    return db.cypher_query(query, {"season": season, "limit": limit, **extra})[0]


def plural(number, singular, multiple):
    return singular if number == 1 else multiple


def stat_posts(season, *, per_pattern=POSTS_PER_PATTERN):
    posts = []
    for game, defender, receiver, count in rows(RECEIVER_TACKLES, season, limit=per_pattern, minimum=3):
        posts.append(post(
            "receiver-tackles", "DEFENSE", "After the catch",
            f"{player_name(defender)} tackled {player_name(receiver)} after {count} catches",
            "",
            [defender, receiver], [game], season,
        ))
    for game, passer, receiver, count in rows(LATE_DOWN_PASSES, season, limit=per_pattern, minimum=3):
        posts.append(post(
            "late-down-passes", "OFFENSE", "Late-down connections",
            f"{player_name(passer)} found {player_name(receiver)} for {count} late-down completions that reached the line to gain",
            "Each pass was completed on third or fourth down and gained at least the listed yards to go.",
            [passer, receiver], [game], season,
        ))
    for game, defender, carriers, plays in rows(TACKLE_RANGE, season, limit=per_pattern):
        posts.append(post(
            "tackle-range", "DEFENSE", "Tackle range",
            f"{player_name(defender)} tackled {carriers} different ball carriers in one game",
            f"Those tackle links came on {plays} distinct rushing plays or completed passes.",
            [defender], [game], season,
        ))
    for first, second, total, games_played, games in rows(SHARED_TACKLES, season, limit=per_pattern):
        posts.append(post(
            "shared-tackles", "DEFENSE", "Tackle pairs",
            f"{player_name(first)} and {player_name(second)} were both listed as tacklers on {total} plays",
            f"Those plays came across {games_played} games. The links show the most recent examples.",
            [first, second], games, season, season_total=True,
        ))
    for first, second, forward, backward, forward_game, backward_game in rows(REVERSE_PASSES, season, limit=per_pattern):
        games = [forward_game]
        if forward_game["api_game_id"] != backward_game["api_game_id"]:
            games.append(backward_game)
        posts.append(post(
            "reverse-passes", "OFFENSE", "Passing role reversal",
            f"{player_name(first)} and {player_name(second)} completed passes to each other",
            f"{player_name(first)} completed {forward} {plural(forward, 'pass', 'passes')} to {player_name(second)}, "
            f"who completed {backward} back to {player_name(first)} that season.",
            [first, second], games, season, season_total=True,
        ))
    for game, defender, opponent, sacks, rushes in rows(QUARTERBACK_PRESSURE, season, limit=per_pattern):
        posts.append(post(
            "quarterback-pressure", "DEFENSE", "Sacks and run tackles",
            f"{player_name(defender)} brought down {player_name(opponent)} as a passer and a runner",
            f"{sacks} sack {plural(sacks, 'play', 'plays')} and {rushes} rushing "
            f"{plural(rushes, 'tackle', 'tackles')} against the same player in one game.",
            [defender, opponent], [game], season,
        ))
    add_game_labels(posts)
    return sorted(posts, key=lambda item: (-item["occurredAt"], item["id"]))


def add_game_labels(posts):
    game_ids = {int(ref["id"]) for item in posts for ref in item["references"] if ref["kind"] == "GAME"}
    if not game_ids:
        return
    rows, _ = db.cypher_query("""
        UNWIND $ids AS id
        MATCH (g:Game {api_game_id: id})<-[side:PLAYED_IN]-(team:Team)
        WHERE side.side IN ['away', 'home']
        RETURN id, side.side, team.abbreviation
    """, {"ids": sorted(game_ids)})
    teams = {}
    for game_id, side, code in rows:
        teams.setdefault(str(game_id), {})[side] = code
    for item in posts:
        for ref in item["references"]:
            if ref["kind"] == "GAME":
                matchup = teams.get(ref["id"], {})
                if matchup.get("away") and matchup.get("home"):
                    ref["label"] = f"{matchup['away']} at {matchup['home']}"
