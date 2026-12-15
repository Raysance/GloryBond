
from glorybond.common import *
from dotenv import load_dotenv
from urllib.parse import urlparse

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.util import timezone


# Redis key schema shared by NBot and Web. All HOK data lives in DB0.
REDIS_KEY_WEB_ARTIFACT_PREFIX = "hok:web:artifact:"
REDIS_KEY_CHAT_TRACE_INDEX = "hok:chat:traces"
REDIS_KEY_BATTLE_LIKED_IDS = "hok:battle:liked_ids"
REDIS_KEY_BATTLE_SHARE_QUEUE = "hok:queue:battle:share"
REDIS_KEY_BATTLE_ANALYZE_QUEUE = "hok:queue:battle:analyze"
REDIS_KEY_MESSAGE_OUTBOUND_QUEUE = "hok:queue:message:outbound"
REDIS_KEY_HERO_TODAY_PREFIX = "hok:hero:today:"
REDIS_KEY_HERO_HISTORY_PREFIX = "hok:hero:history:"
REDIS_KEY_BATTLE_EVALUATOR_RECORDS = "hok:evaluator:battle:records"
REDIS_KEY_DIY_CODES = "hok:diy:codes"
REDIS_KEY_DIY_SUMMARIES = "hok:diy:summaries"
REDIS_KEY_CHAT_FACTS_PREFIX = "hok:memory:facts:"
REDIS_KEY_CHAT_IGNORED_USERS_PREFIX = "hok:chat:ignored_users:"
REDIS_KEY_EMOJI_PREFIX = "hok:emoji:"
REDIS_KEY_X_SUBSCRIPTIONS = "hok:x:subscriptions"
REDIS_KEY_X_CURSORS = "hok:x:cursors"
REDIS_KEY_X_SEEN_PREFIX = "hok:x:seen:"
REDIS_KEY_X_PUSH_LOCK = "hok:lock:x:push"
REDIS_KEY_FORWARD_DELIVERY_PREFIX = "hok:message:forward:delivery:"
REDIS_KEY_AGENT_TASK_PREFIX = "hok:agent_runtime:console:task:"
REDIS_KEY_AGENT_TASK_MESSAGE_PREFIX = "hok:agent_runtime:console:task_message:"
REDIS_KEY_AGENT_TASK_DELIVERY_PREFIX = "hok:agent_runtime:console:task_delivery:"
REDIS_KEY_AUTOMATION_PREFIX = "hok:automation:"


def _runtime_path(env_name, default_path):
    """Return one normalized runtime path from the environment or its default."""
    return os.path.abspath(os.path.expanduser(os.environ.get(env_name) or default_path))


def _load_runtime_environment():
    """Load the optional application dotenv file."""
    explicit_path = os.environ.get("HOK_ENV_FILE")
    if explicit_path:
        candidates = [explicit_path]
    else:
        candidates = [
            os.path.join(os.path.dirname(os.getcwd()), ".env"),
            os.path.join(os.getcwd(), ".env"),
        ]
    loaded_paths = []
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            load_dotenv(dotenv_path=candidate, override=False)
            loaded_paths.append(os.path.abspath(candidate))
    return os.pathsep.join(loaded_paths)


def _apply_model_profile(config, environment):
    """Overlay only model settings; the original sections remain the rollback profile."""
    from copy import deepcopy
    profiles = config.get('ModelProfiles') or {}
    selected = environment.get('HOK_MODEL_PROFILE') or profiles.get('active', 'original')
    result = deepcopy(config)
    if selected == 'original':
        return result
    overrides = (profiles.get('profiles') or {}).get(selected)
    if not isinstance(overrides, dict):
        raise ValueError(f'Unknown model profile: {selected}')
    allowed = {'ChatAPI', 'VisionAPI', 'MediaAPI', 'DocumentAPI', 'ASRAPI', 'ImageGenerationAPI', 'LocalAgent'}
    if set(overrides) - allowed:
        raise ValueError('Model profile contains non-model settings')
    for section, values in overrides.items():
        if not isinstance(values, dict):
            raise ValueError(f'Model profile section must be a mapping: {section}')
        if section == 'LocalAgent':
            if set(values) - {'llm'}:
                raise ValueError('Model profile may only override LocalAgent.llm')
            result.setdefault(section, {}).update(deepcopy(values))
        else:
            # A provider is an atomic set of endpoint/model/key/proxy settings.
            # Never inherit another provider's fallback or account by accident.
            result[section] = deepcopy(values)
    return result


