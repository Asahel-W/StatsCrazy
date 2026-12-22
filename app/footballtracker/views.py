from django.conf import settings
from django.db import DatabaseError
from django.http import FileResponse, JsonResponse
from django.views.decorators.http import require_safe
from neo4j.exceptions import DriverError, Neo4jError
from neomodel import db

from League.models import PublishedStat


@require_safe
def frontend(request):
    response = FileResponse((settings.FRONTEND_DIST / "index.html").open("rb"))
    response.headers["Cache-Control"] = "no-cache"
    return response


@require_safe
def live(request):
    return JsonResponse({"status": "ok"})


@require_safe
def ready(request):
    checks = {}
    try:
        PublishedStat.objects.exists()
        checks["postgres"] = True
    except DatabaseError:
        checks["postgres"] = False
    try:
        db.cypher_query("RETURN 1")
        checks["neo4j"] = True
    except (DriverError, Neo4jError):
        checks["neo4j"] = False

    healthy = all(checks.values())
    return JsonResponse(
        {"status": "ok" if healthy else "unavailable", **checks},
        status=200 if healthy else 503,
        headers={"Cache-Control": "no-store"},
    )
