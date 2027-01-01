"""Build an offline skill or the single-script Agensi edition from a fixed file list."""

import argparse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = (
    "SKILL.md",
    "agents/openai.yaml",
    "references/data.md",
    "assets/example.csv",
    "analytics.py",
    "scripts/__init__.py",
    "scripts/relay.py",
)
MARKET_FILES = ("SKILL.md", "references/data.md", "scripts/relay.py")


def package(destination, agensi=False):
    entries = {}
    for name in MARKET_FILES if agensi else FILES:
        src = "marketplace/guide.md" if agensi and name == "SKILL.md" else name
        entries[name] = (ROOT / src).read_text(encoding="utf-8").encode("utf-8")
    destination.parent.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(destination, "x") as archive:
        for name, text in entries.items():
            entry = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, text, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--agensi", action="store_true", help="Build the marketplace ZIP")
    group.add_argument("--install", action="store_true", help="Also install for the current Codex user")
    args = parser.parse_args()
    default = "Agensi/Relay-Game-Analytics-Free.zip" if args.agensi else "game-analytics.zip"
    out = args.out or ROOT / "dist" / default
    target = Path.home() / ".agents" / "skills" / "game-analytics"
    if args.install and target.exists():
        parser.error(f"Skill already exists at {target}. Left unchanged.")
    try:
        package(out, args.agensi)
    except FileExistsError:
        parser.error("Archive already exists. Pick a new --out path.")
    print(out.resolve())
    if args.install:
        target.mkdir(parents=True, exist_ok=False)
        with zipfile.ZipFile(out) as archive:
            for name in FILES:
                archive.extract(name, target)
        print(target)


if __name__ == "__main__":
    main()
