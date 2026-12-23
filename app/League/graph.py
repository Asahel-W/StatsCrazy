from .models import Game, Team, Player, Season
from .integration import TeamStats, GameStats
from neomodel import db
from .util import parse_name
from datetime import datetime, timedelta
from django.tasks import task, TaskResult
from .play_import import ESPN_TO_API_SPORTS_TEAM, import_game_plays
from .nflverse import import_play_details
from .player_tracking import check_player_updates
from .stats_import import refresh_season_participation

import uuid

SEASON_TYPE_BY_STAGE = {
    "preseason": "PRE",
    "regularseason": "REG",
    "postseason": "POST",
    "playoffs": "POST",
}

# API-Sports records the partial score but no cancellation status for this game.
# https://www.nfl.com/schedules/2022/by-team/buffalo-bills
API_SPORTS_CANCELED_GAME_IDS = {4209}


@task(priority=-1)
def add_passing_metrics(first_season: int, last_season: int):
    counts = import_play_details(first_season, last_season)
    refresh_season_participation(first_season, last_season)
    check_player_updates()
    return counts


@task()
def get_plays(gamedate: str, expected_game_ids: list[int] | None = None, enrich: bool = True):
    missing = set(expected_game_ids or ()) - API_SPORTS_CANCELED_GAME_IDS
    if expected_game_ids is not None and not missing:
        return
    match_errors = []
    unparsed = []
    for espn_game_id, game in GAME_STATS.get_all_plays(gamedate).items():
        if expected_game_ids is not None and (not game["plays"] or game.get("completed") is False):
            continue
        matched_game = Game.nodes.get_or_none(espn_game_id=espn_game_id)
        if matched_game is None:
            try:
                game_id = link_espn_game(espn_game_id, game, expected_game_ids)
            except ValueError as error:
                if expected_game_ids is None:
                    raise
                match_errors.append(str(error))
                continue
        else:
            game_id = matched_game.api_game_id
        if expected_game_ids is not None and game_id not in missing:
            continue
        if game.get("completed") is True:
            update_game_result(game_id, game["teams"], game["kickoff_date"])
        unparsed.extend(import_game_plays(espn_game_id, game, enrich=enrich))
        missing.discard(game_id)
    if missing:
        raise ValueError(f"ESPN {gamedate} is missing plays for API-Sports games {sorted(missing)}. {match_errors}")
    if unparsed:
        raise ValueError(f"AI enrichment failed for {len(unparsed)} plays on {gamedate}. Examples: {unparsed[:5]}")

def update_game_result(game_id, teams, kickoff):
    scores = [
        {
            "side": team["home_away"],
            "code": ESPN_TO_API_SPORTS_TEAM.get(team["abbreviation"], team["abbreviation"]),
            "score": int(team["score"]),
        }
        for team in teams
        if team.get("abbreviation") and str(team.get("score")).isdecimal()
    ]
    db.cypher_query(
        """
        MATCH (game:Game {api_game_id: $id})
        SET game.status = CASE WHEN game.status IS NULL OR game.status IN ['NS', 'Q1', 'Q2', 'Q3', 'Q4', 'HT', 'OT']
                               THEN 'FT' ELSE game.status END,
            game.espn_kickoff_date = $kickoff
        WITH game
        UNWIND $scores AS result
        MATCH (:Team {abbreviation: result.code})-[played:PLAYED_IN]->(game)
        SET played.score = result.score, played.side = result.side
        """,
        {"id": game_id, "scores": scores, "kickoff": datetime.fromisoformat(kickoff).timestamp()},
    )


