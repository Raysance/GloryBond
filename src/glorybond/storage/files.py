
from glorybond.common import *
import threading
from contextlib import contextmanager

_history_locks = {kind: [threading.Lock() for _ in range(64)] for kind in ("player", "day")}


@contextmanager
def history_update_lock(kind, identity):
    """Serialize only conflicting collections/exports across threads and Bot/Web processes."""
    import fcntl
    import hashlib
    from pathlib import Path

    slot = int(hashlib.sha256(str(identity).encode()).hexdigest()[:8], 16) % 64
    root = Path(data_root) / "history" / ".locks"
    root.mkdir(parents=True, exist_ok=True)
    with _history_locks[kind][slot], (root / f"{kind}-{slot}.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

_bili_video_download_slots = threading.BoundedSemaphore(2)
_bili_video_cache_locks = [threading.Lock() for _ in range(32)]


def cached_bili_video(reference, *, max_size_mb=90, timeout_seconds=180,
                      max_height=480, target_size_mb_per_5min=10, max_output_size_mb=50):
    """Own video files in private storage; publish only complete worker output."""
    import hashlib
    from pathlib import Path
    import tempfile
    import shutil
    from glorybond.integrations.api import BiliVideoError, download_bili_video
    from glorybond.time import current_epoch_seconds

    root = Path(data_root) / "bili_videos"
    root.mkdir(parents=True, exist_ok=True, mode=0o750)
    profile = f"{reference}\ncompressed-v3:{max_height}:{target_size_mb_per_5min}:{max_output_size_mb}"
    output_limit = min(max_size_mb * 1024 * 1024, max_output_size_mb * 1_000_000)
    digest = hashlib.sha256(profile.encode()).hexdigest()
    destination = root / (digest + ".mp4")
    metadata_path = destination.with_suffix(".json")
    size_path = root / (digest + f".size-{max_size_mb}.json")
    lock = _bili_video_cache_locks[int(digest[:8], 16) % len(_bili_video_cache_locks)]
    if not lock.acquire(timeout=30):
        raise BiliVideoError("busy")
    try:
        now = current_epoch_seconds()
        if destination.is_file() and not destination.is_symlink():
            stat = destination.stat()
            if (now - stat.st_mtime < 86400 and 0 < stat.st_size <= output_limit
                    and _read_bili_metadata(metadata_path) is not None):
                destination.touch()
                metadata_path.touch()
                return destination.resolve()
        # Fixed expiry: repeated shares/queue retries must not download a known
        # oversized video again. A different limit has a different cache key.
        try:
            if (not size_path.is_symlink() and now - size_path.stat().st_mtime < 86400
                    and size_path.stat().st_size < 128
                    and json.loads(size_path.read_text(encoding="utf-8")) == {"code": "size"}):
                raise BiliVideoError("size")
        except (OSError, ValueError, UnicodeError):
            pass
        if not _bili_video_download_slots.acquire(blocking=False):
            raise BiliVideoError("busy")
        try:
            for path in root.iterdir():
                if path.is_symlink():
                    continue
                try:
                    if now - path.stat().st_mtime >= 86400:
                        if path.is_file() and path.suffix in {".mp4", ".json"}:
                            path.unlink(missing_ok=True)
                        elif path.is_dir() and path.name.startswith(".download-"):
                            shutil.rmtree(path)
                except FileNotFoundError:
                    pass
            # Keep media accumulation bounded, without evicting fresh queued files.
            used = sum(path.stat().st_size for path in root.glob("*.mp4") if path.is_file())
            if used + max_size_mb * 1024 * 1024 > 1024 ** 3:
                raise BiliVideoError("busy")
            with tempfile.TemporaryDirectory(prefix=".download-", dir=root) as temporary:
                try:
                    source = download_bili_video(reference, temporary, max_size_mb=max_size_mb,
                                                 timeout_seconds=timeout_seconds, max_height=max_height,
                                                 target_size_mb_per_5min=target_size_mb_per_5min,
                                                 max_output_size_mb=max_output_size_mb)
                except BiliVideoError as error:
                    if error.code == "size":
                        marker = Path(temporary) / "oversize.json"
                        marker.write_text(json.dumps({"code": "size"}), encoding="utf-8")
                        marker.replace(size_path)
                    raise
                source_metadata = Path(temporary) / "metadata.json"
                if _read_bili_metadata(source_metadata) is None:
                    raise BiliVideoError("unavailable")
                source_metadata.replace(metadata_path)
                source.replace(destination)
            return destination.resolve()
        finally:
            _bili_video_download_slots.release()
    finally:
        lock.release()


def _read_bili_metadata(path):
    from pathlib import Path
    path = Path(path)
    try:
        if path.is_symlink() or path.stat().st_size > 8192:
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            return None
        if not all(isinstance(value.get(key), str) for key in ("title", "author", "part")):
            return None
        if not all(type(value.get(key)) is int and value[key] >= 0
                   for key in ("published_at", "duration", "page", "page_count")):
            return None
        return {key: value[key] for key in ("title", "author", "published_at", "duration", "page", "page_count", "part")}
    except (OSError, ValueError, UnicodeError):
        return None


def read_bili_video_metadata(path):
    from pathlib import Path
    from glorybond.integrations.api import BiliVideoError
    path = Path(path)
    if path.parent.resolve() != (Path(data_root) / "bili_videos").resolve():
        raise BiliVideoError("invalid")
    value = _read_bili_metadata(path.with_suffix(".json"))
    if value is None:
        raise BiliVideoError("unavailable")
    return value


def read_deployed_commit():
    """Read the running checkout's HEAD, independently of the process directory."""
    import subprocess
    from datetime import datetime
    from pathlib import Path

    try:
        result = subprocess.run(
            ["git", "log", "-1", "--format=%H%x00%cI%x00%B", "HEAD"],
            cwd=Path(__file__).resolve().parents[3],
            stdin=subprocess.DEVNULL, capture_output=True,
            encoding="utf-8", errors="replace", timeout=2, check=True,
        )
        commit_hash, committed_at, message = result.stdout.strip().split("\x00", 2)
        if (re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit_hash) and message.strip()
                and datetime.fromisoformat(committed_at).utcoffset() is not None):
            return {"hash": commit_hash, "committed_at": committed_at, "message": message.strip()}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def service_health_systemd(units, timeout=4):
    """Read only explicitly configured Bot dependency units, without a shell."""
    import re
    import subprocess
    import shutil

    from glorybond.time import monotonic_seconds

    units = list(dict.fromkeys(units))
    if any(not re.fullmatch(r"[A-Za-z0-9_.@:-]+\.(?:service|timer|target|socket)", unit) for unit in units):
        raise ValueError("ServiceHealth systemd unit 配置非法")
    if not shutil.which("systemctl"):
        return [(unit, "skip", "当前主机不支持 systemd") for unit in units]
    started = monotonic_seconds()
    if not units:
        return []
    result = subprocess.run(
        ["systemctl", "show", "--no-pager", "--property=Id,Names,LoadState,ActiveState,SubState", "--", *units],
        capture_output=True, text=True, timeout=max(0.1, timeout - (monotonic_seconds() - started)), check=False,
    )
    states = {}
    for block in result.stdout.split("\n\n"):
        values = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if values.get("Id"):
            states[values["Id"]] = values
            for alias in values.get("Names", "").split():
                states[alias] = values
    reports = []
    for unit in units:
        state = states.get(unit, {})
        active, sub = state.get("ActiveState"), state.get("SubState")
        if state.get("LoadState") == "not-found":
            status, detail = "warn", "未安装此 unit；请核对本机配置"
        elif active == "active":
            status, detail = "ok", f"active/{sub}（进程状态）"
        elif active in {"failed", "inactive"}:
            status, detail = "error", f"{active}/{sub}"
        else:
            status, detail = "warn", "systemd 无法读取或正在切换状态"
        reports.append((unit, status, detail))
    return reports


