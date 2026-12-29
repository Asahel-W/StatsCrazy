from neomodel import StructuredNode, StringProperty, IntegerProperty, RelationshipTo, BooleanProperty, UniqueIdProperty, \
    StructuredRel, DateTimeProperty, DateProperty, FloatProperty, DateTimeNeo4jFormatProperty

from django.conf import settings
from django.db import models


class CachedAPIResponse(models.Model):
    cache_key = models.CharField(max_length=64, unique=True)
    provider = models.CharField(max_length=100)
    endpoint = models.CharField(max_length=500)
    params = models.JSONField(default=dict)
    response = models.JSONField()
    fetched_at = models.DateTimeField(auto_now=True)
    expires_at = models.DateTimeField(db_index=True)

class PublishedStat(models.Model):
    stat_id = models.CharField(max_length=255, unique=True)
    publication_date = models.DateField(unique=True)
    published_at = models.DateTimeField(auto_now_add=True)
    season = models.PositiveSmallIntegerField()
    topic = models.CharField(max_length=12)
    snapshot = models.JSONField()

    class Meta:
        ordering = ("-publication_date",)


class StatCandidate(models.Model):
    stat_id = models.CharField(max_length=255, unique=True)
    season = models.PositiveSmallIntegerField()
    occurred_at = models.FloatField()
    snapshot = models.JSONField()

    class Meta:
        ordering = ("-season", "-occurred_at", "stat_id")


class StatComment(models.Model):
    stat = models.ForeignKey(PublishedStat, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    body = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["stat", "-id"])]


class TrackedPlayer(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    player_key = models.CharField(max_length=166, db_index=True)
    player_id = models.CharField(max_length=160)
    name = models.CharField(max_length=255)
    fingerprint = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "player_key"], name="unique_tracked_player"),
        ]


class PlayerStatUpdate(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    player_id = models.CharField(max_length=160)
    name = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    read = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["user", "-id"])]


class Season(StructuredNode):
    season_id = UniqueIdProperty()
    year = IntegerProperty(unique_index=True, required=True)

class EventActor(StructuredRel):
    role = StringProperty()
    credit = FloatProperty()
    solo = BooleanProperty()
    assist = BooleanProperty()

class Event(StructuredNode):
    event_id = UniqueIdProperty()
    event_type = StringProperty()
    sequence = IntegerProperty()
    yards = IntegerProperty()
    description = StringProperty()
    points = IntegerProperty()
    touchdown = BooleanProperty()

    event_actor_player = RelationshipTo('Player', 'ACTOR', model=EventActor)
    event_against_player = RelationshipTo('Player', 'AGAINST')
    event_targeted_player = RelationshipTo('Player', 'TARGETED')
    event_forced_by_player = RelationshipTo('Player', 'FORCED_BY')

class Play(StructuredNode):
    play_id = UniqueIdProperty()
    source_play_id = StringProperty()
    source = StringProperty()
    play_order = IntegerProperty()
    play_type = StringProperty()
    description = StringProperty()
    parsed_description = StringProperty()
    quarter = IntegerProperty()
    season = IntegerProperty()
    season_type = StringProperty()
    clock_seconds_remaining = IntegerProperty()
    yardline_100 = IntegerProperty()
    score_differential = IntegerProperty()
    pass_attempt = BooleanProperty()
    complete_pass = BooleanProperty()
    rush_attempt = BooleanProperty()
    sack = BooleanProperty()
    interception = BooleanProperty()
    fumble = BooleanProperty()
    touchdown = BooleanProperty()
    yards_gained = IntegerProperty()
    passing_yards = IntegerProperty()
    rushing_yards = IntegerProperty()
    air_yards = IntegerProperty()
    yards_after_catch = IntegerProperty()
    play_clock = DateTimeProperty()
    down = IntegerProperty()
    yards_to_go = IntegerProperty()
    yard_line = IntegerProperty()
    nullified = BooleanProperty(required=True)

    play_offense_team = RelationshipTo('Team', 'OFFENSE')
    play_defense_team = RelationshipTo('Team', 'DEFENSE')

    play_has_event_event = RelationshipTo('Event', 'HAS_EVENT')

class Game(StructuredNode):
    api_game_id = IntegerProperty(unique_index=True)
    espn_game_id = StringProperty(unique_index=True)
    season = IntegerProperty()
    week = IntegerProperty()
    date = DateProperty()
    kickoff_date = DateTimeProperty()
    espn_kickoff_date = DateTimeProperty()
    location = StringProperty()
    stadium = StringProperty()
    status = StringProperty(choices={
        "NS": "Not Started",
        "Q1": "First Quarter",
        "Q2": "Second Quarter",
        "Q3": "Third Quarter",
        "Q4": "Fourth Quarter",
        "OT": "Overtime",
        "HT": "Halftime",
        "FT": "Finished",
        "AOT": "After Overtime",
        "CANC": "Cancelled",
        "PST": "Postponed"
    })
    season_type = StringProperty(
        required=True,
        choices={
            "PRE": "Preseason",
            "REG": "Regular season",
            "POST": "Postseason",
        }
    )

    game_has_play_play = RelationshipTo('Play', 'HAS_PLAY')
    game_in_season_season = RelationshipTo('Season', 'IN_SEASON')

