"""Lazily refreshed personal game views. No service or polling at import or startup."""

import asyncio
import logging
import time
import zlib
from collections import OrderedDict

from glorybond.features.game.annual_questions import Snapshot
from glorybond.storage.annual_reports import load_projection, save_projection

log = logging.getLogger(__name__)


class View:
    def __init__(self, release, role, reader_factory, capacity):
        self.release = release
        self.role = role
        self.reader_factory = reader_factory
        self.reader = None
        self.data = None
        self.capacity = capacity
        self.checked = self.loaded = 0.0
        self.task = None

    def _restore(self):
        try:
            saved = load_projection(self.release, self.role)
            if saved:
                obj, age = saved
                if 0 <= age <= 21600:
                    return Snapshot.restore(obj), age
        except (OSError, ValueError, KeyError, TypeError, EOFError, zlib.error):
            log.warning("annual_projection_discarded")
        return None

    def _build(self):
        games = self.reader.query()
        return Snapshot(games, self.reader.powers(games))

    async def get(self, force=False):
        if not self.task or self.task.done():
            self.task = asyncio.create_task(self._refresh(force))
        task = self.task
        # A closing tab cannot cancel an in-flight refresh shared with other readers.
        view = await asyncio.shield(task)
        if force and time.monotonic() - self.loaded > 5:
            return await self.get(True)
        return view

    async def _refresh(self, force):
        if self.reader is None:
            self.reader = await asyncio.to_thread(self.reader_factory)
        if self.data is None and not force:
            saved = await asyncio.to_thread(self._restore)
            if saved:
                self.data, age = saved
                self.loaded = time.monotonic() - age
                self.checked = self.loaded
        now = time.monotonic()
        if self.data and (
            now - self.loaded < 5 or not force and now - self.checked < 15
        ):
            return self.data
        async with self.capacity:
            if (
                not self.data
                or force
                or now - self.loaded >= 21600
                or self.data.marker != await asyncio.to_thread(self.reader.latest)
            ):
                obj = await asyncio.to_thread(self._build)
                self.loaded = time.monotonic()
                self.data = obj
                try:
                    await asyncio.to_thread(
                        save_projection, self.release, self.role, obj.export()
                    )
                except OSError:
                    log.warning("annual_cache_not_saved")
            self.checked = time.monotonic()
        return self.data


class Views:
    """Small bounded LRU. Limit expensive archive reads on shared hosts."""

    def __init__(self, limit=4):
        self.entries = OrderedDict()
        self.limit = limit
        self.capacity = asyncio.Semaphore(1)
        self.warm = {}

    def open(self, release, role, reader):
        if role.binding not in self.entries:
            while len(self.entries) >= self.limit:
                key = next(
                    (k for k, v in self.entries.items() if not v.task or v.task.done()),
                    None,
                )
                if not key:
                    raise BlockingIOError("All projections busy")
                self.entries.pop(key)
            self.entries[role.binding] = View(release, role, reader, self.capacity)
        self.entries.move_to_end(role.binding)
        return self.entries[role.binding]

    def prepare(self, view):
        key = view.role.binding
        if key in self.warm or view.data and time.monotonic() - view.checked < 15:
            return

        async def run():
            try:
                await view.get()
            except Exception as exc:  # noqa: BLE001 - prefetch must not affect the report
                log.warning("annual_prefetch_failed kind=%s", type(exc).__name__)
            finally:
                self.warm.pop(key, None)

        self.warm[key] = asyncio.create_task(run())
