# League/tests.py
from datetime import timedelta
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from .integration import (
    ApiQueue,
    Node,
    TeamStats,
    get_latest_request_time,
    url_builder,
)
from .models import CachedAPIResponse


class IntegrationTests(TestCase):
    def test_output(self):
        integration = TeamStats()
        result = integration.get_all_teams("1", "2022")
        print(result)

    def test_url_builder(self):
        test_url = "/teams"
        test_arguments = {"test": "123", "test_again": "weTest"}
        test_url = url_builder(test_url, test_arguments)
        assert test_url == "/teams?test=123&test_again=weTest"


class ApiQueueTests(SimpleTestCase):
    def test_send_requests_uses_fifo_order_and_rate_limit(self):
        current_time = [timezone.now()]

        def now():
            return current_time[0]

        sleep = Mock(
            side_effect=lambda seconds: current_time.__setitem__(
                0,
                current_time[0] + timedelta(seconds=seconds),
            )
        )
        sender = Mock(side_effect=lambda request: request["id"])
        queue = ApiQueue(
            requests_per_minute=10,
            sleep=sleep,
            now=now,
            latest_request_at=lambda: current_time[0] - timedelta(seconds=3),
        )
        queue.insert(Node({"id": 1}))
        queue.insert(Node({"id": 2}))
        queue.insert(Node({"id": 3}))

        responses = queue.send_requests(sender)

        self.assertEqual(responses, [1, 2, 3])
        self.assertEqual(
            [call.args[0] for call in sender.call_args_list],
            [{"id": 1}, {"id": 2}, {"id": 3}],
        )
        self.assertEqual(
            [call.args[0] for call in sleep.call_args_list],
            [3, 6, 6],
        )
        self.assertIsNone(queue.peek())

    def test_pop_on_empty_queue_returns_none(self):
        self.assertIsNone(ApiQueue().pop())

    def test_non_positive_request_limit_is_rejected(self):
        with self.assertRaises(ValueError):
            ApiQueue(requests_per_minute=0)

    def test_failed_request_remains_in_queue(self):
        queue = ApiQueue(requests_per_minute=10)
        request = {"id": 1}
        queue.insert(Node(request))

        with self.assertRaises(RuntimeError):
            queue.send_requests(Mock(side_effect=RuntimeError("API unavailable")))

        self.assertEqual(queue.peek(), request)


class TeamStatsQueueTests(SimpleTestCase):
    @patch("League.integration.get_cache")
    def test_cache_hit_bypasses_queue(self, get_cache):
        get_cache.return_value = {"response": [{"id": 1}]}
        queue = Mock()
        stats = TeamStats(api_queue=queue)

        response = stats.get_all_teams("1", "2025")

        self.assertEqual(response, [{"id": 1}])
        queue.insert.assert_not_called()
        queue.send_requests.assert_not_called()

    @patch("League.integration.get_cache", return_value=None)
    def test_cache_miss_is_added_to_queue(self, get_cache):
        queue = Mock()
        queue.send_requests.return_value = [[{"id": 1}]]
        stats = TeamStats(api_queue=queue)

        response = stats.get_all_teams("1", "2025")

        self.assertEqual(response, [{"id": 1}])
        queued_node = queue.insert.call_args.args[0]
        self.assertEqual(queued_node.data["url"], "/teams")
        self.assertEqual(
            queued_node.data["arguments"],
            {"league": "1", "season": "2025"},
        )
        queue.send_requests.assert_called_once()


class LatestRequestTimeTests(TestCase):
    def test_latest_request_is_scoped_to_provider(self):
        expires_at = timezone.now() + timedelta(days=1)
        CachedAPIResponse.objects.create(
            cache_key="a" * 64,
            provider="other-provider",
            endpoint="/teams",
            response={"response": []},
            expires_at=expires_at,
        )
        expected = CachedAPIResponse.objects.create(
            cache_key="b" * 64,
            provider="v1.american-football.api-sports.io",
            endpoint="/teams",
            response={"response": []},
            expires_at=expires_at,
        )

        latest = get_latest_request_time(
            "v1.american-football.api-sports.io"
        )

        self.assertEqual(latest, expected.fetched_at)