def _automation_media_store():
    from pathlib import Path
    from glorybond.agent.image_inputs import ImageLimits, ImageStore
    return ImageStore(Path(data_root) / "automation_media", ImageLimits(**confs.get("QQAgent", {}).get("images", {})))


def store_automation_media(raw):
    """Keep the original validated bytes, including animation, outside public artifacts."""
    store = _automation_media_store()
    store.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    saved = store.save(raw)
    for suffix in (".image", ".json"):
        store._path(saved["id"], suffix).chmod(0o600)
    return {"kind": "image", "id": saved["id"], "animated": saved.get("frames", 1) > 1}


def automation_media_uri(identifier):
    """Validate an owned private asset and return a local URI only to the QQ sender."""
    store = _automation_media_store()
    store.load(identifier)
    path = store._path(identifier, ".image").resolve(strict=True)
    if not path.is_relative_to(store.directory.resolve()):
        raise ValueError("无效规则图片路径")
    return path.as_uri()


def load_agent_artifact_image(identifier):
    """Read an already validated, locally stored agent PNG by opaque ID."""
    import re
    from pathlib import Path
    from PIL import Image
    if not re.fullmatch(r"[a-f0-9]{32}", identifier):
        raise ValueError("Invalid agent artifact")
    path = Path(temp_path) / ("chat_plot_" + identifier + ".png")
    if path.stat().st_size > 32 * 1024**2:
        raise ValueError("Agent artifact exceeds image size limit")
    with Image.open(path) as image:
        if image.format != "PNG" or image.width * image.height > 16_000_000:
            raise ValueError("Unsupported agent output image")
        image.load()
        width, height = image.size
    return {"raw": path.read_bytes(), "width": width, "height": height}


def store_business_agent_image(path, identifier):
    """Snapshot a trusted business renderer image into the agent output layout."""
    from pathlib import Path

    source = Path(path).resolve(strict=True)
    directory = Path(temp_path).resolve()
    if not source.is_relative_to(directory) or not source.is_file():
        raise ValueError("业务图片必须来自现有产物目录")
    if source.stat().st_size > 32 * 1024**2:
        raise ValueError("业务图片超过大小上限")
    return store_agent_artifact(identifier, source.read_bytes())


def store_agent_artifact(identifier, raw):
    """Save validated agent output as a trace-compatible PNG in file_transfer."""
    import io
    import re
    from pathlib import Path
    from PIL import Image

    if not re.fullmatch(r"[a-f0-9]{32}", identifier) or len(raw) > 32 * 1024**2:
        raise ValueError("Invalid agent artifact")
    with Image.open(io.BytesIO(raw)) as source:
        if source.format not in {"PNG", "JPEG", "WEBP"} or source.width * source.height > 16_000_000:
            raise ValueError("Unsupported agent output image")
        source.load()
        image = source.convert("RGBA" if "A" in source.getbands() else "RGB")
        directory = Path(temp_path)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / ("chat_plot_" + identifier + ".png")
        image.save(path, "PNG")
        return {"artifact_id": identifier, "path": str(path), "width": image.width, "height": image.height}
from glorybond.config.settings import *
from glorybond import runtime as dmc
import shutil
import os
import io
import hashlib
import requests

def readera(filepath):
    try:
        with open(filepath, 'r', encoding='utf-8') as file:
            data = file.read()
        return str(data)
    except FileNotFoundError:
        return ""
def writera(filepath,data):
    try:
        with open(filepath, 'w', encoding='utf-8') as file:
            file.write(data)
        return None
    except Exception as e:
        return None

def readerl(filepath):
    try:
        with open(filepath, 'r', encoding='utf-8') as file:
            data = json.load(file)
        return data
    except FileNotFoundError:
        return []
    except json.JSONDecodeError:
        return []


def read_history_date(target_date):
    """Read one daily history payload from PostgreSQL, with JSON archive fallback."""
    try:
        from glorybond.storage.database import read_history_date as read_history_date_from_db

        database_payload = read_history_date_from_db(target_date)
        if database_payload:
            return database_payload
    except Exception as exc:
        log_message(f"POSTGRES_HISTORY_READ_FALLBACK: date={target_date} error={repr(exc)}", logging.WARNING)
    return readerl(os.path.join(data_root, "history", f"{target_date}.json"))


def list_history_archive_dates_descending():
    """List only daily JSON history archives, without consulting PostgreSQL."""
    history_dir = os.path.join(data_root, "history")
    if not os.path.isdir(history_dir):
        return []
    dates = []
    for filename in os.listdir(history_dir):
        match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\.json", filename)
        if match and os.path.isfile(os.path.join(history_dir, filename)):
            dates.append(match.group(1))
    return sorted(dates, reverse=True)


def read_history_archive_date(target_date):
    """Read one emergency daily JSON archive without a database lookup."""
    return readerl(os.path.join(data_root, "history", f"{target_date}.json"))


def daily_history_path(target_date):
    return os.path.join(data_root, "history", f"{target_date}.json")


def _shared_camp_user(userid):
    return sum(str(value) == str(userid) for value in userlist.values()) > 1


