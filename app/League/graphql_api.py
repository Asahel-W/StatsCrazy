from datetime import date, datetime, timezone
from functools import partial
from pathlib import Path

from django.core.cache import cache
from graphql import GraphQLError, StringValueNode, build_schema, get_named_type, value_from_ast_untyped
from neomodel import db

from .models import PublishedStat
from .stat_feed import CACHE_SECONDS, stat_posts, stat_seasons


schema = build_schema(Path(__file__).with_name("schema.graphql").read_text(encoding="utf-8"))

ALIASES = {
    "Player": {"player_id": "api_player_id"},
    "Team": {"team_id": "api_team_id"},
    "Game": {"game_id": "api_game_id", "kickoff": "kickoff_date"},
}

ROOTS = {
    "player": "Player", "players": "Player",
    "team": "Team", "teams": "Team",
    "game": "Game", "games": "Game",
    "play": "Play", "plays": "Play",
    "event": "Event", "events": "Event",
    "season": "Season", "seasons": "Season",
    "playerGameStats": "PlayerGameStats",
    "playerSeasonStats": "PlayerSeasonStats",
    "rosters": "Roster",
}

ORDER_BY = {
    "Player": "n.last_name, n.first_name, n.api_player_id",
    "Game": "n.kickoff_date DESC, n.api_game_id",
    "Play": "n.play_order, n.play_id",
    "Event": "n.sequence, n.event_id",
    "Team": "n.name, n.api_team_id",
    "Season": "n.year DESC",
    "Roster": "n.year DESC, n.roster_id",
    "PlayerGameStats": "n.season DESC, n.week DESC, n.player_game_stats_id",
    "PlayerSeasonStats": "n.season DESC, n.player_season_stats_id",
}

ROOT_MATCHES = {
    ("Game", "team_id"): "(:Team {api_team_id: $team_id})-[:PLAYED_IN]->(n:Game)",
    ("Play", "game_id"): "(:Game {api_game_id: $game_id})-[:HAS_PLAY]->(n:Play)",
    ("Event", "play_id"): "(:Play {play_id: $play_id})-[:HAS_EVENT]->(n:Event)",
    ("PlayerGameStats", "player_id"): "(:Player {api_player_id: $player_id})-[:HAS_GAME_STATS]->(n:PlayerGameStats)",
    ("PlayerGameStats", "game_id"): "(:Game {api_game_id: $game_id})<-[:FOR_GAME]-(n:PlayerGameStats)",
    ("PlayerSeasonStats", "player_id"): "(:Player {api_player_id: $player_id})-[:HAS_SEASON_STATS]->(n:PlayerSeasonStats)",
    ("Roster", "team_id"): "(:Team {api_team_id: $team_id})<-[:OWNED_BY]-(n:Roster)",
}

FILTERS = {
    ("Player", "team_id"): (
        "EXISTS { (n)-[:MEMBER_OF]->(roster:Roster)-[:OWNED_BY]->(:Team {api_team_id: $team_id}) "
        "WHERE $season IS NULL OR roster.season = $season }"
    ),
    ("Player", "season"): "EXISTS { (n)-[:MEMBER_OF]->(:Roster {season: $season}) }",
    ("Player", "name"): (
        "replace(toLower(coalesce(n.first_name, '') + ' ' + coalesce(n.last_name, '')), '.', '') "
        "CONTAINS $name"
    ),
    ("Game", "location"): (
        "(toLower(coalesce(n.location, '')) CONTAINS toLower($location) "
        "OR toLower(coalesce(n.stadium, '')) CONTAINS toLower($location))"
    ),
    ("Game", "date"): (
        "CASE WHEN coalesce(n.espn_kickoff_date, n.kickoff_date) IS NULL THEN date(n.date) "
        "ELSE date(datetime({epochSeconds: toInteger(coalesce(n.espn_kickoff_date, n.kickoff_date)), "
        "timezone: 'America/New_York'})) END = date($date)"
    ),
}


def serialize_date(value):
    if isinstance(value, (float, int)):
        return datetime.fromtimestamp(value, timezone.utc).date().isoformat()
    return str(value)[:10]


def parse_date(value):
    try:
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError
        return value
    except ValueError as error:
        raise GraphQLError("Use an ISO calendar date in YYYY-MM-DD format.") from error


def parse_date_literal(node, variables=None):
    if not isinstance(node, StringValueNode):
        raise GraphQLError("Provide the date as a string.", nodes=node)
    return parse_date(node.value)


def serialize_datetime(value):
    if isinstance(value, (float, int)):
        value = datetime.fromtimestamp(value, timezone.utc)
    return value.isoformat() if isinstance(value, datetime) else str(value)


def pagination(limit, offset):
    if limit is None or offset is None or not 1 <= limit <= 100 or offset < 0:
        raise GraphQLError("Use a limit between 1 and 100 and a nonnegative offset.")
    return {"limit": limit, "offset": offset}


def charge_resolver(info):
    context = info.context
    if isinstance(context, dict) and "resolver_budget" in context:
        if context["resolver_budget"] <= 0:
            raise GraphQLError("Query exceeds the resolver limit. Reduce pagination or nested fields.")
        context["resolver_budget"] -= 1


