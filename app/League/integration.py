import http.client
import json
import os
import hashlib
import time
from collections.abc import Callable
from contextlib import closing
from datetime import date, datetime
from typing import Any

from django.utils import timezone
from dateutil.relativedelta import relativedelta

from django.tasks import task

from .models import CachedAPIResponse


def get_cache(hash_str: str) -> dict[str, Any] | None:
    cached = CachedAPIResponse.objects.filter(
        cache_key=hash_str,
        expires_at__gte=timezone.now()
    ).first()

    if cached:
        return cached.response
    return None


def get_latest_request_time(provider: str) -> datetime | None:
    """Return when the provider's latest uncached API response was saved."""
    return (
        CachedAPIResponse.objects.filter(provider=provider)
        .order_by("-fetched_at")
        .values_list("fetched_at", flat=True)
        .first()
    )


def serialize_dates(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()

    raise TypeError(f"Cannot serialize {type(value).__name__}")


def create_hash(request_details):
    return hashlib.sha256(
        json.dumps(request_details, sort_keys=True, default=serialize_dates).encode()
    ).hexdigest()


def url_builder(url: str, arguments: dict[str, str]) -> str:
    if len(arguments) > 0: url += "?"
    for key, value in arguments.items():
        url += key + "=" + value + "&"
    if len(arguments) > 0: url = url[:-1]
    return url


def espn_plays(drives, competitors):
    sides = {str(team["team_id"]): team["home_away"] for team in competitors}
    plays = {}
    scores = {"home": 0, "away": 0}
    for play in sorted(
        (play for drive in drives for play in drive.get("plays", []) if play.get("text")),
        key=lambda play: int(play.get("sequenceNumber") or 0),
    ):
        if not play.get("id") or str(play["id"]) in plays:
            continue
        description = play["text"]
        play_type = (play.get("type") or {}).get("text")
        kind = (play_type or "").casefold()
        nullified = "no play" in description.casefold()
        clock = (play.get("clock") or {}).get("displayValue", "").split(":")
        start = play.get("start") or {}
        units = {
            participant["type"]: str(participant["id"])
            for participant in play.get("teamParticipants") or []
            if participant.get("id") and participant.get("type")
        }
        start_team = str((start.get("team") or {}).get("id")) if start.get("down") else None
        offense = sides.get(units.get("offense", start_team))
        defense = sides.get(units.get("defense"))
        if defense is None and offense in {"home", "away"} and start.get("down") and len(sides) == 2:
            defense = "away" if offense == "home" else "home"
        difference = None
        if offense is not None and all(value is not None for value in scores.values()):
            other_side = "away" if offense == "home" else "home"
            difference = scores[offense] - scores[other_side]
        scores = {"home": play.get("homeScore"), "away": play.get("awayScore")}
        complete = kind in {"pass reception", "passing touchdown"} and not nullified
        interception = "interception" in kind and not nullified
        rush = kind in {"rush", "rushing touchdown"} and not nullified
        yards = play.get("statYardage") if not nullified else None
        record = {
            "play_id": play.get("id"),
            "sequence": play.get("sequenceNumber"),
            "type": play_type,
            "description": description,
            "quarter": (play.get("period") or {}).get("number"),
            "offense": offense,
            "defense": defense,
            "clock_seconds_remaining": int(clock[0]) * 60 + int(clock[1])
            if len(clock) == 2 and all(part.isdecimal() for part in clock) else None,
            "down": start.get("down") or None,
            "yards_to_go": start.get("distance") if start.get("down") else None,
            "yardline_100": start.get("yardsToEndzone") if start.get("down") else None,
            "score_differential": difference,
            "nullified": nullified,
            "pass_attempt": complete or interception or (kind == "pass incompletion" and not nullified),
            "complete_pass": complete,
            "rush_attempt": rush,
            "sack": "sack" in kind and not nullified,
            "interception": interception,
            "fumble": ("fumble" in kind or " fumbles" in description.casefold()) and not nullified,
            "touchdown": "touchdown" in kind and not nullified,
            "yards_gained": yards,
            "passing_yards": yards if complete else None,
            "rushing_yards": yards if rush else None,
            "air_yards": play.get("airYards") if not nullified else None,
            "yards_after_catch": play.get("yardsAfterCatch") if complete else None,
        }
        plays[str(play["id"])] = record
    return list(plays.values())


class GameStats:
    def __init__(self, api_queue: "ApiQueue | None" = None):
        self.provider = "sports.core.api.espn.com"
        self.game_package_provider = "cdn.espn.com"
        self.headers = {}
        self.queue = api_queue or ApiQueue(
            requests_per_minute=300,
            latest_request_at=lambda: get_latest_request_time(self.provider),
        )

    def get_all_plays(self, gamedate: str):
        arguments = {"dates": gamedate}
        url = "/v2/sports/football/leagues/nfl/events"

        games = self.create_send_command(self.provider, url, arguments)
        pbp = {}
        for game in games["items"]:
            game_id = game["$ref"].split("/")[-1].split("?")[0]
            if game_id:
                arguments = {"xhr": "1", "gameId": game_id}
                url = "/core/nfl/playbyplay"

                response = self.create_send_command(self.game_package_provider, url, arguments)["gamepackageJSON"]
                drives = response.get("drives") or {}
                header = response["header"]
                competition = header["competitions"][0]
                teams = []
                for competitor in competition.get("competitors", []):
                    team = competitor.get("team", {})
                    teams.append({
                        "team_id": team.get("id", competitor.get("id")),
                        "abbreviation": team.get("abbreviation"),
                        "name": team.get("displayName"),
                        "home_away": competitor.get("homeAway"),
                        "score": competitor.get("score"),
                    })

                current_drive = drives.get("current")
                if isinstance(current_drive, dict):
                    current_drive = [current_drive]
                all_drives = (drives.get("previous") or []) + (current_drive or [])

                pbp[game_id] = {
                    "kickoff_date": competition["date"],
                    "season": header["season"]["year"],
                    "teams": teams,
                    "plays": espn_plays(all_drives, teams),
                    "boxscore": (response.get("boxscore") or {}).get("players") or [],
                    "completed": (competition.get("status") or {}).get("type", {}).get("completed"),
                    "neutral_site": competition.get("neutralSite") is True,
                }
        return pbp


    def create_send_command(self, provider, url, arguments):
        request_details = {
            "provider": provider,
            "endpoint": url,
            "params": arguments,
        }

        request_hash = create_hash(request_details)

        cached_response = get_cache(request_hash)
        if cached_response is not None:
            return cached_response

        self.queue.insert(Node({
            "url": url,
            "arguments": arguments,
            "request_details": request_details,
            "request_hash": request_hash,
        }))
        try:
            return self.queue.send_requests(self._send_api_request)[-1]
        except (OSError, ValueError, RuntimeError):
            # The day task can retry. A failed ESPN request must not block later tasks.
            self.queue.pop()
            raise


    def _send_api_request(self, api_request: dict[str, Any]):
        """Send one cache miss. Rate limiting is handled by ``ApiQueue``."""
        request_details = api_request["request_details"]
        with closing(http.client.HTTPSConnection(request_details["provider"], timeout=30)) as conn:
            conn.request(
                method="GET",
                url=url_builder(api_request["url"], api_request["arguments"]),
                headers=self.headers,
            )
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"ESPN request failed with HTTP {response.status}.")
            data = json.loads(response.read())
        CachedAPIResponse.objects.create(
            response=data,
            params=request_details["params"],
            provider=request_details["provider"],
            endpoint=request_details["endpoint"],
            cache_key=api_request["request_hash"],
            expires_at=timezone.now() + relativedelta(years=2),
        )
        return data