def _build_model_service_config(config, environment, section):
    settings = config.get(section)
    if not settings:
        return None
    key_name = settings.get('api_key_env')
    key = str(environment.get(key_name) or '').strip() if key_name else ''
    if not key:
        raise ValueError(f'{section} key is not configured: {key_name}')
    values = {name: settings[name] for name in ('base_url', 'model', 'proxy_url', 'protocol',
        'reasoning_effort', 'timeout_seconds', 'first_token_timeout_seconds') if name in settings}
    if not values.get('base_url') or not values.get('model'):
        raise ValueError(f'{section} requires base_url and model')
    return {**values, 'api_key': key}


def _build_chat_api_config(config, environment):
    """Resolve chat provider settings while allowing an explicit empty proxy."""
    values = {}
    for key, env_name in {
        "base_url": "HOK_CHAT_BASE_URL",
        "api_key": "HOK_CHAT_API_KEY",
        "model": "HOK_CHAT_MODEL",
        "proxy_url": "HOK_CHAT_PROXY_URL",
    }.items():
        raw_value = environment[env_name] if env_name in environment else config.get("ChatAPI", {}).get(key)
        values[key] = str(raw_value or "").strip()
    key_name = config.get("ChatAPI", {}).get("api_key_env")
    if key_name:
        if "HOK_CHAT_API_KEY" not in environment:
            values["api_key"] = str(environment.get(key_name) or "").strip()
        if not values["api_key"]:
            raise ValueError(f"ChatAPI model key is not configured: {key_name}")
    elif not values["api_key"] and urlparse(values["base_url"]).hostname == "api.deepseek.com":
        values["api_key"] = str(config.get("QQBot", {}).get("deepseek_key") or "").strip()
    settings = config.get('ChatAPI', {})
    for key in ('protocol', 'reasoning_effort'):
        if key in settings:
            values[key] = settings[key]
    for key in ('timeout_seconds', 'first_token_timeout_seconds'):
        if key in settings:
            values[key] = float(settings[key])
            if values[key] <= 0:
                raise ValueError(f'ChatAPI {key} must be positive')
    fallback = settings.get('fallback')
    if fallback:
        key_name = fallback.get('api_key_env')
        api_key = str(environment.get(key_name) or '').strip() if key_name else ''
        if not api_key:
            raise ValueError(f'ChatAPI fallback key is not configured: {key_name}')
        values['fallback'] = {key: fallback[key] for key in (
            'base_url', 'model', 'vision_model', 'proxy_url', 'protocol', 'reasoning_effort',
            'timeout_seconds', 'first_token_timeout_seconds') if key in fallback}
        for key in ('base_url', 'model'):
            if not values['fallback'].get(key):
                raise ValueError(f'ChatAPI fallback {key} is not configured')
        for key in ('timeout_seconds', 'first_token_timeout_seconds'):
            if key in values['fallback'] and float(values['fallback'][key]) <= 0:
                raise ValueError(f'ChatAPI fallback {key} must be positive')
        values['fallback']['api_key'] = api_key
    vision = config.get('VisionAPI')
    if vision:
        key_name = vision.get('api_key_env')
        api_key = str(environment.get(key_name) or '').strip() if key_name else ''
        if not api_key:
            raise ValueError(f'VisionAPI key is not configured: {key_name}')
        values['vision'] = {key: vision[key] for key in (
            'base_url', 'model', 'proxy_url', 'protocol', 'reasoning_effort',
            'timeout_seconds', 'first_token_timeout_seconds') if key in vision}
        for key in ('base_url', 'model'):
            if not values['vision'].get(key):
                raise ValueError(f'VisionAPI {key} is not configured')
        for key in ('timeout_seconds', 'first_token_timeout_seconds'):
            if key in values['vision'] and float(values['vision'][key]) <= 0:
                raise ValueError(f'VisionAPI {key} must be positive')
        values['vision']['api_key'] = api_key
    return values


