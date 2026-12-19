"""Versioned annual reports with explicit share keys or time-limited invitations."""

import gzip
import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

YEAR = 2026
WEB_PATH = f"/{YEAR}-report"
LIFETIME = 86400
PREFIX = "hok:annual:2026:"
DIGEST = r"[0-9a-f]{64}"
TICKET = re.compile(rf"({DIGEST})(?:\.([0-9]{{1,3}}))?")
SHARE_KEY = re.compile("[a-z][a-z0-9_]{0,31}")
ASSET = re.compile(rf"({DIGEST})\.(webp|woff2|png|jpeg|lz4|mp3|mp4)")
MEDIA = {
    "woff2": "font/woff2",
    "webp": "image/webp",
    "png": "image/png",
    "jpeg": "image/jpeg",
    "lz4": "application/octet-stream",
    "mp3": "audio/mpeg",
    "mp4": "video/mp4",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def share_url(origin, key):
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+", origin) or not SHARE_KEY.fullmatch(
        key
    ):
        raise ValueError("Invalid annual report URL")
    return f"{origin}{WEB_PATH}/?key={key}"


def role_id(person):
    return digest(f"{person['user_id']}:{person['role_id']}".encode())


def annual_grant(key, person):
    """Bind an explicit, private release entry to one role and its current flags."""
    scope = [
        YEAR,
        key,
        role_id(person),
        person["nickname"],
        person["ai_chat"],
        person["personal_report"],
    ]
    return digest(json.dumps(scope, ensure_ascii=False, separators=(",", ":")).encode())


def check_access(key, person, grant=""):
    if grant:
        if grant != annual_grant(key, person):
            raise PermissionError("Expired annual grant")
    elif not (person["ai_chat"] and person["personal_report"]):
        raise PermissionError("Profile unavailable")


def roster_hash(players):
    # Even disabled roles disambiguate partial identifiers in the game database.
    items = sorted(
        (k, role_id(v), v["nickname"] if v["ai_chat"] else None)
        for k, v in players.items()
    )
    return digest(json.dumps(items, ensure_ascii=False, separators=(",", ":")).encode())


def revision(file):
    stat = file.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns


@dataclass(frozen=True)
class Role:
    tag: str
    name: str
    player_key: str
    sha256: str
    hero: str
    line: str
    binding: str
    public_key: str = ""
    game_name: str = ""
    annual_grant: str = ""


@dataclass(frozen=True)
class Bundle:
    root: Path
    version: str
    roster: str
    profiles: dict

    def role(self, players, key):
        person = players[key]
        tag = role_id(person)
        if tag not in self.profiles:
            raise PermissionError("Profile unavailable")
        item = self.profiles[tag]
        grant = item.get("annualGrant", "")
        check_access(key, person, grant)
        public_key = item.get("publicKey", "")
        if public_key and public_key != key:
            raise PermissionError("Wrong report key")
        binding = digest(f"{self.version}:{tag}:{person['qq_id']}".encode())
        return Role(
            tag,
            person["nickname"],
            key,
            item["sha256"],
            item["quote"]["hero"],
            item["quote"]["line"],
            binding,
            public_key,
            item.get("gameName", ""),
            grant,
        )

    def public_role(self, players, key):
        if not SHARE_KEY.fullmatch(key) or key not in players:
            raise PermissionError("Unknown report")
        role = self.role(players, key)
        if role.public_key != key:
            raise PermissionError("Report is not shared")
        return role

    def for_sender(self, players, sender):
        return [
            self.role(players, k)
            for k, v in players.items()
            if sender
            and v.get("qq_id")
            and str(v["qq_id"]) == str(sender)
            and v["personal_report"]
            and v["ai_chat"]
            and role_id(v) in self.profiles
        ]

    def _page(self, role, compressed):
        path = self.root / "pages" / (role.tag + ".html")
        return _content(path, revision(path), role, compressed)

    def content(self, role, compressed=False):
        return self._page(role, compressed)[0]

    def battle_duration(self, role, minute):
        """Use only a unique start time from this signed-off report, never a client ID."""
        return self._page(role, False)[1][minute]

    def battle_times(self, role):
        """A fresh index of the exact games offered by the published report."""
        return self._page(role, False)[1].copy()

    def qq_paused(self):
        # An explicit pause overrides the release flag, including during a rollout.
        return (self.root / "qq-paused").is_file()

    def qq_ready(self):
        if self.qq_paused():
            return False
        flag = self.root / "qq-ready"
        return (
            flag.is_file() and flag.read_text(encoding="ascii").strip() == self.version
        )


def bundle(data_root, players):
    file = Path(data_root) / "annual" / str(YEAR) / "manifest.json"
    release = _bundle(file, revision(file))
    if release.roster != roster_hash(players):
        raise PermissionError("Roster changed")
    return release


@lru_cache(maxsize=2)
def _bundle(file, stamp):
    raw = file.read_bytes()
    data = json.loads(raw)
    if (
        data.get("enabled") is not True
        or data.get("year") != YEAR
        or data.get("version") != 1
        or not re.fullmatch(DIGEST, data["roster"])
        or not data["profiles"]
    ):
        raise PermissionError("Inactive campaign")
    published = set()
    for tag, item in data["profiles"].items():
        if "annualGrant" in item and (
            not isinstance(item["annualGrant"], str)
            or not re.fullmatch(DIGEST, item["annualGrant"])
        ):
            raise ValueError("Malformed annual grant")
        if "publicKey" in item:
            slug = item["publicKey"]
            if not SHARE_KEY.fullmatch(slug) or slug in published:
                raise ValueError("Invalid or duplicate share key")
            published.add(slug)
        if not re.fullmatch(DIGEST, tag) or not re.fullmatch(DIGEST, item["sha256"]):
            raise ValueError("Malformed profile")
        for field, maximum in (("line", 100), ("hero", 30)):
            value = item["quote"][field]
            if (
                not isinstance(value, str)
                or not 0 < len(value.strip()) <= maximum
                or re.search(r"[\x00-\x1f\[\]<>]|://", value)
            ):
                raise ValueError("Malformed quote")
    return Bundle(file.parent, digest(raw), data["roster"], data["profiles"])


