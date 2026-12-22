import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


RULES_FILE = Path(__file__).parent / "data" / "parse_game_description_rules.txt"
TEXT = {"type": "string"}
NUMBER = {"type": "integer"}
NAMES = {"type": "array", "items": TEXT}

DESCRIPTION_SCHEMA = {
    "type": "object",
    "properties": {
        "event_type": TEXT,
        "actors": {
            "type": "object",
            "properties": {
                **dict.fromkeys(
                    ("kicker", "returner", "rusher", "passer", "receiver", "target",
                     "sacked_player", "sacker", "interceptor", "punter", "long_snapper", "fumble_forcer"),
                    TEXT,
                ),
                **dict.fromkeys(("tacklers", "sackers", "defenders"), NAMES),
            },
            "additionalProperties": False,
        },
        "details": {
            "type": "object",
            "properties": {
                **dict.fromkeys(("kick_yards", "return_yards", "yards_gained", "punt_yards", "points"), NUMBER),
                **dict.fromkeys(
                    ("kick_from", "kick_to", "return_to", "direction", "end_position",
                     "pass_direction", "sack_position", "destination", "interception_at", "punt_to"),
                    TEXT,
                ),
                "touchback": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "penalties": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "player": TEXT,
                    "team": TEXT,
                    "type": TEXT,
                    "yards": NUMBER,
                    "enforced_at": TEXT,
                    "status": TEXT,
                },
                "required": ["type"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["event_type", "actors", "details", "penalties"],
    "additionalProperties": False,
}


def parse_description(new_description):
    prompt = RULES_FILE.read_text(encoding="utf-8").rstrip() + "\n" + new_description
    host = (os.getenv("OLLAMA_HOST") or "ollama").strip().rstrip("/")
    try:
        if "://" not in host:
            server = urlsplit(f"http://{host}")
            host = f"http://{server.netloc}" if server.port else f"http://{server.netloc}:11434"
        server = urlsplit(host)
        if server.scheme not in {"http", "https"} or not server.hostname:
            raise ValueError("Expected an Ollama hostname or HTTP URL.")
    except ValueError as error:
        raise RuntimeError("Invalid OLLAMA_HOST for the play parser.") from error
    request = Request(
        f"{host}/api/chat",
        data=json.dumps({
            "model": "qwen3:1.7b",
            "stream": False,
            "think": False,
            "format": DESCRIPTION_SCHEMA,
            "messages": [{"role": "user", "content": prompt}],
            "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 500},
        }).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=180) as response:
        return json.load(response)["message"]["content"]
