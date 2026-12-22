from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError
from django.utils import timezone

from .models import PublishedStat
from .stat_feed import stat_posts, stat_seasons


def publication_zone():
    return ZoneInfo(settings.STAT_PUBLISH_TIME_ZONE)


def publish_daily_stat(publication_date=None):
    zone = publication_zone()
    now = timezone.now()
    day = publication_date if publication_date is not None else now.astimezone(zone).date()
    existing = PublishedStat.objects.filter(publication_date=day).first()
    if existing:
        return existing, False

    history = list(PublishedStat.objects.values_list("stat_id", flat=True))
    used = set(history)
    last_pattern = history[0].partition(":")[0] if history else None
    end_of_day = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    cutoff = min(end_of_day.timestamp(), now.timestamp())
    seasons = stat_seasons()
    for limit in (30, 120, 100_000):
        for season in seasons:
            candidates = [
                item for item in stat_posts(season, per_pattern=limit)
                if item["id"] not in used and item["occurredAt"] < cutoff
            ]
            candidates.sort(key=lambda item: item["id"].partition(":")[0] == last_pattern)
            for item in candidates:
                try:
                    return PublishedStat.objects.get_or_create(
                        publication_date=day,
                        defaults={
                            "stat_id": item["id"],
                            "season": item["season"],
                            "topic": item["topic"],
                            "snapshot": item,
                        },
                    )
                except IntegrityError:
                    # The date is guarded by get_or_create. A different date may have claimed this stat.
                    if not PublishedStat.objects.filter(stat_id=item["id"]).exists():
                        raise
                    used.add(item["id"])
    return None, False