def root_field(label, singular, parent, info, limit=25, offset=0, **filters):
    charge_resolver(info)
    parameters = pagination(1 if singular else limit, offset)
    if label == "Player" and filters.get("team_id") is not None:
        parameters["season"] = filters.get("season")
    predicates = []
    match = None
    for name, value in filters.items():
        if value is None:
            continue
        if name in {"name", "location"}:
            value = " ".join(value.split())
            if not value:
                continue
            if name == "name":
                value = value.lower().replace(".", "")
        if name in {"game_id", "team_id"}:
            try:
                value = int(value)
            except ValueError as error:
                raise GraphQLError(f"{name} must be a numeric ID.") from error
        parameters[name] = value
        relationship = ROOT_MATCHES.get((label, name))
        if relationship:
            if match is None:
                match = relationship
            else:
                predicates.append(f"EXISTS {{ {relationship} }}")
            continue
        property_name = ALIASES.get(label, {}).get(name, name)
        predicates.append(FILTERS.get((label, name), f"n.{property_name} = ${name}"))
    where = "WHERE " + " AND ".join(predicates) if predicates else ""
    pattern = match or f"(n:{label})"
    projection = "DISTINCT n" if match else "n"
    rows, _ = db.cypher_query(
        f"MATCH {pattern} {where} RETURN {projection} ORDER BY {ORDER_BY[label]} SKIP $offset LIMIT $limit",
        parameters,
    )
    nodes = [row[0] for row in rows]
    return next(iter(nodes), None) if singular else nodes


def relationship_field(label, target, relation, direction, singular, edges, parent, info, limit=25, offset=0):
    charge_resolver(info)
    parameters = pagination(1 if singular else limit, offset)
    parameters["id"] = parent.element_id
    path = f"-[r:{relation}]->" if direction == "OUT" else f"<-[r:{relation}]-"
    projection = "n, properties(r)" if edges else "DISTINCT n"
    rows, _ = db.cypher_query(
        f"MATCH (parent:{label}){path}(n:{target}) WHERE elementId(parent) = $id "
        f"RETURN {projection} ORDER BY {ORDER_BY[target]} SKIP $offset LIMIT $limit",
        parameters,
    )
    if edges:
        return [{"node": node, "properties": properties} for node, properties in rows]
    nodes = [row[0] for row in rows]
    return next(iter(nodes), None) if singular else nodes


def node_property(property_name, parent, info):
    if property_name == "kickoff_date":
        return parent.get("espn_kickoff_date", parent.get(property_name))
    return parent.get(property_name)


def resolve_stats_seasons(parent, info):
    charge_resolver(info)
    return stat_seasons()


def resolve_stats_history_seasons(parent, info):
    charge_resolver(info)
    return list(PublishedStat.objects.order_by("-season").values_list("season", flat=True).distinct())


def resolve_stats_history(parent, info, season=None, topic=None, limit=12, offset=0):
    charge_resolver(info)
    pagination(limit, offset)
    history = PublishedStat.objects.all()
    if season is not None:
        history = history.filter(season=season)
    if topic is not None:
        history = history.filter(topic=topic)
    return [
        {**post.snapshot, "publishedAt": post.published_at, "publicationDate": post.publication_date}
        for post in history[offset:offset + limit]
    ]


def resolve_stats_feed(parent, info, season=None, topic=None, limit=12, offset=0):
    charge_resolver(info)
    pagination(limit, offset)
    seasons = stat_seasons()
    if season is None:
        season = next(iter(seasons), None)
    if season not in seasons:
        return []
    posts = cache.get_or_set(f"stat-feed:posts:{season}", lambda: stat_posts(season), CACHE_SECONDS)
    if topic is not None:
        posts = [item for item in posts if item["topic"] == topic]
    return posts[offset:offset + limit]


schema.get_type("Date").serialize = serialize_date
schema.get_type("Date").parse_value = parse_date
schema.get_type("Date").parse_literal = parse_date_literal
schema.get_type("DateTime").serialize = serialize_datetime
schema.query_type.fields["statsSeasons"].resolve = resolve_stats_seasons
schema.query_type.fields["statsHistorySeasons"].resolve = resolve_stats_history_seasons
schema.query_type.fields["statsHistory"].resolve = resolve_stats_history
schema.query_type.fields["statsFeed"].resolve = resolve_stats_feed

for name, label in ROOTS.items():
    field = schema.query_type.fields[name]
    field.resolve = partial(root_field, label, "limit" not in field.args)

for label in set(ROOTS.values()):
    node_type = schema.get_type(label)
    for name, field in node_type.fields.items():
        directive = next((item for item in field.ast_node.directives if item.name.value == "relationship"), None)
        if directive is None:
            if not name.endswith("Edges"):
                field.resolve = partial(node_property, ALIASES.get(label, {}).get(name, name))
            continue
        metadata = {arg.name.value: value_from_ast_untyped(arg.value) for arg in directive.arguments}
        relation = (label, get_named_type(field.type).name, metadata["type"], metadata["direction"])
        field.resolve = partial(relationship_field, *relation, "limit" not in field.args, False)
        if "properties" in metadata:
            node_type.fields[name + "Edges"].resolve = partial(relationship_field, *relation, False, True)
