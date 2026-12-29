from datetime import date, datetime, timezone
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings

from .models import PublishedStat
from .stat_publication import publish_daily_stat


def candidate(stat_id, headline):
    return {
        "id": stat_id, "headline": headline, "detail": "", "label": "Tackle pairs",
        "topic": "DEFENSE", "season": 2022, "occurredAt": 1672527600,
        "seasonTotal": False, "references": [],
    }


@patch("League.stat_publication.stat_seasons", return_value=(2022,))
@patch("League.stat_publication.stat_posts")
class DailyStatPublicationTests(TestCase):
    def test_retries_do_not_republish_or_change_a_post(self, get_posts, get_seasons):
        day = date(2023, 1, 2)
        old_stat = candidate("pair:1:2", "Original headline")
        get_posts.return_value = [old_stat]
        first, created = publish_daily_stat(day)
        self.assertTrue(created)

        updated = candidate(old_stat["id"], "Recalculated headline")
        second_stat = candidate("tackles:1:3", "Different finding")
        get_posts.return_value = [updated, second_stat]
        same_day, created = publish_daily_stat(day)
        self.assertFalse(created)
        self.assertEqual(first.pk, same_day.pk)
        self.assertEqual(same_day.snapshot["headline"], "Original headline")

        next_day, created = publish_daily_stat(date(2023, 1, 3))
        self.assertTrue(created)
        self.assertEqual(next_day.stat_id, second_stat["id"])
        self.assertEqual(list(PublishedStat.objects.values_list("stat_id", flat=True)), [second_stat["id"], old_stat["id"]])

    def test_exhausted_candidates_do_not_create_a_duplicate(self, get_posts, get_seasons):
        get_posts.return_value = [candidate("pair:1:2", "Only available finding")]
        publish_daily_stat(date(2023, 1, 2))
        self.assertEqual(publish_daily_stat(date(2023, 1, 3)), (None, False))
        self.assertEqual(PublishedStat.objects.count(), 1)

    def test_saved_candidates_can_publish_during_a_neo4j_outage(self, get_posts, get_seasons):
        get_posts.return_value = [candidate("pair:1:2", "First finding"), candidate("tackles:1:3", "Second finding")]
        first, created = publish_daily_stat(date(2023, 1, 2))
        self.assertTrue(created)
        self.assertEqual(first.stat_id, "pair:1:2")

        get_seasons.side_effect = RuntimeError("graph unavailable")
        second, created = publish_daily_stat(date(2023, 1, 3))
        self.assertTrue(created)
        self.assertEqual(second.stat_id, "tackles:1:3")
        self.assertEqual(PublishedStat.objects.count(), 2)

    @override_settings(STAT_PUBLISH_TIME_ZONE="America/Phoenix")
    def test_uses_local_calendar_date(self, get_posts, get_seasons):
        get_posts.return_value = [candidate("pair:1:2", "Only available finding")]
        with patch("League.stat_publication.timezone.now", return_value=datetime(2023, 1, 3, 6, 30, tzinfo=timezone.utc)):
            post, created = publish_daily_stat()
        self.assertTrue(created)
        self.assertEqual(post.publication_date, date(2023, 1, 2))

    def test_database_rejects_duplicate_date_and_identity(self, get_posts, get_seasons):
        first = candidate("pair:1:2", "Only available finding")
        get_posts.return_value = [first]
        actual, _ = publish_daily_stat(date(2023, 1, 2))

        for stat_id, day in ((first["id"], date(2023, 1, 3)), ("pair:8:9", actual.publication_date)):
            with self.assertRaises(IntegrityError), transaction.atomic():
                PublishedStat.objects.create(
                    stat_id=stat_id, publication_date=day, season=2022, topic="DEFENSE", snapshot=first,
                )