def link_espn_game(espn_game_id, game, expected_game_ids=None):
    teams = {}
    for team in game["teams"]:
        if team["abbreviation"]:
            abbreviation = team["abbreviation"].strip().upper()
            teams[team["home_away"]] = ESPN_TO_API_SPORTS_TEAM.get(abbreviation, abbreviation)
    home_team, away_team = teams.get("home"), teams.get("away")
    if not home_team or not away_team or home_team == away_team:
        raise ValueError(f"ESPN game {espn_game_id} needs two distinct team abbreviations.")

    kickoff = datetime.fromisoformat(game["kickoff_date"])
    if kickoff.utcoffset() is None:
        raise ValueError(f"ESPN game {espn_game_id} has a kickoff time without a timezone.")

    rows, _ = db.cypher_query(
        """
        MATCH (home:Team)-[home_game:PLAYED_IN]->(game:Game)
              <-[away_game:PLAYED_IN]-(away:Team)
        WHERE toUpper(home.abbreviation) = $home_team
          AND toUpper(away.abbreviation) = $away_team
          AND ($neutral_site OR
               (coalesce(home_game.side, 'home') = 'home' AND coalesce(away_game.side, 'away') = 'away'))
          AND ($expected_game_ids IS NULL OR game.api_game_id IN $expected_game_ids)
          AND (game.kickoff_date = $kickoff_date OR
               ($expected_game_ids IS NOT NULL AND game.season = $season
                AND date(datetime({epochSeconds: toInteger(game.kickoff_date), timezone: 'America/New_York'})) =
                    date(datetime({epochSeconds: toInteger($kickoff_date), timezone: 'America/New_York'}))))
        WITH game ORDER BY abs(game.kickoff_date - $kickoff_date)
        WITH collect(DISTINCT game) AS matches
        WITH [candidate IN matches WHERE candidate.kickoff_date = $kickoff_date] AS exact, matches
        WITH CASE WHEN size(exact) > 0 THEN exact ELSE matches END AS candidates
        WHERE size(candidates) = 1
        UNWIND candidates AS game
        SET game.espn_game_id = coalesce(game.espn_game_id, $espn_game_id)
        RETURN game.espn_game_id, game.api_game_id
        """,
        {
            "espn_game_id": espn_game_id,
            "kickoff_date": kickoff.timestamp(),
            "home_team": home_team,
            "away_team": away_team,
            "expected_game_ids": expected_game_ids,
            "season": game.get("season"),
            "neutral_site": game.get("neutral_site", False),
        },
    )
    if not rows:
        raise ValueError(
            f"Expected one game for ESPN event {espn_game_id} "
            f"({away_team} at {home_team}, kickoff {kickoff.isoformat()})."
        )
    if rows[0][0] != espn_game_id:
        raise ValueError(
            f"The matching game for ESPN event {espn_game_id} is already linked to {rows[0][0]}."
        )
    return rows[0][1]