def personal_history_path(target_date, userid, roleid=None):
    suffix = f"-{roleid}" if roleid and _shared_camp_user(userid) else ""
    return os.path.join(
        data_root,
        "history",
        "personal",
        str(target_date),
        f"{userid}{suffix}.json",
    )


def battle_detail_path(gameseq):
    return os.path.join(data_root, "history", "battles", f"{gameseq}.json")


def read_honor_districts():
    """Read the honor-rank district tree through the project's IO boundary."""
    return readerl(os.path.join(data_root, "honor", "districts.json"))


def read_emoji_reference():
    return readerl("emojiref.json")


def read_dynamic_variables():
    return dict(dynamic_variables)


def news_text_path(target_date):
    return os.path.join(data_root, "news", f"{target_date}.txt")


def hero_rank_archive_path(target_date):
    return os.path.join(data_root, "herorank", f"{target_date}.json")


def hero_tier_archive_path(target_date):
    return os.path.join(data_root, "herotier", f"{target_date}.json")


def list_history_dates_descending(start_date=None):
    """Return database history dates, with the JSON archive as fallback."""
    try:
        from glorybond.storage.database import list_history_dates_descending as list_history_dates_from_db

        database_dates = list_history_dates_from_db(start_date=start_date)
        if database_dates:
            return database_dates
    except Exception as exc:
        log_message(f"POSTGRES_HISTORY_DATES_FALLBACK: start={start_date} error={repr(exc)}", logging.WARNING)
    history_dir = os.path.join(data_root, "history")
    if not os.path.isdir(history_dir):
        return []
    dates = []
    for filename in os.listdir(history_dir):
        match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\.json", filename)
        if not match:
            continue
        history_date = match.group(1)
        if start_date and history_date < str(start_date):
            continue
        if os.path.isfile(os.path.join(history_dir, filename)):
            dates.append(history_date)
    return sorted(dates, reverse=True)


def read_latest_player_activity(player_names, *, before_epoch):
    """Read saved activity from PostgreSQL, falling back to daily JSON archives."""
    if not player_names:
        return {}
    try:
        from glorybond.storage.database import read_latest_player_activity as read_from_db

        records = read_from_db(player_names, before_epoch=before_epoch)
        if records:
            return records
    except Exception as exc:
        log_message(f"POSTGRES_ACTIVITY_READ_FALLBACK: error_type={type(exc).__name__}", logging.WARNING)
    requested = set(player_names)
    records = {}
    for date in list_history_archive_dates_descending():
        payload = read_history_archive_date(date)
        for player in payload if isinstance(payload, list) else []:
            if not isinstance(player, dict) or player.get("key") not in requested:
                continue
            row = records.setdefault(player["key"], {
                "nickname": player.get("nickname"), "visible": player.get("visible"),
                "snapshot_date": date, "last_game_epoch": None,
            })
            details = player.get("details")
            for detail in details if isinstance(details, list) else []:
                value = detail.get("GameTime_Timestamp") if isinstance(detail, dict) else None
                if isinstance(value, bool) or not str(value).isascii() or not str(value).isdigit():
                    continue
                timestamp = int(value)
                if 0 < timestamp <= before_epoch:
                    row["last_game_epoch"] = max(row["last_game_epoch"] or 0, timestamp)
    return records


def read_battle_detail(gameseq):
    """Read one battle detail from PostgreSQL, with JSON archive fallback."""
    try:
        from glorybond.storage.database import read_battle_detail as read_battle_detail_from_db

        database_payload = read_battle_detail_from_db(gameseq)
        if database_payload:
            return database_payload
    except Exception as exc:
        log_message(f"POSTGRES_BATTLE_READ_FALLBACK: GameSeq={gameseq} error={repr(exc)}", logging.WARNING)
    return readerl(os.path.join(data_root, "history", "battles", f"{gameseq}.json"))


def read_personal_history(target_date, userid, roleid, *, unique_daily_entry=False):
    """Use an unlabelled snapshot only if account or dated archive identifies one player."""
    allow_unassigned = unique_daily_entry or not _shared_camp_user(userid)
    try:
        from glorybond.storage.database import read_personal_snapshot

        database_payload = read_personal_snapshot(target_date, userid, roleid, allow_unassigned=allow_unassigned)
        if database_payload:
            return database_payload
    except Exception as exc:
        log_message(
            f"POSTGRES_PERSONAL_READ_FALLBACK: date={target_date} userid={userid} error={repr(exc)}",
            logging.WARNING,
        )
    return _personal_archive(target_date, userid, roleid, allow_unassigned=allow_unassigned)


def _personal_archive(target_date, userid, roleid, *, allow_unassigned=False):
    directory = os.path.join(data_root, "history", "personal", str(target_date))
    for filename in (f"{userid}-{roleid}.json", f"{userid}.json"):
        payload = readerl(os.path.join(directory, filename))
        if not isinstance(payload, dict):
            continue
        profile = payload.get("profile") or {}
        recorded = profile.get("targetRoleId")
        if str(recorded) == str(roleid) or (recorded is None and allow_unassigned):
            return payload
    return None


def read_latest_client_history(target_date, userid, roleid):
    """Recover the last saved client window without making a game request."""
    try:
        from glorybond.storage.database import read_latest_client_snapshot

        return read_latest_client_snapshot(target_date, userid, roleid)
    except Exception as exc:
        log_message(
            f"POSTGRES_CLIENT_HISTORY_FALLBACK: date={target_date} userid={userid} error={repr(exc)}",
            logging.WARNING,
        )
    directory = os.path.join(data_root, "history", "personal")
    if not os.path.isdir(directory):
        return None
    for date in sorted(os.listdir(directory), reverse=True):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) or date > str(target_date):
            continue
        payload = _personal_archive(date, userid, roleid)
        if not isinstance(payload, dict):
            continue
        profile = payload.get("profile") or {}
        if (str(profile.get("userId")) != str(userid)
                or str(profile.get("targetRoleId")) != str(roleid)):
            continue
        if any(row.get("clientOnly") for row in (payload.get("btlist") or {}).get("list", [])
               if isinstance(row, dict)):
            return payload
    return None


def iter_client_battle_snapshots(*, start_date=None, end_date=None):
    from glorybond.storage.database import iter_client_battle_snapshots as read_snapshots

    yield from read_snapshots(start_date=start_date, end_date=end_date)


