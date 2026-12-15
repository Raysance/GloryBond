"""Resolve portable runtime paths for the HOK web service."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv, dotenv_values
import yaml


@dataclass(frozen=True)
class RuntimePaths:
    app_root: Path
    stack_root: Path
    nbot_root: Path
    web_root: Path
    napcat_root: Path
    env_file: Path
    config_file: Path
    data_dir: Path
    file_transfer_dir: Path


def _absolute_path(value: str | os.PathLike[str], base: Path) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def resolve_runtime_paths(
    environ: Mapping[str, str] | None = None,
    app_root: str | os.PathLike[str] | None = None,
) -> RuntimePaths:
    env = environ if environ is not None else os.environ
    resolved_app_root = _absolute_path(
        app_root or Path(__file__).resolve().parent,
        Path.cwd(),
    )
    source_root = resolved_app_root.parents[3]
    stack_root = _absolute_path(
        env.get("HOK_STACK_ROOT") or source_root,
        resolved_app_root,
    )

    nbot_root = _absolute_path(
        env.get("BOT_PATH") or source_root,
        stack_root,
    )
    web_root = _absolute_path(
        env.get("WEB_PATH") or resolved_app_root,
        stack_root,
    )

    default_env_file = nbot_root / ".env"
    env_file = _absolute_path(
        env.get("HOK_ENV_FILE") or default_env_file,
        stack_root,
    )

    return RuntimePaths(
        app_root=resolved_app_root,
        stack_root=stack_root,
        nbot_root=nbot_root,
        web_root=web_root,
        napcat_root=_absolute_path(
            env.get("HOK_NAPCAT_ROOT") or stack_root / "napcat",
            stack_root,
        ),
        env_file=env_file,
        config_file=_absolute_path(
            env.get("HOK_CONFIG_FILE") or nbot_root / "config.yaml",
            stack_root,
        ),
        data_dir=_absolute_path(
            env.get("HOK_DATA_DIR") or nbot_root / "data",
            stack_root,
        ),
        file_transfer_dir=_absolute_path(
            env.get("HOK_FILE_TRANSFER_DIR") or nbot_root / "file_transfer",
            stack_root,
        ),
    )


def load_runtime_paths() -> RuntimePaths:
    preliminary = resolve_runtime_paths()
    if preliminary.env_file.is_file():
        load_dotenv(preliminary.env_file, override=False)
    return resolve_runtime_paths()


RUNTIME = load_runtime_paths()


def load_shared_config(
    runtime: RuntimePaths = RUNTIME,
    environ: Mapping[str, str] | None = None,
) -> dict:
    """Load the shared non-secret YAML and inject credentials from NBot's .env."""
    env = environ if environ is not None else os.environ
    with runtime.config_file.open("r", encoding="utf-8") as config_file:
        config = yaml.safe_load(config_file) or {}
    secret_paths = {
        "HOK_DEEPSEEK_API_KEY": ("QQBot", "deepseek_key"),
        "HOK_ARK_API_KEY": ("QQBot", "ark_key"),
        "HOK_ARK_IMAGE_API_KEY": ("QQBot", "ark_image_key"),
        "HOK_APIMART_API_KEY": ("QQBot", "apimart_key"),
        "HOK_STEAM_API_KEY": ("Steam", "api_key"),
        "HOK_WEB_SECRET_KEY": ("WebService", "secret_key"),
        "HOK_WEB_VALID_PATTERN": ("WebService", "valid_pattern"),
        "HOK_DATABASE_DSN": ("PostgreSQL", "dsn"),
    }
    for env_name, (section, key) in secret_paths.items():
        if env_name in env:
            section_values = config.get(section)
            if not isinstance(section_values, dict):
                section_values = {}
                config[section] = section_values
            section_values[key] = str(env[env_name]).strip()
    if environ is None:
        current = dotenv_values(runtime.env_file, interpolate=False)
        if any(current.get(k) for k in ("HOK_NAPCAT_ACCOUNT_JSON", "HOK_PLAYER_CLIENT_ACCOUNT_JSON")):
            # Shared pure projection; import only the standalone adapter, never hok.
            import sys
            if str(runtime.nbot_root) not in sys.path:
                sys.path.append(str(runtime.nbot_root))
            from glorybond.accounts.store import apply_credentials
            apply_credentials(config, current)
    return config


class StaleRoster(ValueError):
    pass


def _roster_snapshot(content):
    import hashlib
    from glorybond.config.players import load_players

    static = yaml.safe_load(content)["StaticVariables"]
    rows = load_players(static)
    # JS numbers cannot represent all game identifiers exactly.
    return {"revision": hashlib.sha256(content).hexdigest(),
            "players": {key: {**row, **{field: str(row.get(field) or "")
                                        for field in ("user_id", "role_id", "qq_id")}}
                        for key, row in rows.items()}}


def read_roster(runtime=RUNTIME):
    return _roster_snapshot(runtime.config_file.read_bytes())


def _roster_yaml(content, rows):
    """Replace only the roster. Never serialize the environment-enriched runtime view."""
    text = content.decode("utf-8")
    expected = yaml.safe_load(text)
    static = expected["StaticVariables"]
    static["players"] = rows
    tree = yaml.compose(text, Loader=yaml.SafeLoader)
    section = next(value for key, value in tree.value if key.value == "StaticVariables")
    lines = text.splitlines(keepends=True)
    replacement = yaml.safe_dump({"players": rows}, sort_keys=False, allow_unicode=True, width=1000)
    key, value = next((k, v) for k, v in section.value if k.value == "players")
    if section.flow_style:
        raise ValueError("请使用分行格式配置 StaticVariables")
    end = value.end_mark
    last = end.line + int(bool(text[end.index - end.column:end.index].strip()))
    lines[key.start_mark.line:last] = [" " * key.start_mark.column + line
                                      for line in replacement.splitlines(keepends=True)]
    result = "".join(lines).encode()
    if yaml.safe_load(result) != expected:
        raise ValueError("配置校验失败，已保留原文件")
    return result


def save_roster(revision, changes, runtime=RUNTIME):
    import fcntl
    import tempfile
    from glorybond.config.players import validate_players

    if not isinstance(changes, list) or not changes:
        raise ValueError("没有提交修改")
    path = runtime.config_file
    with path.with_name(".players.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        original = path.read_bytes()
        snapshot = _roster_snapshot(original)
        if revision != snapshot["revision"]:
            raise StaleRoster("配置已有更新，请刷新页面后再编辑")
        rows = snapshot["players"]
        for change in changes:
            if not isinstance(change, dict) or not isinstance(change.get("key"), str):
                raise ValueError("修改格式错误")
            key, op = change["key"], change.get("op")
            if op == "delete" and key in rows:
                del rows[key]
            elif (op == "add" and key not in rows) or (op == "edit" and key in rows):
                rows[key] = change.get("data")
            else:
                raise ValueError("玩家键重复、已不存在或操作无效")
        result = _roster_yaml(original, validate_players(rows))
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            try:
                temp.write(result)
                temp.flush()
                os.fsync(temp.fileno())
                if path.read_bytes() != original:
                    raise StaleRoster("配置已有更新，请刷新页面后再编辑")
                os.replace(temp_path, path)
            finally:
                temp_path.unlink(missing_ok=True)
        return _roster_snapshot(result)
