from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import PublishedStat, StatCandidate
from .stat_feed import stat_posts, stat_seasons


def publication_zone():
    return ZoneInfo(settings.STAT_PUBLISH_TIME_ZONE)


def unused_candidates(cutoff):
    published_ids = PublishedStat.objects.order_by().values("stat_id")
    return StatCandidate.objects.filter(occurred_at__lt=cutoff).exclude(stat_id__in=published_ids)


def prepare_stat_candidates(cutoff, *, minimum=1):
    """Keep unpublished snapshots ready for days when Neo4j is slow."""
    if unused_candidates(cutoff).count() >= minimum:
        return
    used = set(PublishedStat.objects.values_list("stat_id", flat=True))
    used.update(StatCandidate.objects.values_list("stat_id", flat=True))
    seasons = stat_seasons()
    for limit in (30, 120, 100_000):
        for season in seasons:
            candidates = [
                StatCandidate(stat_id=item["id"], season=season, occurred_at=item["occurredAt"], snapshot=item)
                for item in stat_posts(season, per_pattern=limit)
                if item["id"] not in used and item["occurredAt"] < cutoff
            ]
            if candidates:
                StatCandidate.objects.bulk_create(candidates, ignore_conflicts=True)
                used.update(item.stat_id for item in candidates)
            if unused_candidates(cutoff).count() >= minimum:
                return


def publish_daily_stat(publication_date=None):
    zone = publication_zone()
    now = timezone.now()
    day = publication_date if publication_date is not None else now.astimezone(zone).date()
    existing = PublishedStat.objects.filter(publication_date=day).first()
    if existing:
        return existing, False

    previous = PublishedStat.objects.filter(publication_date__lt=day).values_list("stat_id", flat=True).first()
    last_pattern = previous.partition(":")[0] if previous else None
    end_of_day = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    cutoff = min(end_of_day.timestamp(), now.timestamp())
    prepare_stat_candidates(cutoff)
    candidates = sorted(
        unused_candidates(cutoff),
        key=lambda item: (-item.season, item.stat_id.partition(":")[0] == last_pattern),
    )
    for item in candidates:
        try:
            with transaction.atomic():
                published, created = PublishedStat.objects.get_or_create(
                    publication_date=day,
                    defaults={
                        "stat_id": item.stat_id,
                        "season": item.season,
                        "topic": item.snapshot["topic"],
                        "snapshot": item.snapshot,
                    },
                )
                if created:
                    StatCandidate.objects.filter(pk=item.pk).delete()
                return published, created
        except IntegrityError:
            # A concurrent run may have published the same stat on another day.
            if not PublishedStat.objects.filter(stat_id=item.stat_id).exists():
                raise
    return None, False