def iter_cached_client_battle_snapshots():
    """Read legacy single-player web artifacts that have not reached personal snapshots."""
    cache_dir = os.path.dirname(web_history_json_path("probe"))
    for path in get_file_list(cache_dir, end_with=".json"):
        payload = readerl(path)
        if not isinstance(payload, dict) or not isinstance(payload.get("btlist"), dict):
            continue
        if not any(row.get("clientOnly") and isinstance(row.get("clientMatch"), dict)
                   for row in payload["btlist"].get("list", []) if isinstance(row, dict)):
            continue
        profile = payload.get("profile") or {}
        roles = profile.get("roleList") or []
        roleid = profile.get("targetRoleId")
        if roleid is None and len(roles) == 1:
            roleid = roles[0].get("roleId")
        yield {"target_role_id": roleid, "user_id": profile.get("userId"), "payload": payload}


def read_hero_tier(target_date):
    """Read one hero-tier snapshot from PostgreSQL, with JSON archive fallback."""
    try:
        from glorybond.storage.database import read_hero_tier_date

        database_payload = read_hero_tier_date(target_date)
        if database_payload:
            return database_payload
    except Exception as exc:
        log_message(f"POSTGRES_HERO_TIER_READ_FALLBACK: date={target_date} error={repr(exc)}", logging.WARNING)
    return readerl(os.path.join(data_root, "herotier", f"{target_date}.json"))


def read_hero_rank(target_date):
    """Read one hero-rank snapshot from PostgreSQL, with emergency JSON fallback."""
    try:
        from glorybond.storage.database import read_hero_rank_date

        database_payload = read_hero_rank_date(target_date)
        if database_payload:
            return database_payload
    except Exception as exc:
        log_message(f"POSTGRES_HERO_RANK_READ_FALLBACK: date={target_date} error={repr(exc)}", logging.WARNING)
    return readerl(os.path.join(data_root, "herorank", f"{target_date}.json"))


def retry_hero_rank_archive(target_date, payload):
    """Retry a cached ranking's database write without changing its recovery file."""
    return _sync_postgres_archive(hero_rank_archive_path(target_date), payload)


def battle_detail_exists(gameseq):
    """Check PostgreSQL first and retain compatibility with the JSON archive."""
    try:
        from glorybond.storage.database import battle_detail_exists as battle_detail_exists_in_db

        if battle_detail_exists_in_db(gameseq):
            return True
    except Exception as exc:
        log_message(f"POSTGRES_BATTLE_EXISTS_FALLBACK: GameSeq={gameseq} error={repr(exc)}", logging.WARNING)
    return file_exist(os.path.join(data_root, "history", "battles", f"{gameseq}.json"))


def writerl(filepath,data):
    descriptor = classify_postgres_archive_path(filepath)
    if descriptor and descriptor["kind"] == "history":
        with history_update_lock("day", descriptor["date"]):
            data = _merge_history_players(read_history_date(descriptor["date"]) or [], data)
            return _write_json_archive(filepath, data, descriptor)
    return _write_json_archive(filepath, data, descriptor)


def _merge_history_players(previous, updates):
    """Keep absent players and reject older observations from overlapping batches."""
    merged = {str(row.get("key") or row.get("id")): row for row in previous if isinstance(row, dict)}
    for row in updates:
        key = str(row.get("key") or row.get("id"))
        old = merged.get(key, {})
        if row.get("collected_at", 0) >= old.get("collected_at", 0):
            merged[key] = row
    return list(merged.values())


def _write_json_archive(filepath, data, descriptor):
    if descriptor:
        sync_result = _sync_postgres_archive(filepath, data)
        if sync_result is not False and not postgres_archive_json:
            return None
    # Readers see either the old document or the complete replacement. Failed
    # serialization/write leaves the old document intact and reaches the caller.
    import tempfile
    parent_dir = os.path.dirname(os.path.abspath(str(filepath)))
    os.makedirs(parent_dir, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=parent_dir,
                                         prefix=".json-", delete=False) as file:
            temporary = file.name
            json.dump(data, file, ensure_ascii=False, indent=4)
            file.flush()
            os.fsync(file.fileno())
        mode = os.stat(filepath).st_mode & 0o777 if os.path.exists(filepath) else 0o640
        os.chmod(temporary, mode)
        os.replace(temporary, filepath)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def classify_postgres_archive_path(filepath):
    """Describe a managed JSON archive path without changing the source file."""
    absolute_path = os.path.abspath(str(filepath))
    try:
        data_relative_path = os.path.relpath(
            absolute_path,
            os.path.abspath(data_root),
        ).replace(os.sep, "/")
    except Exception:
        return None
    if data_relative_path == ".." or data_relative_path.startswith("../"):
        return None
    relative_path = f"data/{data_relative_path}"
    match = re.fullmatch(r"data/history/(\d{4}-\d{2}-\d{2})\.json", relative_path)
    if match:
        return {"kind": "history", "date": match.group(1), "source_path": relative_path}
    match = re.fullmatch(r"data/history/battles/(-?\d+)\.json", relative_path)
    if match:
        return {"kind": "battle", "game_seq": match.group(1), "source_path": relative_path}
    match = re.fullmatch(r"data/history/personal/(\d{4}-\d{2}-\d{2})/(\d+)(?:-\d+)?\.json", relative_path)
    if match:
        return {
            "kind": "personal",
            "date": match.group(1),
            "user_id": match.group(2),
            "source_path": relative_path,
        }
    match = re.fullmatch(r"data/history/power/(\d+)\.json", relative_path)
    if match:
        return {"kind": "power", "game_seq": match.group(1), "source_path": relative_path}
    match = re.fullmatch(r"data/herotier/(\d{4}-\d{2}-\d{2})\.json", relative_path)
    if match:
        return {"kind": "hero_tier", "date": match.group(1), "source_path": relative_path}
    match = re.fullmatch(r"data/herorank/(\d{4}-\d{2}-\d{2})\.json", relative_path)
    if match:
        return {"kind": "hero_rank", "date": match.group(1), "source_path": relative_path}
    return None


def _sync_postgres_archive(filepath, data):
    descriptor = classify_postgres_archive_path(filepath)
    if not descriptor:
        return None
    try:
        from glorybond.storage import database as zdb

        kind = descriptor["kind"]
        if kind == "history":
            return zdb.replace_history_date(descriptor["date"], data, descriptor["source_path"])
        if kind == "battle":
            return zdb.upsert_battle_detail(descriptor["game_seq"], data, descriptor["source_path"])
        if kind == "personal":
            return zdb.upsert_personal_snapshot(
                descriptor["date"], descriptor["user_id"], data, descriptor["source_path"]
            )
        if kind == "power":
            return zdb.upsert_battle_power(descriptor["game_seq"], data, descriptor["source_path"])
        if kind == "hero_tier":
            return zdb.replace_hero_tier_date(descriptor["date"], data, descriptor["source_path"])
        if kind == "hero_rank":
            return zdb.replace_hero_rank_date(descriptor["date"], data, descriptor["source_path"])
    except Exception as exc:
        log_message(
            f"POSTGRES_ARCHIVE_SYNC_ERROR: path={descriptor['source_path']} error={repr(exc)}",
            logging.ERROR,
        )
        return False
    return False


