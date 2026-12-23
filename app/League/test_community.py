from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from .models import PlayerStatUpdate, PublishedStat
from .player_tracking import refresh_tracked_players


class CommunityTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.client.get("/api/account/")
        self.password = "test-only-Community-97"

    def post(self, path, **body):
        return self.client.post(
            path, body, content_type="application/json",
            HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value,
        )

    def create_account(self):
        return self.post(
            "/api/account/create/", username="gridiron",
            password=self.password, password_confirmation=self.password,
        )

    def test_session_required_for_comments_and_csrf_enforced(self):
        stat = PublishedStat.objects.create(
            stat_id="test:week:10", publication_date=date(2022, 11, 11),
            season=2022, topic="DEFENSE", snapshot={},
        )
        url = f"/api/stats/{stat.stat_id}/comments/"
        self.assertEqual(self.client.post(url, {"body": "Hello"}, content_type="application/json").status_code, 403)
        self.assertEqual(self.post(url, body="Hello").status_code, 401)
        self.assertEqual(self.create_account().status_code, 201)
        self.assertEqual(self.post(url, body=" ").status_code, 400)
        self.assertEqual(self.post("/api/stats/missing/comments/", body="Hello").status_code, 404)
        self.assertEqual(self.post(url, body="  Great stat  ").status_code, 201)
        self.assertEqual(self.post("/api/account/sign-out/").json(), {"user": None})
        comment = self.client.get(url).json()["comments"][0]
        self.assertEqual((comment["author"], comment["body"]), ("gridiron", "Great stat"))
        self.assertEqual(self.post("/api/account/sign-in/", username="gridiron", password=self.password).status_code, 200)
        self.assertEqual(self.client.get("/api/account/").json(), {"user": {"username": "gridiron"}})

    @patch("League.player_tracking.db.cypher_query")
    def test_tracking_survives_new_seasons_and_ignores_identical_imports(self, query):
        season_2023 = ("source:100", "100_17_2023", "Test", "Player")
        season_2024 = ("source:100", "100_19_2024", "Test", "Player")
        stats = {"player_season_stats_id": "old-stats", "passing_yards": 100}
        query.return_value = ([(*season_2023, stats)], [])
        self.assertEqual(self.create_account().status_code, 201)
        watch_url = "/api/tracking/set/"
        self.assertEqual(self.post(watch_url, player_id=season_2023[1], enabled=True).status_code, 201)
        refresh_tracked_players()
        self.assertEqual(PlayerStatUpdate.objects.count(), 0)

        query.return_value = ([(*season_2023, {**stats, "updated_at": "new timestamp"})], [])
        refresh_tracked_players()
        self.assertEqual(PlayerStatUpdate.objects.count(), 0)

        query.return_value[0].append(
            (*season_2024, {"player_game_stats_id": "new-game", "passing_yards": 200})
        )
        refresh_tracked_players([season_2024[1]])
        refresh_tracked_players()
        self.assertEqual(self.post(watch_url, player_id=season_2024[1], enabled=True).status_code, 200)
        tracking = self.client.get("/api/tracking/").json()
        self.assertEqual(len(tracking["players"]), 1)
        self.assertEqual(tracking["unread"], 1)
        update, = tracking["updates"]
        self.assertEqual(update["player_id"], season_2024[1])

        other_user = get_user_model().objects.create_user(username="other")
        other = Client()
        other.force_login(other_user)
        self.assertEqual(other.get("/api/tracking/").json(), {"players": [], "updates": [], "unread": 0})
        other.post("/api/tracking/read/", {"through": update["id"]}, content_type="application/json")
        self.assertFalse(PlayerStatUpdate.objects.get().read)
        self.assertEqual(self.post("/api/tracking/read/", through=update["id"]).status_code, 200)
        self.assertEqual(self.post(watch_url, player_id=season_2023[1], enabled=False).status_code, 200)
        refresh_tracked_players()
        tracking = self.client.get("/api/tracking/").json()
        self.assertEqual((tracking["players"], tracking["unread"]), ([], 0))
        self.assertEqual(len(tracking["updates"]), 1)
