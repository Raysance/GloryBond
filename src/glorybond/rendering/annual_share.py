"""Render a mobile frame of an already authorised, immutable annual report."""

import base64
import io
import os
import re
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path
from typing import Annotated, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from glorybond.storage import annual_reports as reports


class PageSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    edition: str = Field(pattern=r"^[a-f0-9]{24}$")
    page: int = Field(ge=0, le=12)
    pick: int = Field(ge=0, le=50_000)
    mode: Literal["", "direct", "quiz"]
    answers: list[Annotated[int, Field(ge=0, le=4)]] = Field(max_length=24)
    feedback: Literal["", "answer", "recap"]
    detail: bool
    uncovered: bool
    emphasis: bool
    sound: bool


# Only visual files from the verified report are made available to the renderer.
_VISUAL = re.compile(rb"assets/([0-9a-f]{64})\.(woff2|webp|png|jpeg)")
_MARKER = (25, 197, 135)


def _document(page: bytes, assets: Path, state: PageSelection, folder: Path) -> bytes:
    if f'const shareEdition="{state.edition}";'.encode() not in page:
        raise ValueError("Stale report selection")

    local = folder / "assets"
    # The parent stays 0700. The sandboxed renderer only needs to traverse this
    # subdirectory and read its content-addressed images.
    local.mkdir()
    local.chmod(0o711)

    def stage_media(match):
        name = match[0].decode("ascii").split("/")[1]
        path = assets / name
        if path.is_symlink() or path.stat().st_size > 16_000_000:
            raise ValueError("Unexpected media")
        raw = path.read_bytes()
        if reports.digest(raw) != match[1].decode("ascii"):
            raise ValueError("Invalid media")
        if match[2] != b"woff2":
            dest = local / name
            if not dest.exists():
                dest.write_bytes(raw)
                dest.chmod(0o444)
            return match[0]
        mime = reports.MEDIA[match[2].decode("ascii")].encode("ascii")
        return b"data:" + mime + b";base64," + base64.b64encode(raw)

    # This extra policy only applies to the private render. In particular it
    # cannot make requests to the Web app, open an iframe or load a user URL.
    policy = (
        b'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        b"script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; "
        b"font-src data:; base-uri 'none'; form-action 'none'\">"
        b"<style>*,:before,:after{animation:none!important;transition:none!important}</style>"
    )
    payload = state.model_dump_json().replace("<", r"\u003c").encode()
    html = page.replace(b"<head>", b"<head>" + policy, 1).replace(
        b"<body>",
        b'<body><script id="captureState" type="application/json">'
        + payload
        + b"</script>",
        1,
    )
    return _VISUAL.sub(stage_media, html)


def _capture(root: Path, browser: str):
    opts = {}
    if os.geteuid() == 0:
        # Keep Chromium's sandbox enabled even when the Web service runs as root.
        import pwd

        guest = pwd.getpwnam("nobody")
        opts = {"user": guest.pw_uid, "group": guest.pw_gid, "extra_groups": []}
        os.chown(root / "page.html", guest.pw_uid, guest.pw_gid)
        os.chown(root, guest.pw_uid, guest.pw_gid)
    cmd = [
        browser,
        "--headless",
        "--disable-gpu",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-extensions",
        "--disable-sync",
        "--no-first-run",
        "--no-default-browser-check",
        "--mute-audio",
        "--host-resolver-rules=MAP * ~NOTFOUND",
        "--hide-scrollbars",
        "--force-color-profile=srgb",
        "--force-device-scale-factor=2.5",
        "--window-size=400,842",
        "--virtual-time-budget=400",
        "--disable-software-rasterizer",
        "--disable-webgl",
        "--num-raster-threads=1",
        "--renderer-process-limit=1",
        f"--user-data-dir={root / 'profile'}",
        f"--screenshot={root / 'screen.png'}",
        (root / "page.html").as_uri(),
    ]
    with subprocess.Popen(
        cmd,
        cwd=root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env={"HOME": str(root), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
        **opts,
    ) as proc:
        try:
            if proc.wait(timeout=12):
                raise RuntimeError("Capture failed")
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            raise TimeoutError("Annual screenshot timed out") from None


def _jpeg(path: Path) -> bytes:
    with Image.open(path, formats=["PNG"]) as im:
        if im.size != (1000, 2105) or im.getpixel((2, 2))[:3] != _MARKER:
            raise RuntimeError("Incomplete annual screenshot")
        # Strip off the two CSS pixels that signal paint completion.
        frame = im.crop((0, 5, 1000, 2105)).convert("RGB")
        buf = io.BytesIO()
        frame.save(buf, format="JPEG", quality=92, subsampling=0)
        return buf.getvalue()


def render(release, role, state: PageSelection) -> bytes:
    browser = shutil.which("google-chrome") or shutil.which("chromium")
    if not browser:
        raise RuntimeError("Annual renderer unavailable")
    with tempfile.TemporaryDirectory(prefix="annual-shot-") as folder:
        root = Path(folder).resolve()
        (root / "page.html").write_bytes(
            _document(release.content(role), release.root / "assets", state, root)
        )
        _capture(root, browser)
        return _jpeg(root / "screen.png")