def list_postgres_archive_files(kinds=None):
    """List importable JSON archives through the project's IO boundary."""
    requested = set(kinds or ("history", "battle", "personal", "power", "hero_tier", "hero_rank"))
    roots = {
        "history": os.path.join(data_root, "history"),
        "battle": os.path.join(data_root, "history", "battles"),
        "personal": os.path.join(data_root, "history", "personal"),
        "power": os.path.join(data_root, "history", "power"),
        "hero_tier": os.path.join(data_root, "herotier"),
        "hero_rank": os.path.join(data_root, "herorank"),
    }
    entries = []
    for kind in requested:
        root = roots.get(kind)
        if not root or not os.path.isdir(root):
            continue
        if kind in {"history", "hero_tier", "hero_rank"}:
            candidates = [os.path.join(root, name) for name in os.listdir(root)]
        else:
            candidates = []
            for current_root, _, filenames in os.walk(root):
                candidates.extend(os.path.join(current_root, name) for name in filenames)
        for path in candidates:
            if not path.endswith(".json") or not os.path.isfile(path):
                continue
            descriptor = classify_postgres_archive_path(path)
            if descriptor and descriptor["kind"] == kind:
                entries.append((path, descriptor))
    return sorted(entries, key=lambda item: item[1]["source_path"])


def postgres_archive_metadata(filepath):
    stat_result = os.stat(filepath)
    return {"size": stat_result.st_size, "mtime_ns": stat_result.st_mtime_ns}

    
def copyfile(src_file,dst_file):
    shutil.copy(src_file,dst_file)
def file_exist(file_path):
    return os.path.exists(file_path)


def existing_absolute_path(file_path):
    """Return an absolute path only when the target file exists."""
    if not file_path or not os.path.exists(file_path):
        return None
    return os.path.abspath(file_path)


def hero_tier_image_path():
    """Return the output path regenerated for every tier query."""
    return os.path.join(temp_path, "temp_files", "hero_tier.png")


def battle_exhibit_image_path(gameseq=None):
    """Return the single-battle exhibit image path.

    A game sequence is used when available so concurrent battle requests do
    not overwrite the image that an earlier request is about to send.
    """
    filename = "exhibit.png" if gameseq is None else f"exhibit_{gameseq}.png"
    return os.path.join(temp_path, "temp_files", filename)


def battle_power_image_path():
    """Return the regenerated battle-power analysis image path."""
    return os.path.join(temp_path, "temp_files", "coplayer_analyses.png")


def battle_power_history_dir():
    return os.path.join(data_root, "history", "power")


def battle_power_history_path(gameseq):
    return os.path.join(battle_power_history_dir(), f"{gameseq}.json")


def battle_power_failed_dir():
    return os.path.join(data_root, "history", "power_failed")


def battle_power_failed_path(gameseq):
    return os.path.join(battle_power_failed_dir(), f"{gameseq}.json")


def battle_power_rank_image_path(filename_hash):
    directory = ensure_dir(os.path.join("resources", "wzry_images", "tmp"))
    return os.path.join(directory, f"power_rank_{filename_hash}.png")


def gametime_rank_image_path(filename_hash):
    directory = ensure_dir(os.path.join("resources", "wzry_images", "tmp"))
    return os.path.join(directory, f"gametime_rank_{filename_hash}.png")


def grade_chart_output_paths():
    directory = os.path.join(temp_path, "wzry_grade_chart")
    return os.path.join(directory, "grade_chart.png"), directory


def watch_battle_shot_path(roleid):
    return os.path.join(temp_path, "wzry_btl_shot", f"{roleid}.png")


def list_hero_skin_names():
    skin_root = os.path.join("resources", "wzry_images", "skins")
    return sorted(
        name
        for name in os.listdir(skin_root)
        if os.path.isdir(os.path.join(skin_root, name))
    )


def list_hero_skin_files(hero_name):
    hero_root = os.path.join("resources", "wzry_images", "skins", str(hero_name))
    return sorted(
        name
        for name in os.listdir(hero_root)
        if os.path.isfile(os.path.join(hero_root, name))
    )


def hero_skin_asset_path(hero_name, skin_file):
    return os.path.join(
        project_root,
        "resources",
        "wzry_images",
        "skins",
        str(hero_name),
        str(skin_file),
    )


def read_hero_skill_descriptions(hero_id):
    payload = readerl(
        os.path.join(
            "resources",
            "wzry_images",
            "hero_skills",
            f"{hero_id}.json",
        )
    )
    return [skill["desc"] for skill in payload["skillList1"]]


def web_history_json_path(filename_hashed):
    """Return the public JSON path for one web history artifact."""
    return os.path.join(temp_path, "temp_files", f"{filename_hashed}.json")


def write_web_history_payload(filename_hashed, payload):
    """Persist one web history payload through the project's IO boundary."""
    json_path = web_history_json_path(filename_hashed)
    ensure_dir(os.path.dirname(json_path))
    writerl(json_path, payload)
    return json_path


def publish_web_battle_list(payload, description, *, store, directory, server_domain, ttl):
    """Publish a bounded list using the existing /query artifact and fixed TTL."""
    from pathlib import Path
    from glorybond.apps.web.artifacts import make_hash, history_route_payload, route_url
    from glorybond.time import current_datetime_text, current_timestamp

    filename, token = make_hash(), make_hash()
    target = Path(directory) / "temp_files"
    target.mkdir(parents=True, exist_ok=True, mode=0o750)
    path = target / f"{filename}.json"
    with path.open("x", encoding="utf-8") as output:
        json.dump(payload, output, ensure_ascii=False, allow_nan=False)
    contents = history_route_payload(filename, description, current_datetime_text())
    try:
        store.set("hok:web:artifact:" + token, json.dumps(contents, ensure_ascii=False), ex=ttl)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return {"url": route_url("query_select", token, server_domain), "expires_in_seconds": ttl,
            "expires_at": current_timestamp() + ttl}


def write_daily_history_export(date_text, payload):
    """Persist one daily history export through the archive-aware writer."""
    path = os.path.join(data_root, "history", f"{date_text}.json")
    writerl(path, payload)
    return path