def _build_deepseek_search_config(config, environment):
    """Search credentials stay independent of ChatAPI/LocalAgent overrides."""
    settings = dict(config.get("DeepSeekSearch", {}))
    key_name = settings.get("api_key_env", "HOK_DEEPSEEK_API_KEY")
    settings["api_key"] = str(environment.get(key_name) or "").strip()
    return settings


def _apply_secret_environment(config, environment):
    """Inject credentials from the single .env file into runtime config."""
    secret_paths = {
        "HOK_DEEPSEEK_API_KEY": ("QQBot", "deepseek_key"),
        "HOK_ARK_API_KEY": ("QQBot", "ark_key"),
        "HOK_ARK_IMAGE_API_KEY": ("QQBot", "ark_image_key"),
        "HOK_APIMART_API_KEY": ("QQBot", "apimart_key"),
        "HOK_STEAM_API_KEY": ("Steam", "api_key"),
        "HOK_X_AUTH_TOKEN": ("XSubscriptions", "auth_token"),
        "HOK_X_CT0": ("XSubscriptions", "ct0"),
        "HOK_WEB_SECRET_KEY": ("WebService", "secret_key"),
        "HOK_WEB_VALID_PATTERN": ("WebService", "valid_pattern"),
    }
    for env_name, (section, key) in secret_paths.items():
        if env_name in environment:
            config.setdefault(section, {})[key] = str(environment[env_name]).strip()
    return config


env_path = _load_runtime_environment()
project_root = _runtime_path("BOT_PATH", os.getcwd())
battle_image_cache_path = os.path.join(project_root, "resources", "wzry_images", "battle_assets")
data_root = _runtime_path("HOK_DATA_DIR", os.path.join(project_root, "data"))
temp_path = _runtime_path(
    "HOK_FILE_TRANSFER_DIR",
    os.path.join(project_root, "file_transfer"),
)
log_root = _runtime_path("HOK_LOG_DIR", os.path.join(project_root, "log"))
config_path = _runtime_path(
    "HOK_CONFIG_FILE",
    os.path.join(project_root, "config.yaml"),
)

# .env stores credentials; config.yaml stores every non-secret setting.
with open(config_path, 'r', encoding='utf-8') as file:
    confs = yaml.load(file, Loader=yaml.FullLoader) or {}
confs = _apply_model_profile(confs, os.environ)
_apply_secret_environment(confs, os.environ)
from glorybond.accounts.store import apply_credentials as _apply_login_credentials, secrets as _login_secrets
if env_path:
    _apply_login_credentials(confs, _login_secrets(env_path))