class PlayedInGame(StructuredRel):
    side = StringProperty()
    score = IntegerProperty()
    team_id = StringProperty()
    position = StringProperty()
    jersey_number = IntegerProperty()
    started = BooleanProperty()
    offensive_snaps = IntegerProperty()
    defensive_snaps = IntegerProperty()
    special_teams_snaps = IntegerProperty()


class Team(StructuredNode):
    api_team_id = IntegerProperty(required=True, unique_index=True)
    name = StringProperty(unique_index=True, required=True)
    abbreviation = StringProperty()
    league = StringProperty()
    conference = StringProperty(
        choices={"AFC": "AFC", "NFC": "NFC"}
    )
    division = StringProperty(
        choices={
            "EAST": "East",
            "WEST": "West",
            "NORTH": "North",
            "SOUTH": "South",
        }
    )
    load_date = DateTimeNeo4jFormatProperty(default_now=True)
    team_played_in = RelationshipTo('Season', 'PLAYED_IN')
    team_game_played_in = RelationshipTo('Game', 'PLAYED_IN', model=PlayedInGame)

class PlayerMemberOfTeam(StructuredRel):
    start_date = DateTimeProperty()
    end_date = DateTimeProperty()


class Roster(StructuredNode):
    roster_id = StringProperty(unique_index=True, required=True)
    season = IntegerProperty(required=True)
    year = DateProperty()
    owned_by = RelationshipTo('Team', 'OWNED_BY')


class PlayerStats(StructuredNode):
    __abstract_node__ = True

    season = IntegerProperty()
    season_type = StringProperty()
    passing_attempts = IntegerProperty()
    passing_completions = IntegerProperty()
    passing_yards = IntegerProperty()
    passing_touchdowns = IntegerProperty()
    interceptions_thrown = IntegerProperty()
    sacks_taken = IntegerProperty()
    rushing_attempts = IntegerProperty()
    rushing_yards = IntegerProperty()
    rushing_touchdowns = IntegerProperty()
    targets = IntegerProperty()
    receptions = IntegerProperty()
    receiving_yards = IntegerProperty()
    receiving_touchdowns = IntegerProperty()
    fumbles = IntegerProperty()
    fumbles_lost = IntegerProperty()
    solo_tackles = IntegerProperty()
    assisted_tackles = IntegerProperty()
    sacks = FloatProperty()
    defensive_interceptions = IntegerProperty()
    forced_fumbles = IntegerProperty()
    fumble_recoveries = IntegerProperty()
    defensive_touchdowns = IntegerProperty()
    field_goals_attempted = IntegerProperty()
    field_goals_made = IntegerProperty()
    extra_points_attempted = IntegerProperty()
    extra_points_made = IntegerProperty()
    updated_at = DateTimeNeo4jFormatProperty()


class PlayerGameStats(PlayerStats):
    player_game_stats_id = StringProperty(unique_index=True, required=True)
    week = IntegerProperty()
    for_game = RelationshipTo('Game', 'FOR_GAME')
    for_team = RelationshipTo('Team', 'FOR_TEAM')


class PlayerSeasonStats(PlayerStats):
    player_season_stats_id = StringProperty(unique_index=True, required=True)
    games_played = IntegerProperty()
    games_started = IntegerProperty()
    for_season = RelationshipTo('Season', 'FOR_SEASON')

class Player(StructuredNode):
    api_player_id = StringProperty(required=True, unique_index=True)
    first_name = StringProperty()
    last_name = StringProperty()
    player_number = IntegerProperty()
    position = StringProperty(choices={"QB": "quarterback",
                                       "RB": "running back",
                                       "LB": "linebacker",
                                       "TE": "Tight End",
                                       "WR": "Wide Receiver",
                                       "FB": "Full Back",
                                       "G": "Guard",
                                       "C": "Center",
                                       "CB": "Corner Back",
                                       "DT": "Defensive Tackle",
                                       "OT": "Offensive Tackle",
                                       "DE": "Defensive End",
                                       "S": "Safety",
                                       "PK": "Placekicker",
                                       "P": "Punter",
                                       "LS": "Long snapper",
                                       "KR": "Kick Receiver",
                                       "DB": "Defensive Back",
                                       "DL": "Defense Lineman",
                                       "OL": "Offensive Lineman",})

    active = BooleanProperty() # if the player is actively playing in the league
    load_date = DateTimeNeo4jFormatProperty(default_now=True)

    member_of = RelationshipTo('Team', 'MEMBER_OF', model=PlayerMemberOfTeam)
    member_of_roster = RelationshipTo('Roster', 'MEMBER_OF', model=PlayerMemberOfTeam)
    played_in = RelationshipTo('Game', 'PLAYED_IN', model=PlayedInGame)
    game_stats = RelationshipTo('PlayerGameStats', 'HAS_GAME_STATS')
    season_stats = RelationshipTo('PlayerSeasonStats', 'HAS_SEASON_STATS')