def save_kpl_push_image(image_url, cid, date_text):
    """Download one generated KPL push image into its dated asset directory."""
    day_dir = os.path.join("resources", "wzry_images", "kpl", str(date_text))
    ensure_dir(day_dir)
    local_path = os.path.join(day_dir, f"{cid}.png")
    if isinstance(image_url, bytes):
        save_generated_image({'image_bytes': image_url}, local_path)
    else:
        download_url_to_file(image_url, local_path)
    return local_path


def hero_tier_avatar_cache_path(hero_item):
    """Key one long-lived hero asset by hero id and source URL fingerprint."""
    hero_id = re.sub(r"[^0-9A-Za-z_-]", "", str(hero_item.get("heroId") or "unknown")) or "unknown"
    avatar_url = str(hero_item.get("avatarUrl") or "")
    url_fingerprint = hashlib.sha1(avatar_url.encode("utf-8")).hexdigest()[:12]
    return os.path.join(
        project_root,
        "resources",
        "wzry_images",
        "hero_avatars",
        f"{hero_id}_{url_fingerprint}.img",
    )


def load_hero_tier_avatar_cache(tier_items):
    """Return cached avatar bytes and the hero items still needing download."""
    avatars = {}
    missing_items = []
    for item in tier_items:
        hero_id = str(item.get("heroId"))
        cache_path = hero_tier_avatar_cache_path(item)
        try:
            with open(cache_path, "rb") as file:
                content = file.read()
        except FileNotFoundError:
            content = b""
        if content:
            avatars[hero_id] = content
        else:
            missing_items.append(item)
    return avatars, missing_items


def save_hero_tier_avatar_cache(tier_items, avatar_bytes):
    """Persist newly downloaded avatar bytes through the IO boundary."""
    items_by_id = {str(item.get("heroId")): item for item in tier_items}
    saved = 0
    for hero_id, content in avatar_bytes.items():
        item = items_by_id.get(str(hero_id))
        if not item or not content:
            continue
        cache_path = hero_tier_avatar_cache_path(item)
        ensure_dir(os.path.dirname(cache_path))
        with open(cache_path, "wb") as file:
            file.write(content)
        saved += 1
    return saved


def get_file_list(root_path,end_with):
    file_list=[]
    if os.path.exists(root_path) and os.path.isdir(root_path):
        for filename in os.listdir(root_path):
            if filename.endswith(end_with):
                file_path = os.path.join(root_path, filename)
                file_list.append(file_path)
    return file_list

def ensure_dir(dir_path):
    """Ensure directory exists, otherwise raise."""
    if not dir_path:
        raise Exception("ensure_dir_error: empty dir_path")
    os.makedirs(dir_path, exist_ok=True)
    return dir_path

def copyfile_to_dir(src_file, dst_dir):
    """Copy file to dst_dir, keep basename."""
    ensure_dir(dst_dir)
    dst_file = os.path.join(dst_dir, os.path.basename(src_file))
    shutil.copy(src_file, dst_file)
    return dst_file

def save_generated_image(result, dst_file):
    """Persist native image bytes or the existing provider URL through one boundary."""
    raw = result.get('image_bytes')
    if raw is None:
        return download_url_to_file(result['url'], dst_file)
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 8 * 1024 ** 2:
        raise ValueError('生成图片为空或超过8 MiB')
    ensure_dir(os.path.dirname(dst_file))
    with open(dst_file, 'wb') as stream:
        stream.write(raw)
    return dst_file


def download_url_to_file(url: str, dst_file: str):
    """Download url to dst_file, raise on failure."""
    ensure_dir(os.path.dirname(dst_file))
    resp = requests.get(url, stream=True, timeout=60)
    resp.raise_for_status()
    with open(dst_file, "wb") as f:
        for chunk in resp.iter_content(chunk_size=1024 * 64):
            if chunk:
                f.write(chunk)
    return dst_file

def append_jsonl(filepath: str, item):
    """Append one json line, raise on failure."""
    ensure_dir(os.path.dirname(filepath))
    with open(filepath, "a", encoding="utf-8") as f:
        f.write(json.dumps(item, ensure_ascii=False))
        f.write("\n")
    return filepath


def append_hok_exception_log(error_msg, context=None):
    """Append one HOK Exception record to the runtime error log."""
    from glorybond.time import time_r

    item = {
        "time": time_r().strftime("%Y-%m-%d %H:%M:%S"),
        "type": "HOK Exception",
        "error": str(error_msg),
        "context": context or {},
    }
    return append_jsonl(os.path.join(log_root, "error.log"), item)


def first_existing_path(paths):
    """Return the first existing path from an ordered candidate list."""
    for path in paths:
        if path and os.path.exists(path):
            return path
    return None


def x_card_font_path():
    """Resolve bundled or host fonts independently of the working directory."""
    from glorybond.config.settings import project_root, x_subscription_config

    paths = [path if os.path.isabs(path) else os.path.join(project_root, path)
             for path in x_subscription_config["font_paths"]]
    return first_existing_path(paths)


def save_x_post_images(images):
    """Persist generated X cards under the public artifact cleanup directory."""
    import uuid
    token = uuid.uuid4().hex
    paths = []
    for index, image in enumerate(images):
        path = os.path.join(temp_path, f"x_post_{token}_{index}.png")
        save_pil_image(image, path, format="PNG")
        paths.append(path)
    return paths


def save_pil_image(image, filepath, **save_options):
    """Persist a Pillow image through the project's IO boundary."""
    parent = os.path.dirname(str(filepath))
    if parent:
        ensure_dir(parent)
    image.save(filepath, **save_options)
    return str(filepath)


def skin_votes_font(size, weight=400):
    """Load the configured bundled Chinese font through the IO boundary."""
    from glorybond.config.settings import skin_votes_config

    return load_project_font(skin_votes_config["font_path"], size, weight)


def load_project_font(path, size, weight=400):
    """Load a project-relative or absolute font with optional variable weight."""
    from PIL import ImageFont

    if not os.path.isabs(path):
        path = os.path.join(project_root, path)
    face = ImageFont.truetype(path, size)
    try:
        face.set_variation_by_axes([
            weight if axis["name"] == b"Weight" else axis["default"]
            for axis in face.get_variation_axes()
        ])
    except (OSError, AttributeError):
        pass
    return face


def player_client_report_font(size, weight=400):
    """Use the original application's regular/bold faces for its report UI."""
    from glorybond.config.settings import player_client_config

    key = "report_bold_font_path" if weight >= 600 else "report_font_path"
    return load_project_font(player_client_config.get(key, player_client_config["report_font_path"]), size, weight)