@task()
def get_game_week():
    year = 2022
    week_number = 45

    start_of_week = datetime.strptime(f"{year}-W{week_number}-4", "%Y-W%W-%w").date()
    week_dates = [(start_of_week + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]

    for date in week_dates:
        for entry in TEAM_STATS.get_game("1", date):
            import_game(entry)


def import_game(entry):
    game = entry["game"]
    teams = entry["teams"]
    venue = game["venue"] or {}
    week_label = str(game["week"]).strip().rsplit(" ", 1)[-1]
    stage = game["stage"].casefold().replace(" ", "").replace("-", "")
    season = int(entry["league"]["season"])
    arguments = {
        "season": season,
        "date": game["date"]["date"],
        "game_id": game["id"],
        "kickoff_date": float(game["date"]["timestamp"]),
        "location": venue.get("city"),
        "stadium": venue.get("name"),
        "week_number": int(week_label) if week_label.isdecimal() else None,
        "status": api_game_status(game),
        "season_type": SEASON_TYPE_BY_STAGE[stage],
        "home_team_id": teams["home"]["id"],
        "away_team_id": teams["away"]["id"],
        "home_score": (entry.get("scores") or {}).get("home", {}).get("total"),
        "away_score": (entry.get("scores") or {}).get("away", {}).get("total"),
    }
    rows, _ = db.cypher_query(
        """
        MATCH (home:Team {api_team_id: $home_team_id})
        MATCH (away:Team {api_team_id: $away_team_id})
        MERGE (s:Season {year: $season})
        ON CREATE SET s.season_id = randomUUID()
        MERGE (g:Game {api_game_id: $game_id})
        SET g.kickoff_date = $kickoff_date,
            g.season = $season,
            g.date = $date,
            g.location = $location,
            g.stadium = $stadium,
            g.week = $week_number,
            g.status = CASE WHEN $status IS NULL OR
                                ($status IN ['NS', 'Q1', 'Q2', 'Q3', 'Q4', 'HT', 'OT'] AND g.status IN ['FT', 'AOT'])
                            THEN coalesce(g.status, $status) ELSE $status END,
            g.season_type = $season_type
        MERGE (home)-[home_game:PLAYED_IN]->(g)
        SET home_game.side = CASE WHEN g.espn_kickoff_date IS NULL THEN 'home' ELSE coalesce(home_game.side, 'home') END,
            home_game.score = CASE WHEN g.espn_kickoff_date IS NULL THEN coalesce($home_score, home_game.score)
                                   ELSE coalesce(home_game.score, $home_score) END,
            home.league = 'NFL'
        MERGE (away)-[away_game:PLAYED_IN]->(g)
        SET away_game.side = CASE WHEN g.espn_kickoff_date IS NULL THEN 'away' ELSE coalesce(away_game.side, 'away') END,
            away_game.score = CASE WHEN g.espn_kickoff_date IS NULL THEN coalesce($away_score, away_game.score)
                                   ELSE coalesce(away_game.score, $away_score) END,
            away.league = 'NFL'
        MERGE (g)-[:IN_SEASON]->(s)
        MERGE (home)-[:PLAYED_IN]->(s)
        MERGE (away)-[:PLAYED_IN]->(s)
        RETURN g.api_game_id
        """,
        arguments,
    )
    if not rows:
        raise Team.DoesNotExist(
            f"Game {game['id']} requires teams {teams['home']['id']} and "
            f"{teams['away']['id']} in Neo4j."
        )


def api_game_status(game):
    return "CANC" if game["id"] in API_SPORTS_CANCELED_GAME_IDS else game["status"]["short"]


@task
def create_seasons():
    for season in TEAM_STATS.get_all_seasons():
        db.cypher_query(
            """
            MERGE (s:Season {year: $year})
            ON CREATE SET
                s.season_id = $season_id
            """,
            {
                "year": int(season),
                "season_id": uuid.uuid4().hex,
            }
        )

@task
def create_teams(season_number) -> list[str]:
    teams = []
    for team in TEAM_STATS.get_all_teams("1", str(season_number)): # league_id 1 is for NFL
        db.cypher_query(
            """
            MERGE (t:Team {api_team_id: $team_id, name: $team_name})
            ON CREATE SET
            t.name = $team_name,
            t.abbreviation = $team_abbreviation
            """,
            {
                "team_name": team["name"],
                "team_abbreviation": team["code"],
                "team_id": str(team["id"]) + season_number,
            }
        )
        teams.append(str(team["id"]) + season_number)
    return teams

def get_team_ids():
    all_teams = Team.nodes.all()
    return [str(team.api_team_id) for team in all_teams]

def get_season_ids():
    all_seasons = Season.nodes.all()
    return [str(season.year) for season in all_seasons]

def get_player_ids():
    all_players = Player.nodes.all()
    return [str(player.api_player_id) for player in all_players]

@task
def create_players(team_id, season_id) -> list[str]:
    player_ids = []
    for player in TEAM_STATS.get_all_players_in_team(team_id, season_id):
        first_name, last_name = parse_name(player["name"])

        db.cypher_query(
            """
            MERGE (p:Player {api_player_id: $player_id})
            ON CREATE SET
            p.first_name = $first_name,
            p.last_name = $last_name,
            p.position = $player_position
            """,
            {
                "first_name": first_name,
                "last_name": last_name,
                "player_id": str(player["id"]),
                "player_position": player["position"],
            }
        )
        player_ids.append(str(player["id"]))
    return player_ids

@task
def connect_teams_to_seasons(season_number: str, team_ids: list[str]):
    season = Season.nodes.get(year=season_number)
    for teams in team_ids:
        team = Team.nodes.get(api_team_id=teams)
        team.team_played_in.connect(season)

@task
def connect_player_to_team(team_id: str, player_id: list[str]):
    team = Team.nodes.get(api_team_id=team_id)
    [Player.nodes.get(api_player_id=player).member_of.connect(team) for player in player_id]

@task
def build_graph():
    create_seasons.call()

    for seasons in get_season_ids():
        team_ids = create_teams.call(seasons)
        connect_teams_to_seasons.call(seasons, team_ids)
        for teams in team_ids:
            players: TaskResult = create_players.call(teams, seasons)
            connect_player_to_team.call(teams, players)

TEAM_STATS = TeamStats()
GAME_STATS = GameStats()
