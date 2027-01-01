"""Build the standalone, text-only game-analytics skill from an explicit allowlist."""

from __future__ import annotations

import argparse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = (
    "SKILL.md",
    "agents/openai.yaml",
    "references/data.md",
    "assets/example.csv",
    "assets/dashboard.html",
    "analytics.py",
    "scripts/__init__.py",
    "scripts/relay.py",
    "scripts/ingest.py",
    "scripts/analysis.py",
    "scripts/models.py",
    "schema.sql",
    "daily.sql",
    "retention.sql",
    "cohorts.sql",
    "balance.sql",
    "funnel.sql",
    "platform_retention.sql",
)


def package(destination):
    parts = [(path, (ROOT / path).read_bytes().replace(b"\r\n", b"\n")) for path in FILES]
    destination.parent.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(destination, "x") as archive:
        for name, text in parts:
            entry = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, text, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "game-analytics.zip")
    parser.add_argument(
        "--install",
        action="store_true",
        help="Also install for the current Codex user, without replacing any existing skill",
    )
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Archive already exists. Pick a new --out path")
    package(args.out)
    print(args.out.resolve())
    if args.install:
        target = Path.home() / ".agents" / "skills" / "game-analytics"
        if target.exists():
            parser.error(f"Skill already exists: {target}. Left unchanged")
        target.mkdir(parents=True, exist_ok=False)
        with zipfile.ZipFile(args.out) as archive:
            for name in FILES:
                archive.extract(name, target)
        print(target)


if __name__ == "__main__":
    main()