def player_client_reference_image(kind):
    from PIL import Image
    from glorybond.config.settings import player_client_config
    path = player_client_config["reference_templates"][kind]
    with Image.open(os.path.join(project_root, path)) as image:
        return image.convert("RGB").resize((2048, 952), Image.Resampling.LANCZOS)


def player_client_skin_names():
    """Read localized skin names from the installed client's offline catalog."""
    from hok_research import ResourceCatalog

    return {str(skin.config_id): f"{HeroList.get(str(skin.hero_id), '未知英雄')}·{skin.name}"
            for skin in ResourceCatalog.bundled().skins}


def player_client_battle_assets():
    """Offline equipment names and the SDK's explicit resonance configurations."""
    from hok_research import ResourceCatalog

    catalog = ResourceCatalog.bundled()
    skills = {}
    for item in catalog.source.get("resonance_skills", {}).get("records", []):
        hero = catalog.hero(item["source_hero_id"]) if item.get("source_hero_id") else None
        skills[str(item["skill_id"])] = {**item, "source_hero_name": hero.name if hero else None}
    return {"equipment": readerl(os.path.join(project_root, "resources", "player_client", "equipment.json")),
            "skills": skills}


def load_battle_report_image(url, *, max_cache_age=None, download_timeout=None, download=None):
    """Reuse original decoded assets across sizes; persist public thumbnails through IO."""
    import hashlib
    from PIL import Image
    from glorybond.config.settings import battle_image_cache_path
    from glorybond.integrations.api import wzry_battle_image_bytes
    from glorybond.time import current_timestamp

    if "custom_wzry_E1" in url:
        import re
        identifier = url.rsplit("/", 1)[-1].split(".")[0]
        if re.fullmatch(r"[0-9]+|[a-fA-F0-9]{32}", identifier):
            local = os.path.join(project_root, "resources", "wzry_images", "custom_wzry_E1", identifier + ".jpg")
            if os.path.isfile(local):
                with Image.open(local) as image:
                    return image.convert("RGBA")
    path = os.path.join(battle_image_cache_path, hashlib.sha256(url.encode()).hexdigest() + ".img")
    cached_image = None
    if os.path.isfile(path):
        try:
            with open(path, "rb") as source:
                cached_image = pil_image_from_bytes(source.read(), max_pixels=8_000_000).convert("RGBA")
            if max_cache_age is None or current_timestamp() - os.path.getmtime(path) < max_cache_age:
                return cached_image
        except (OSError, ValueError):
            pass
    try:
        options = {"timeout": download_timeout} if download_timeout is not None else {}
        content = (download or wzry_battle_image_bytes)(url, **options)
        image = pil_image_from_bytes(content, max_pixels=8_000_000).convert("RGBA")
    except Exception:
        if cached_image is not None:
            return cached_image
        raise
    ensure_dir(battle_image_cache_path)
    import tempfile
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=battle_image_cache_path, delete=False) as target:
            temporary = target.name
            target.write(content)
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
    return image


def player_client_artwork_cache(items, contents=None):
    """Large hero illustrations have a separate persistent, fingerprinted cache."""
    import hashlib
    contents = contents or {}
    found, missing = {}, []
    for item in items:
        key = str(item["heroId"])
        digest = hashlib.sha256(item["avatarUrl"].encode()).hexdigest()[:16]
        path = os.path.join(project_root, "resources", "wzry_images", "player_client", f"{key}_{digest}.jpg")
        content = contents.get(key)
        if content:
            pil_image_from_bytes(content, max_pixels=8_000_000)
            ensure_dir(os.path.dirname(path))
            with open(path, "wb") as file:
                file.write(content)
        try:
            with open(path, "rb") as file:
                found[key] = file.read()
        except FileNotFoundError:
            missing.append(item)
    return found, missing


def save_watch_frame(jpeg):
    """Store one SDK-produced JPEG with a unique name in the artifact area."""
    import uuid
    from pathlib import Path
    directory = Path(temp_path) / "temp_files"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"watch_frame_{uuid.uuid4().hex}.jpg"
    path.write_bytes(jpeg)
    return str(path.resolve())


def load_watch_lineup_images(data):
    """Reuse the original hero artwork, then load all supplied avatars in parallel."""
    players = [player for team in data["teams"] for player in team["players"]]
    return load_battle_report_images(player.get(key) for key in ("hero_icon", "role_icon") for player in players)


def load_battle_report_images(sources, *, download=None, equipment=False):
    """Resolve a bounded set of public report icons, tolerating individual failures."""
    from concurrent.futures import ThreadPoolExecutor, wait

    def load(url):
        if equipment:
            # Camp can replace the image at the very same URL between reports.
            from glorybond.integrations.api import wzry_battle_image_bytes
            content = (download or wzry_battle_image_bytes)(url, timeout=8)
            return pil_image_from_bytes(content, max_pixels=8_000_000).convert("RGBA")
        return load_battle_report_image(url, max_cache_age=604800, download_timeout=8, download=download)

    images = {}
    urls = list(dict.fromkeys(url for url in sources if url))
    if not urls:
        return images
    pool = ThreadPoolExecutor(max_workers=min(40, len(urls)), thread_name_prefix="battle-artwork")
    limit = 120 if equipment else 40  # Six equipment slots per player, including 10v10.
    futures = {pool.submit(load, url): url for url in urls[:limit]}
    try:
        done, _ = wait(futures, timeout=12)
        for future in done:
            try:
                images[futures[future]] = future.result()
            except Exception:
                pass
        return images
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def save_battle_power_image(image):
    """A queued report must retain its own player perspective and GameSeq."""
    import uuid

    path = os.path.join(temp_path, "temp_files", f"battle_power_{uuid.uuid4().hex}.png")
    return save_pil_image(image, path, format="PNG")


def load_online_status_icons():
    """Load the two bundled App Store icons without contacting either platform."""
    from PIL import Image

    icons = {}
    for name in ("honor_of_kings", "steam"):
        try:
            with Image.open(os.path.join(project_root, "resources", "bot", name + ".jpg")) as image:
                icons[name] = image.convert("RGB")
        except OSError:
            continue
    return icons


def save_online_status_image(image):
    import uuid

    path = os.path.join(temp_path, "temp_files", f"online_{uuid.uuid4().hex}.png")
    return save_pil_image(image, path, format="PNG")


def save_watch_lineup_image(image):
    import uuid

    path = os.path.join(temp_path, "temp_files", f"watch_lineup_{uuid.uuid4().hex}.png")
    return save_pil_image(image, path, format="PNG")


