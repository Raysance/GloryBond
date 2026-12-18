"""Check the private bundle and optionally prepare read-only views; never send a message."""

import argparse
import datetime as dt
import json
import os
import re
import time
from pathlib import Path

from glorybond.apps.web.runtime_config import RUNTIME, load_shared_config
from glorybond.config.players import load_players
from glorybond.features.game.annual_battles import match_book
from glorybond.features.game.annual_questions import Snapshot, run_query
from glorybond.features.game.annual_summary import season
from glorybond.storage import annual_reports as reports
from glorybond.storage.annual_archive import CN, AnnualArchive


def verify(release, players):
    keys = {reports.role_id(row): k for k, row in players.items()}
    assets = set()
    for tag in release.profiles:
        role = release.role(players, keys[tag])
        page = release.content(role).decode()
        assets.update(re.findall(r"assets/([0-9a-f]{64}\.[a-z0-9]+)", page))
    for name in assets:
        path = release.root / "assets" / name
        if (
            not reports.ASSET.fullmatch(name)
            or path.is_symlink()
            or reports.digest(path.read_bytes()) != name[:64]
        ):
            raise ValueError("Invalid asset")
    print(
        "Verified",
        len(release.profiles),
        "reports and",
        len(assets),
        "assets",
        flush=True,
    )


def prepare(release, players, values, *, missing_only=False):
    failures = []
    done = 0
    for key, row in players.items():
        if reports.role_id(row) not in release.profiles:
            continue
        done += 1
        role = release.role(players, key)
        start = time.monotonic()
        if missing_only and reports.load_projection(release, role):
            continue
        try:
            reader = AnnualArchive(
                RUNTIME.nbot_root,
                values,
                key,
                os.environ["HOK_CHAT_READONLY_DSN"],
                annual_grant=role.annual_grant,
            )
            games = reader.query()
            view = Snapshot(games, reader.powers(games))
            reports.save_projection(release, role, view.export())
            checked, _ = reports.load_projection(release, role)
            restored = Snapshot.restore(checked)
            totals = run_query(
                restored.full,
                "SELECT count(*),sum(win),sum(mvp),sum(friends>0) FROM games",
            )["rows"][0]
            report = json.loads(
                release.content(role)
                .split(b'<script type="application/json" id="data">', 1)[1]
                .split(b"</script>", 1)[0]
            )
            same = totals == tuple(
                report["summary"][k] for k in ("n", "w", "mvp", "mates")
            )
            print(
                f"View {done}: {len(games)} games, {view.coverage} evaluated, snapshot matches={same}, {time.monotonic() - start:.2f}s",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001 - continue independent roles without logging private rows
            failures.append((done, type(exc).__name__))
            print("View failed", done, type(exc).__name__, flush=True)
    if failures:
        raise RuntimeError(f"Unable to cache {len(failures)} report(s)")


def export_inputs(values, players, identity_file, output):
    """Read one fixed roster and cutoff. No raw matches, account IDs or links in a page."""
    identities = json.loads(identity_file.read_bytes())
    cutoff = dt.datetime.now(CN)
    output.mkdir(mode=0o700, parents=True)
    selected = {}
    keys = {}
    grants = {}
    for player_key, person in players.items():
        tag = reports.role_id(person)
        if tag not in identities:
            continue
        role = identities[tag]
        grant = ""
        if not (person["personal_report"] and person["ai_chat"]):
            if role.get("annualOnly") is not True:
                continue
            grant = reports.annual_grant(player_key, person)
        reader = AnnualArchive(
            RUNTIME.nbot_root,
            values,
            player_key,
            os.environ["HOK_CHAT_READONLY_DSN"],
            annual_grant=grant,
        )
        rows = reader.query(through=cutoff)
        if not rows:
            continue
        data = season(person["nickname"], rows, cutoff)
        data["battles"] = match_book(rows, reader.powers(rows))
        data.update(
            {
                k: role[k]
                for k in ("gameName", "gameAvatar", "gameNameAsOf", "quote")
                if k in role
            }
        )
        if not data.get("gameName") or not data.get("quote"):
            raise ValueError("A verified game name and a hero quote are required")
        selected[tag] = person["nickname"]
        keys[tag] = player_key
        if grant:
            grants[tag] = grant
        (output / (tag + ".json")).write_text(
            json.dumps(data, ensure_ascii=False, default=float, allow_nan=False)
        )
    if not selected or load_players(load_shared_config()["StaticVariables"]) != players:
        raise ValueError("Empty or stale roster")
    index = {"roster": reports.roster_hash(players), "profiles": selected, "keys": keys}
    if grants:
        index["annualGrants"] = grants
    (output / "index.json").write_text(json.dumps(index, ensure_ascii=False))
    print("Prepared", len(selected), "reports")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--missing-only", action="store_true")
    parser.add_argument("--export-inputs", type=Path)
    parser.add_argument("--identities", type=Path)
    args = parser.parse_args()
    if bool(args.identities) != bool(args.export_inputs) or (
        args.export_inputs and args.prepare
    ):
        parser.error(
            "--export-inputs requires --identities and runs separately from --prepare"
        )
    os.umask(0o077)
    values = load_shared_config()["StaticVariables"]
    players = load_players(values)
    if args.export_inputs:
        export_inputs(values, players, args.identities, args.export_inputs)
        return
    release = reports.bundle(RUNTIME.data_dir, players)
    verify(release, players)
    if args.prepare:
        prepare(release, players, values, missing_only=args.missing_only)


if __name__ == "__main__":
    main()