class TeamStats:
    def __init__(self, api_queue: "ApiQueue | None" = None):
        self.provider = "v1.american-football.api-sports.io"
        self.key = os.getenv("API_SPORTS_KEY")
        self.conn = http.client.HTTPSConnection(self.provider)
        self.headers = {"x-apisports-key": self.key}
        self.queue = api_queue or ApiQueue(
            requests_per_minute=300,
            latest_request_at=lambda: get_latest_request_time(self.provider),
        )

    def get_all_seasons(self):
        arguments = {}
        url = "/seasons"

        return self.create_send_command(url, arguments)

    def get_all_teams(self, league_id, season) -> list[dict[str, str]]:
        arguments = {"league": league_id, "season": season}
        url = "/teams"

        return self.create_send_command(url, arguments)

    def get_all_players_in_team(self, team_id, season_id) -> list[dict[str, str]]:
        arguments = {"team": team_id, "season": season_id}
        url = "/players"

        return self.create_send_command(url, arguments)

    def get_game(self, league_id: str, game_date: str):
        arguments = {"league": league_id, "date": game_date}
        url = "/games"

        return self.create_send_command(url, arguments)

    def get_season_games(self, league_id: str, season: int, *, refresh=False):
        return self.create_send_command("/games", {"league": league_id, "season": str(season)}, refresh=refresh)

    def create_send_command(self, url, arguments, *, refresh=False):
        request_details = {
            "provider": self.provider,
            "endpoint": url,
            "params": arguments,
        }

        request_hash = create_hash(request_details)

        cached_response = None if refresh else get_cache(request_hash)
        if cached_response is not None and not cached_response.get("errors"):
            return cached_response["response"]

        self.queue.insert(Node({
            "url": url,
            "arguments": arguments,
            "request_details": request_details,
            "request_hash": request_hash,
        }))
        return self.queue.send_requests(self._send_api_request)[-1]

    def _send_api_request(self, api_request: dict[str, Any]):
        """Send one cache miss. Rate limiting is handled by ``ApiQueue``."""
        self.conn.request(
            method="GET",
            url=url_builder(api_request["url"], api_request["arguments"]),
            headers=self.headers,
        )
        response = self.conn.getresponse()
        data = json.loads(response.read())
        if response.status != 200 or data.get("errors"):
            raise RuntimeError(f"API-Sports request failed (HTTP {response.status}): {data.get('errors')}")

        request_details = api_request["request_details"]
        CachedAPIResponse.objects.update_or_create(
            cache_key=api_request["request_hash"],
            defaults={
                "response": data,
                "params": request_details["params"],
                "provider": request_details["provider"],
                "endpoint": request_details["endpoint"],
                "expires_at": timezone.now() + relativedelta(years=2),
            },
        )
        return data["response"]