def save_player_client_report(image):
    """Keep concurrent queries separate in the existing artifact cleanup area."""
    import uuid

    path = os.path.join(temp_path, "temp_files", f"player_client_{uuid.uuid4().hex}.png")
    return save_pil_image(image, path, format="PNG")


def save_skin_votes_image(image):
    """Use a unique public artifact for each query, including concurrent requests."""
    import uuid

    path = os.path.join(temp_path, "temp_files", f"skin_votes_{uuid.uuid4().hex}.png")
    return save_pil_image(image, path, format="PNG")


def daily_report_font(size, weight=400):
    return load_project_font("resources/fonts/noto-sans-sc/NotoSansSC-VF.ttf", size, weight)


def save_daily_report_image(image):
    """Keep concurrent rank queries and scheduled reports in separate artifacts."""
    import uuid

    path = os.path.join(temp_path, "temp_files", f"daily_report_{uuid.uuid4().hex}.png")
    return save_pil_image(image, path, format="PNG")


def pil_image_from_bytes(content, max_pixels=None):
    """Decode image bytes through the project's IO boundary."""
    from PIL import Image

    image = Image.open(io.BytesIO(content))
    if max_pixels is not None and image.width * image.height > max_pixels:
        raise ValueError("Image dimensions exceed pixel budget")
    image.load()
    return image


def combine_chat_plot_images(artifacts):
    """Compose harness charts into one proportional, bounded two-column image."""
    import uuid
    from PIL import Image

    if len(artifacts) < 2:
        return list(artifacts)
    if len(artifacts) > int(confs.get("QQAgent", {}).get("max_output_images", 4)):
        raise ValueError("chat_plot_collage: too many images")
    width = max(800, min(3200, int(agent_plot_config.get("collage_width", 2400))))
    gap = 24
    columns = min(len(artifacts), max(1, min(2, int(agent_plot_config.get("collage_columns", 2)))))
    cell_width = (width - gap * (columns + 1)) // columns
    images = []
    for item in artifacts:
        if not chat_plot_public_path(item["path"]):
            raise ValueError("chat_plot_collage: invalid harness image path")
        with Image.open(item["path"]) as source:
            if source.format != "PNG" or max(source.size) > 4096:
                raise ValueError("chat_plot_collage: invalid PNG dimensions")
            picture = source.convert("RGB")
        picture.thumbnail((cell_width, 1800), Image.Resampling.LANCZOS)
        images.append(picture)
    row_heights = [max(image.height for image in images[n:n + columns])
                   for n in range(0, len(images), columns)]
    canvas = Image.new("RGB", (width, sum(row_heights) + gap * (len(row_heights) + 1)), "#f6f8fc")
    top = gap
    for row, height in enumerate(row_heights):
        for col, picture in enumerate(images[row * columns:(row + 1) * columns]):
            left = gap + col * (cell_width + gap) + (cell_width - picture.width) // 2
            canvas.paste(picture, (left, top + (height - picture.height) // 2))
        top += height + gap
    output_path = os.path.join(temp_path, f"chat_plot_{uuid.uuid4().hex}.png")
    canvas.save(output_path, format="PNG", optimize=True)
    return [{"artifact_id": "plot_collage", "path": output_path, "width": canvas.width,
             "height": canvas.height, "source_count": len(artifacts)}]


def chat_plot_public_path(path):
    """Expose only harness PNGs inside the configured public artifact root."""
    import re

    resolved = os.path.realpath(path)
    if os.path.dirname(resolved) != os.path.realpath(temp_path):
        return ""
    name = os.path.basename(resolved)
    if not re.fullmatch(r"chat_plot_[0-9a-f]{32}\.png", name):
        return ""
    return f"/file_transfer/{name}"

def player_client_state_paths():
    """Materialize library inputs privately; never use the public artifact folder."""
    from glorybond.config.settings import data_root, player_client_secrets

    directory = os.path.join(data_root, "player_client")
    os.makedirs(directory, mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    paths = {}
    for name, value in player_client_secrets.items():
        if not value:
            raise ValueError("PlayerClient credentials are not configured")
        parsed = json.loads(value)
        path = os.path.join(directory, name + ".json")
        # Replace atomically so an interrupted write cannot damage saved inputs.
        temporary = path + ".tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(parsed, output, ensure_ascii=False)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        paths[name] = path
    return paths


def save_player_client_bindings(bindings, *, pending=None, skipped=None):
    """Update only the explicit mapping block in the sole YAML config."""
    from glorybond.config.settings import config_path

    with open(config_path, encoding="utf-8-sig") as source:
        text = source.read()
    document = yaml.safe_load(text)
    players = {**document["PlayerClient"].get("players", {}), **bindings}
    document["PlayerClient"]["players"] = players
    if skipped is not None:
        document["PlayerClient"]["binding_skip_players"] = list(dict.fromkeys(skipped))
    pending_players = document["PlayerClient"].setdefault("pending_players", {})
    if pending:
        pending_players.update(pending)
    for key in bindings:
        pending_players.pop(key, None)
    block = yaml.safe_dump({"PlayerClient": document["PlayerClient"]}, allow_unicode=True, sort_keys=False)
    start = re.search(r"(?m)^PlayerClient:\s*$", text)
    if not start:
        raise ValueError("PlayerClient configuration block is missing")
    end = re.search(r"(?m)^\S[^\n]*:", text[start.end():])
    stop = start.end() + end.start() if end else len(text)
    result = text[:start.start()] + block + text[stop:]
    temporary = config_path + ".player-client.tmp"
    with open(temporary, "w", encoding="utf-8") as output:
        output.write(result)
    os.replace(temporary, config_path)


def refresh_login_credentials():
    """Refresh the managed login subset from the sole dotenv source before requests."""
    from glorybond.config.settings import env_path, confs, player_client_secrets, player_client_config
    from glorybond.accounts.store import secrets, apply_credentials

    values = secrets(env_path)
    apply_credentials(confs, values)
    if values.get("HOK_PLAYER_CLIENT_ACCOUNT_JSON"):
        player_client_config.update({k: confs["PlayerClient"][k] for k in ("server_id", "tree_index")})
    if values.get("HOK_NAPCAT_ACCOUNT_JSON"):
        from glorybond import runtime as dmc
        if dmc.qq_agent_service is not None:
            dmc.qq_agent_service.bot_id = confs["QQBot"]["bot_qid"]
    current = values.get("HOK_PLAYER_CLIENT_SESSION_JSON")
    if current:
        player_client_secrets["session"] = current
    return player_client_secrets.get("session", "")
