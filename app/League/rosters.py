from neomodel import db

from .models import CachedAPIResponse


NFL_DIVISIONS = {
    ("AFC", "EAST"): "BUF MIA NE NYJ",
    ("AFC", "NORTH"): "BAL CIN CLE PIT",
    ("AFC", "SOUTH"): "HOU IND JAX TEN",
    ("AFC", "WEST"): "DEN KC LV LAC",
    ("NFC", "EAST"): "DAL NYG PHI WAS",
    ("NFC", "NORTH"): "CHI DET GB MIN",
    ("NFC", "SOUTH"): "ATL CAR NO TB",
    ("NFC", "WEST"): "ARI LA SF SEA",
}


def import_rosters(first, last):
    teams = [
        {"code": code, "conference": conference, "division": division}
        for (conference, division), codes in NFL_DIVISIONS.items()
        for code in codes.split()
    ]
    db.cypher_query(
        """
        UNWIND $teams AS club
        MATCH (team:Team {abbreviation: club.code})
        SET team.league = 'NFL', team.conference = club.conference, team.division = club.division
        """,
        {"teams": teams},
    )
    rows, _ = db.cypher_query(
        """
        MATCH (player:Player)-[membership:MEMBER_OF]->(team:Team)
        WHERE team.league = 'NFL'
        WITH player, team, membership, split(player.api_player_id, '_') AS key
        WHERE size(key) = 3 AND toInteger(key[1]) = team.api_team_id
        WITH player, team, membership, toInteger(key[2]) AS season
        WHERE season >= $first AND season <= $last
        MERGE (roster:Roster {roster_id: toString(team.api_team_id) + ':' + toString(season)})
        SET roster.season = season, roster.year = toString(date({year: season, month: 1, day: 1}))
        MERGE (roster)-[:OWNED_BY]->(team)
        MERGE (player)-[roster_membership:MEMBER_OF]->(roster)
        SET roster_membership.start_date = coalesce(membership.start_date, roster_membership.start_date),
            roster_membership.end_date = coalesce(membership.end_date, roster_membership.end_date)
        RETURN count(DISTINCT roster), count(DISTINCT roster_membership)
        """,
        {"first": first, "last": last},
    )
    numbers = {}
    snapshots = CachedAPIResponse.objects.filter(
        provider="v1.american-football.api-sports.io", endpoint="/players",
        params__season__in=[str(season) for season in range(first, last + 1)],
    ).values_list("params", "response")
    for parameters, payload in snapshots.iterator():
        team, season = parameters.get("team"), parameters["season"]
        if team is None:
            continue
        for player in payload.get("response", ()):
            jersey_number = str(player.get("number"))
            if player.get("id") is not None and jersey_number.isdecimal():
                numbers[f"{player['id']}_{team}_{season}"] = int(jersey_number)
    db.cypher_query(
        """
        UNWIND $numbers AS record
        MATCH (player:Player {api_player_id: record.id})
        SET player.player_number = record.number
        """,
        {"numbers": [{"id": player_id, "number": number} for player_id, number in numbers.items()]},
    )
    return rows[0]