class ApiQueue:
    def __init__(
        self,
        requests_per_minute: int = 10,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = timezone.now,
        latest_request_at: Callable[[], datetime | None] | None = None,
    ):
        if requests_per_minute <= 0:
            raise ValueError("requests_per_minute must be greater than zero")

        self.front = None
        self.back = None
        self.requests_per_minute = requests_per_minute
        self.request_interval = 60 / requests_per_minute
        self._sleep = sleep
        self._now = now
        self._latest_request_at = latest_request_at or (lambda: None)
        self._last_sent_at = None

    def insert(self, node: "Node"):
        if self.front is None:
            self.front = node
            self.back = node
        else:
            self.front.next = node
            self.front = node

    def pop(self) -> "Node | None":
        if self.back is None:
            return None

        ret_node = self.back
        self.back = self.back.next
        ret_node.next = None
        if self.back is None:
            self.front = None
        return ret_node

    def peek(self):
        if self.back is not None:
            return self.back.data
        return None

    def send_requests(
        self,
        send_request: Callable[[dict[str, Any]], Any],
    ) -> list[Any]:
        """Send every queued request in FIFO order.

        ``send_request`` receives the request dictionary stored in each ``Node``.
        Outbound calls are evenly spaced to stay within ``requests_per_minute``.
        Requests inserted while processing are included in the same run.
        """
        responses = []
        persisted_last_request = self._latest_request_at()
        if (
            persisted_last_request is not None
            and (
                self._last_sent_at is None
                or persisted_last_request > self._last_sent_at
            )
        ):
            self._last_sent_at = persisted_last_request

        while self.back is not None:
            if self._last_sent_at is not None:
                elapsed = (self._now() - self._last_sent_at).total_seconds()
                wait_seconds = self.request_interval - elapsed
                if wait_seconds > 0:
                    self._sleep(wait_seconds)

            node = self.back
            responses.append(send_request(node.data))
            self.pop()
            self._last_sent_at = self._now()

        return responses


class Node:
    def __init__(self, api_request: dict):
        self.data = api_request
        self.next = None
