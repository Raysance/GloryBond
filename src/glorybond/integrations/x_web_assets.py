"""Bounded, inert discovery of X's public x-web modules and Relay queries."""

import asyncio
import json
import re
from collections import OrderedDict
from threading import Lock
from urllib.parse import urljoin, urlparse


class XWebError(RuntimeError):
    """Only credential-free diagnostics may cross the QQ command boundary."""


_LITERAL = r'''["'`]([^"'`\s]+)["'`]'''
_IMPORT = re.compile(r'(?:\bfrom\s*|\bimport\s*\(\s*)' + _LITERAL)
_STATIC_IMPORT = re.compile(r'\bfrom\s*' + _LITERAL)
_JS_TOKEN = re.compile(
    r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`'''
    r'|/\*[\s\S]*?\*/|//[^\n]*|[\w$]+|[^\s]',
)
_MAX_SCRIPTS = 96
_MAX_ENTRY_IMPORTS = 64
_MAX_IMPORT_MAP_BYTES = 256 * 1024
_MAX_LOADER_PREFIX = 8192
_QUERY = re.compile(
    r'params\s*:\s*\{\s*id\s*:\s*' + _LITERAL
    + r'\s*,\s*metadata\s*:\s*\{[^{}]*\}\s*,\s*name\s*:\s*' + _LITERAL
    + r'\s*,\s*operationKind\s*:\s*["\'`]query["\'`]'
    + r'\s*,\s*text\s*:\s*null(?:\s*,\s*providedVariables\s*:\s*\{([^{}]*)\})?'
)
_CACHE = OrderedDict()
_CACHE_LOCK = Lock()
_CACHE_BYTES = 16 * 1024 * 1024


def _tokens(source):
    return [token for token in _JS_TOKEN.findall(source) if not token.startswith(('//', '/*'))]


def _single_import(tokens):
    paths = set()
    for index, token in enumerate(tokens):
        if token != 'import':
            continue
        match tokens[index + 1:index + 4]:
            case ['(', path, ')'] if re.fullmatch(_LITERAL, path):
                paths.add(path[1:-1])
            case _:
                return None
    return paths.pop() if len(paths) == 1 else None


def _local_loader(source, route_start, name):
    """Resolve one named arrow function in the current route initializer."""
    start = source.rfind('{', max(0, route_start - _MAX_LOADER_PREFIX), route_start) + 1
    if not start and route_start > _MAX_LOADER_PREFIX:
        return None
    prefix = _tokens(source[start:route_start])
    if prefix.count(name) != 1:
        return None
    # Split only top-level bindings in this initializer. Never search an
    # adjacent route, a nested callback or a component for a matching name.
    binding, expression, stack = None, [], []
    for token in prefix:
        if token in {'{', '}'}:
            return None
        if token in {'(', '['}:
            stack.append(token)
        elif token in {')', ']'}:
            if not stack or stack.pop() != {')': '(', ']': '['}[token]:
                return None
        if stack or token not in {',', ';'}:
            expression.append(token)
            continue
        if expression and expression[0] in {'var', 'let', 'const'}:
            expression = expression[1:]
        if expression[:6] == [name, '=', '(', ')', '=', '>']:
            binding = expression[6:]
        expression = []
    return _single_import(binding) if binding and stack == ['('] else None


def _loader_path(source, route_start, value):
    # New builds emit loader:wrap(loadPosts, "loader") with the import in
    # a local arrow function alongside a separate component import.
    tokens = _tokens(value)
    match tokens:
        case [wrapper, '(', name, ',', '"loader"' | "'loader'" | '`loader`', ')']:
            if not all(re.fullmatch(r'[\w$]+', token) for token in (wrapper, name)):
                return None
            return _local_loader(source, route_start, name)
        case _:
            return _single_import(tokens)


def _route_loader(source, route):
    """Read the loader property of this route's object, never a neighbour's import."""
    marker = re.search(r'["\'`]' + re.escape(route) + r'["\'`]\s*\)\s*\(\s*\{', source)
    if marker is None:
        return None
    # Tokenize a bounded object without executing JS. Strings/comments cannot
    # close the object; nested loaderDeps/staticData/component values are skipped.
    stack, property_name, value_start = ['{'], None, None
    end = min(len(source), marker.end() + 65536)
    for match in _JS_TOKEN.finditer(source, marker.end(), end):
        token = match[0]
        if token.startswith(('//', '/*')):
            continue
        if len(stack) == 1:
            if token in {',', '}'}:
                if property_name == 'loader' and value_start is not None:
                    return _loader_path(source, marker.start(), source[value_start:match.start()])
                property_name, value_start = None, None
            elif property_name is None:
                property_name = token.strip('"\'`')
            elif token == ':' and value_start is None:
                value_start = match.end()
        if token in {'{', '(', '['}:
            stack.append(token)
        elif token in {'}', ')', ']'}:
            if not stack or stack.pop() != {'}': '{', ')': '(', ']': '['}[token]:
                return None
            if not stack:
                return None
    return None


def _asset_url(value, base="https://x.com"):
    try:
        url = urljoin(base, value)
        parsed = urlparse(url)
    except (TypeError, ValueError):
        raise XWebError("X 网页脚本地址结构变化，本次保留游标") from None
    if (parsed.scheme != "https" or parsed.netloc != "abs.twimg.com"
            or not re.fullmatch(r'/x-web/x-web/(?:assets/)?[\w.-]+\.js', parsed.path)
            or parsed.params or parsed.query or parsed.fragment):
        raise XWebError("X 网页脚本地址结构变化，本次保留游标")
    return url