@lru_cache(maxsize=6)
def _content(file, stamp, role, compressed):
    if file.is_symlink() or file.stat().st_size > 5_000_000:
        raise ValueError("Unexpected page")
    page = file.read_bytes()
    if digest(page) != role.sha256:
        raise PermissionError("Page changed")
    report = json.loads(
        page.split(b'<script type="application/json" id="data">', 1)[1].split(
            b"</script>", 1
        )[0]
    )
    if role.game_name and report.get("gameName") != role.game_name:
        raise PermissionError("Wrong game name")
    if report["name"] != role.name or report["quote"] != {
        "hero": role.hero,
        "line": role.line,
    }:
        raise PermissionError("Wrong page")
    durations = {}
    for game in report.get("battles", {}).get("games", ()):
        minute = game[0]
        if minute in durations:
            raise ValueError("Ambiguous annual match")
        durations[minute] = int(game[2])
    body = gzip.compress(page, compresslevel=4, mtime=0) if compressed else page
    return body, durations


def issue(store, roles, *, ttl=LIFETIME):
    """Keep the raw bearer in the target link only. All roles must be authorized by caller."""
    if not roles or not 0 < ttl <= LIFETIME:
        raise ValueError("No valid invitation")
    key = secrets.token_hex(32)
    payload = json.dumps(
        {"until": int(time.time()) + ttl, "roles": [[r.tag, r.binding] for r in roles]}
    )
    if not store.set(
        PREFIX + "ticket:" + digest(key.encode()), payload, ex=ttl, nx=True
    ):
        raise RuntimeError("Invitation unavailable")
    return key


@dataclass(frozen=True)
class Access:
    owner: str
    until: int
    choices: tuple
    role: Role | None


def resolve(store, release, players, ticket):
    match = TICKET.fullmatch(ticket)
    if not match:
        raise PermissionError("Bad ticket")
    token, choice = match.groups()
    signature = digest(token.encode())
    raw = store.get(PREFIX + "ticket:" + signature)
    if not raw:
        raise PermissionError("Expired")
    data = json.loads(raw)
    if data["until"] <= time.time():
        raise PermissionError("Expired")
    keys = {role_id(v): k for k, v in players.items()}
    roles = []
    for tag, binding in data["roles"]:
        role = release.role(players, keys[tag])
        if not secrets.compare_digest(role.binding, binding):
            raise PermissionError("Binding changed")
        roles.append(role)
    if not roles or (choice is not None and int(choice) >= len(roles)):
        raise PermissionError("No role")
    role = roles[int(choice or 0)] if len(roles) == 1 or choice is not None else None
    return Access(
        signature + ":" + (role.tag if role else ""), data["until"], tuple(roles), role
    )


def allow_query(store, role):
    # Shared across all links issued to this role, with an expiry even after a crash.
    key = PREFIX + f"rate:{role.tag}:{int(time.time()) // 60}"
    with store.pipeline(transaction=True) as pipe:
        count, _ = pipe.incr(key).expire(key, 120).execute()
    return count <= 18


def enqueue_frame(store, queue, role, image):
    """Leave only a short-lived, single-use image reference in the Web share queue."""
    token = secrets.token_hex(16)
    job = {"annual_frame": token, "role": role.player_key, "binding": role.binding}
    with store.pipeline(transaction=True) as pipe:
        pipe.set(PREFIX + "frame:" + token, image, ex=60)
        pipe.lpush(queue, json.dumps(job))
        pipe.execute()


def take_frame(store, job, data_root, players):
    """Discard expired or superseded frames without replaying a QQ delivery."""
    token = job.get("annual_frame")
    if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{32}", token):
        return None
    key = PREFIX + "frame:" + token
    with store.pipeline(transaction=True) as pipe:
        image, _ = pipe.get(key).delete(key).execute()
    if not image:
        return None
    try:
        release = bundle(data_root, players)
        role = release.role(players, job["role"])
        if release.qq_ready() and role.binding == job.get("binding") and role.game_name:
            return role.game_name, image
    except (KeyError, OSError, ValueError, TypeError):
        pass
    return None


def save_projection(release, role, values):
    """Cache only the sanitized projection. This directory must never be served."""
    import os
    from tempfile import NamedTemporaryFile

    directory = release.root / "views"
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    dest = directory / (role.tag + ".json.gz")
    envelope = {"scope": role.binding, "saved": int(time.time()), "projection": values}
    data = json.dumps(
        envelope, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()
    with NamedTemporaryFile(dir=directory, delete=False) as f:
        try:
            f.write(gzip.compress(data, compresslevel=2, mtime=0))
            f.flush()
            os.replace(f.name, dest)
        finally:
            Path(f.name).unlink(missing_ok=True)


def load_projection(release, role):
    file = release.root / "views" / (role.tag + ".json.gz")
    if file.is_symlink() or not file.is_file():
        return None
    with gzip.open(file, "rb") as f:
        raw = f.read(40_000_001)
    if len(raw) > 40_000_000:
        raise ValueError("Saved projection too large")
    data = json.loads(raw)
    if data["scope"] != role.binding:
        return None
    return data["projection"], time.time() - int(data["saved"])
