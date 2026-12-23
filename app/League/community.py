import hashlib
import json

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.forms import UserCreationForm
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from .models import PlayerStatUpdate, PublishedStat, StatComment, TrackedPlayer
from .player_tracking import GRAPH_ERRORS, read_player_snapshots, tracking_key


def error(message, status=400):
    return JsonResponse({"error": message}, status=status)


def payload(request):
    try:
        body = json.loads(request.body)
    except (ValueError, UnicodeError):
        return {}
    return body if isinstance(body, dict) else {}


def text_field(body, key, *, trim=True):
    value = body.get(key)
    if not isinstance(value, str) or "\x00" in value:
        return ""
    return value.strip() if trim else value


def session_response(request, status=200):
    user = {"username": request.user.get_username()} if request.user.is_authenticated else None
    return JsonResponse({"user": user}, status=status)


@never_cache
@ensure_csrf_cookie
@require_GET
def account(request):
    return session_response(request)


@never_cache
@require_POST
def create_account(request):
    body = payload(request)
    username = text_field(body, "username")
    password = text_field(body, "password", trim=False)
    confirmation = text_field(body, "password_confirmation", trim=False)
    if max(len(password), len(confirmation)) > 256:
        return error("Use a password with at most 256 characters.")
    form = UserCreationForm({"username": username, "password1": password, "password2": confirmation})
    if not form.is_valid():
        return error(" ".join(str(message) for messages in form.errors.values() for message in messages))
    try:
        with transaction.atomic():
            user = form.save()
    except IntegrityError:
        return error("That username is already in use.", 409)
    login(request, user)
    return session_response(request, status=201)


@never_cache
@require_POST
def sign_in(request):
    body = payload(request)
    username = text_field(body, "username")
    password = text_field(body, "password", trim=False)
    if not (0 < len(username) <= 150 and 0 < len(password) <= 256):
        return error("Enter your username and password.")

    username = get_user_model().normalize_username(username)
    key = "account-login:" + hashlib.sha256(username.casefold().encode()).hexdigest()
    cache.add(key, 0, timeout=300)
    try:
        attempts = cache.incr(key)
    except ValueError:
        attempts = 1
        cache.add(key, attempts, timeout=300)
    if attempts > 10:
        return error("Too many sign-in attempts. Try again in a few minutes.", 429)

    user = authenticate(request, username=username, password=password)
    if user is None:
        return error("The username or password is incorrect.", 401)
    cache.delete(key)
    login(request, user)
    return session_response(request)


@never_cache
@require_POST
def sign_out(request):
    logout(request)
    return session_response(request)


def comment_data(comment):
    return {
        "id": comment.id,
        "author": comment.author.get_username(),
        "body": comment.body,
        "created_at": comment.created_at,
    }


@never_cache
@require_http_methods(["GET", "POST"])
def comments(request, stat_id):
    stat = PublishedStat.objects.filter(stat_id=stat_id).only("id").first()
    if stat is None:
        return error("This stat post was not found.", 404)

    if request.method == "POST":
        if not request.user.is_authenticated:
            return error("Sign in to post a comment.", 401)
        body = text_field(payload(request), "body")
        if not 1 <= len(body) <= 500:
            return error("Write a comment between 1 and 500 characters.")
        comment = StatComment.objects.create(stat=stat, author=request.user, body=body)
        return JsonResponse({"comment": comment_data(comment)}, status=201)

    queryset = stat.comments.select_related("author").order_by("-id")
    before = request.GET.get("before")
    if before is not None:
        if not before.isascii() or not before.isdecimal() or len(before) > 18:
            return error("Invalid comment cursor.")
        queryset = queryset.filter(id__lt=int(before))
    page = list(queryset[:21])
    return JsonResponse({
        "comments": [comment_data(comment) for comment in page[:20]],
        "next": page[19].id if len(page) > 20 else None,
    })


@never_cache
@require_GET
def tracking(request):
    if not request.user.is_authenticated:
        return error("Sign in to track players.", 401)
    watches = TrackedPlayer.objects.filter(user=request.user).order_by("name", "id")
    updates = PlayerStatUpdate.objects.filter(user=request.user)
    return JsonResponse({
        "players": list(watches.values("player_key", "player_id", "name")),
        "updates": list(updates.order_by("-id").values("id", "player_id", "name", "created_at", "read")[:30]),
        "unread": updates.filter(read=False).count(),
    })


@never_cache
@require_POST
def set_tracking(request):
    if not request.user.is_authenticated:
        return error("Sign in to track players.", 401)
    body = payload(request)
    player_id = text_field(body, "player_id")
    enabled = body.get("enabled")
    if not 0 < len(player_id) <= 160 or type(enabled) is not bool:
        return error("Choose a player and a tracking action.")

    key = tracking_key(player_id)
    watches = TrackedPlayer.objects.filter(user=request.user)
    if not enabled:
        watches.filter(player_key=key).delete()
        return JsonResponse({"tracked": False})
    if watches.filter(player_key=key).exists():
        return JsonResponse({"tracked": True})

    try:
        snapshot = read_player_snapshots([key], required_player_id=player_id).get(key)
    except GRAPH_ERRORS:
        return error("Player stats are temporarily unavailable. Try again shortly.", 503)
    if snapshot is None:
        return error("Player not found.", 404)

    with transaction.atomic():
        get_user_model().objects.select_for_update().only("id").get(pk=request.user.pk)
        if watches.filter(player_key=key).exists():
            return JsonResponse({"tracked": True})
        if watches.count() >= 25:
            return error("You can track up to 25 players.", 409)
        watches.create(user=request.user, player_key=key, **snapshot)
    return JsonResponse({"tracked": True}, status=201)


@never_cache
@require_POST
def read_updates(request):
    if not request.user.is_authenticated:
        return error("Sign in to view player updates.", 401)
    through = payload(request).get("through")
    if type(through) is not int or not 0 < through < 2**63:
        return error("Invalid update ID.")
    PlayerStatUpdate.objects.filter(user=request.user, id__lte=through, read=False).update(read=True)
    return JsonResponse({"read": True})