def _page_imports(page):
    """Read exact module URL replacements from this document only."""
    imports = {}
    remaining = _MAX_IMPORT_MAP_BYTES
    for tag in page.select('script[type="importmap"]'):
        raw = tag.string or ""
        remaining -= len(raw.encode("utf-8"))
        if remaining < 0:
            raise XWebError("X 网页脚本映射超过大小预算，本次保留游标")
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            raise XWebError("X 网页脚本映射解析失败，本次保留游标") from None
        if not isinstance(data, dict) or not isinstance(data.get("imports", {}), dict):
            raise XWebError("X 网页脚本映射结构变化，本次保留游标")
        for url, target in data.get("imports", {}).items():
            if url in imports and imports[url] != target:
                raise XWebError("X 网页脚本映射冲突，本次保留游标")
            imports[url] = target
    return imports


class XWebAssets:
    def __init__(self, entry, session, headers, *, page=None):
        self._imports = _page_imports(page) if page is not None else {}
        self.entry = self._resolve(entry)
        self.session, self.headers = session, headers
        self.sources, self.queries = {}, {}
        self._requested = set()
        self._bytes = 0
        self._downloads = asyncio.Semaphore(4)

    def _resolve(self, path, base="https://x.com"):
        # Match once, after resolving against the importing module's real URL.
        # Only selected JS imports are fetched. Cache keys use the final URL.
        url = _asset_url(path, base)
        if url not in self._imports:
            return url
        target = self._imports[url]
        if not isinstance(target, str):
            raise XWebError("X 网页脚本映射结构变化，本次保留游标")
        return _asset_url(target)

    async def load(self, url):
        url = _asset_url(url)
        if url in self.sources:
            return self.sources[url]
        self._requested.add(url)
        if len(self._requested) > _MAX_SCRIPTS:
            raise XWebError("X 网页脚本发现超过预算，本次保留游标")
        with _CACHE_LOCK:
            source = _CACHE.get(url)
            if source is not None:
                _CACHE.move_to_end(url)
        if source is None:
            # No cookies or authenticated page/API responses enter this cache.
            async with self._downloads, self.session.stream("GET", url, headers=self.headers, follow_redirects=False) as response:
                if response.status_code != 200:
                    raise XWebError(f"X 网页脚本获取失败（HTTP {response.status_code}），本次保留游标")
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    chunks.extend(chunk)
                    if len(chunks) > 4 * 1024 * 1024:
                        raise XWebError("X 网页脚本超过大小预算，本次保留游标")
                source = chunks.decode("utf-8")
            with _CACHE_LOCK:
                _CACHE[url] = source
                while len(_CACHE) > 128 or sum(len(s.encode("utf-8")) for s in _CACHE.values()) > _CACHE_BYTES:
                    _CACHE.popitem(last=False)
        self._bytes += len(source.encode("utf-8"))
        if self._bytes > 12 * 1024 * 1024:
            raise XWebError("X 网页脚本发现超过大小预算，本次保留游标")
        self.sources[url] = source
        for query_id, name, providers in _QUERY.findall(source):
            self.queries[name] = (query_id, re.findall(r'(__relay_internal__pv__\w+)\s*:', providers))
        return source

    def imports(self, source, base):
        return list(dict.fromkeys(self._resolve(path, base) for path in _IMPORT.findall(source)))

    async def bootstrap(self):
        source = await self.load(self.entry)
        # Only entry dependencies, not its entire lazy route graph.
        static = _STATIC_IMPORT.findall(source)
        urls = list(dict.fromkeys(self._resolve(path, self.entry) for path in static))
        if len(urls) > _MAX_ENTRY_IMPORTS:
            raise XWebError("X 网页入口依赖结构变化，本次保留游标")
        tasks = [asyncio.create_task(self.load(url)) for url in urls]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def signature_source(self):
        for url, source in list(self.sources.items()):
            for marker in re.finditer(r'["\'`]x-client-transaction-id["\'`]', source):
                imports = re.findall(r'\bimport\s*\(\s*' + _LITERAL, source[max(0, marker.start()-2000):marker.start()])
                if imports:
                    return await self.load(self._resolve(imports[-1], url))
        raise XWebError("X 网页缺少 transaction 资源映射，本次保留游标")

    async def query(self, name):
        if name in self.queries:
            return self.queries[name]
        routes = {"UserByScreenName": "/$username/_profile",
                  "UserOriginalsTimeline": "/$username/_profile/", "UserTweets": "/$username/_profile/all"}
        seed = None
        for url, source in list(self.sources.items()):
            if name in routes:
                path = _route_loader(source, routes[name])
                if path:
                    seed = self._resolve(path, url)
            elif name == "TweetDetail":
                marker = re.search(r'\{\s*preloadConversation\s*:\s*\w+\s*\}\s*=\s*await\s+import\s*\(\s*' + _LITERAL, source)
                if marker:
                    seed = self._resolve(marker[1], url)
            if seed:
                break
        if seed:
            pending, visited = [seed], set(self.sources)
            for _ in range(4):
                next_urls = []
                for url in pending:
                    if url in visited:
                        continue
                    visited.add(url)
                    source = await self.load(url)
                    if name in self.queries:
                        return self.queries[name]
                    next_urls.extend(self.imports(source, url))
                pending = list(dict.fromkeys(u for u in next_urls if u not in visited))
        raise XWebError(f"X 网页操作标识缺失（{name}），请更新网页适配；本次保留游标")