globals().update(confs.get("Redis", {}))
chat_api_config = _build_chat_api_config(confs, os.environ)
image_generation_config = _build_model_service_config(confs, os.environ, 'ImageGenerationAPI')
deepseek_search_config = _build_deepseek_search_config(confs, os.environ)
qq_task_message_link_ttl_seconds = confs.get("QQAgent", {}).get("task_message_link_ttl_seconds", 2592000)
qq_forward_message_config = {
    "max_forwards": 3,
    "max_messages": 100,
    "max_chars": 12000,
    "timeout_seconds": 10,
    **confs.get("QQAgent", {}).get("forward_messages", {}),
}
aliyun_search_config = {
    key: str(os.environ.get(env_name) or confs.get("AliyunSearch", {}).get(key) or default).strip()
    for key, env_name, default in (
        ("endpoint", "HOK_ALIYUN_SEARCH_ENDPOINT", ""),
        ("api_key", "HOK_ALIYUN_SEARCH_API_KEY", ""),
        ("workspace", "HOK_ALIYUN_SEARCH_WORKSPACE", "default"),
        ("service_id", "HOK_ALIYUN_SEARCH_SERVICE_ID", "ops-web-search-001"),
        ("content_type", "HOK_ALIYUN_SEARCH_CONTENT_TYPE", "snippet"),
        ("way", "HOK_ALIYUN_SEARCH_WAY", "pro"),
    )
}
aliyun_search_config["query_rewrite"] = str(
    os.environ.get("HOK_ALIYUN_SEARCH_QUERY_REWRITE")
    if "HOK_ALIYUN_SEARCH_QUERY_REWRITE" in os.environ
    else confs.get("AliyunSearch", {}).get("query_rewrite", True)
).strip().casefold() not in {"0", "false", "no", "off"}
clash_proxy_url = str(
    os.environ.get("HOK_CLASH_PROXY_URL")
    or confs.get("Proxy", {}).get("clash_url")
    or ""
).strip()
chat_readonly_dsn = str(
    os.environ.get("HOK_CHAT_READONLY_DSN")
    or confs.get("AgentSQL", {}).get("dsn")
    or ""
).strip()
agent_plot_config = confs.get("AgentPlots", {})
qq_profile_config = confs.get("QQProfiles", {})
x_subscription_config = confs.get("XSubscriptions", {})
ai_daily_config = confs.get("AIDaily", {})
service_health_config = confs.get("ServiceHealth", {})
skin_votes_config = confs.get("SkinVotes", {})
postgres_dsn = str(
    os.environ.get("HOK_DATABASE_DSN")
    or confs.get("PostgreSQL", {}).get("dsn")
    or ""
)
postgres_archive_json = bool(confs.get("PostgreSQL", {}).get("archive_json", False))

# Static and dynamic variables share the same non-secret config file.
varia = dict(confs.get("StaticVariables", {}))
for heroid,heroname in varia["HeroList"].items():
    varia["HeroNames"].append(heroname)
for heroid,heroname in varia["HeroName_replacements"].items():
    varia["HeroNames"].append(heroname)
globals().update(varia)
dynamic_variables = dict(confs.get("DynamicVariables", {}))
dynamic_variables.setdefault("EmojiImageProb", 0.8)

# Standalone game client; credentials stay in the single dotenv source.
player_client_config = dict(confs.get("PlayerClient", {}))
player_client_secrets = {
    name: os.environ.get("HOK_PLAYER_CLIENT_" + name.upper() + "_JSON", "")
    for name in ("resources", "session", "installation")
}

from glorybond.accounts.rate import PLAYER_RATE_PREFIX as REDIS_KEY_PLAYER_CLIENT_RATE, AUTH_PREFIX as REDIS_KEY_ACCOUNT_AUTH_PREFIX


from glorybond.config.players import ai_request, load_players, project_players

players = load_players(varia)
globals().update(project_players(players))


def player_enabled(key, flag):
    row = players.get(key)
    return row is None or (row.get(flag) is True and (not ai_request.get() or row.get("ai_chat") is True))


def selected_players(keys, flag):
    selected, seen = [], set()
    for key in keys:
        if not player_enabled(key, flag):
            continue
        row = players.get(key)
        pair = (str(row["user_id"]), str(row["role_id"])) if row else key
        if pair not in seen:
            seen.add(pair)
            selected.append(key)
    return selected


def _player_revision():
    stat = os.stat(config_path)
    return stat.st_ino, stat.st_mtime_ns, stat.st_size


_player_version = _player_revision()


def reload_players():
    """Called on the Bot event loop before dispatch. Preserve imported map references."""
    global _player_version
    version = _player_revision()
    if version == _player_version:
        return False
    with open(config_path, encoding="utf-8") as source:
        updated = load_players(yaml.safe_load(source)["StaticVariables"])
    if updated == players:
        _player_version = version
        return False
    for field, values in {**project_players(updated), "players": updated}.items():
        target = globals()[field]
        target.update(values)
        for key in target.keys() - values.keys():
            del target[key]
    _player_version = version
    return True
