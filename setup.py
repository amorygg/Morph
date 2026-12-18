"""Interactive selective setup wizard for Morph.

Lets users choose ONLY the tool packs they want to download and install
(e.g., PDF only, Images only, MP4 to MP3 / FFmpeg only, or a custom mix)
so they never download heavy libraries they don't use.

Usage:
    python setup.py                         # Interactive checklist
    python setup.py --list                  # Show available packs & status
    python setup.py --packs pdf,images      # Non-interactive install
    python setup.py --packs core,ffmpeg     # Minimal MP4->MP3 / media install
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"


def _venv_python() -> Path:
    if os.name == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def ensure_venv() -> Path:
    py = _venv_python()
    if not py.exists():
        print("Creating local virtual environment (.venv)...")
        subprocess.check_call([sys.executable, "-m", "venv", str(VENV_DIR)])
    return py


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Morph selective setup wizard — install only the tools you use.")
    parser.add_argument("--list", action="store_true", help="List available feature packs and exit.")
    parser.add_argument(
        "--packs",
        type=str,
        default="",
        help="Comma-separated pack IDs to install non-interactively (e.g. pdf,images,ffmpeg). Core is always included.",
    )
    parser.add_argument("--all", action="store_true", help="Install all Python packs (excludes heavy optional CLIs unless listed).")
    args = parser.parse_args(argv)

    # Import pack catalog (uses stdlib only so it works before any pip installs!)
    sys.path.insert(0, str(ROOT))
    from morph.packs import FEATURE_PACKS, PACKS_BY_ID, install_packs, is_pack_installed

    if args.list:
        print("\nMorph Feature Packs:\n")
        for idx, p in enumerate(FEATURE_PACKS, 1):
            status = "[installed]" if is_pack_installed(p) else "[not installed]"
            req = " (required)" if p.required else ""
            print(f"  {idx:2d}. {p.id:<13} {status:<15} {p.size_hint:<8} {p.name}{req}")
            print(f"      {p.description}")
        print("\nExample: python setup.py --packs pdf,images,ffmpeg\n")
        return 0

    chosen_ids: list[str] = ["core"]

    if args.all:
        chosen_ids = [p.id for p in FEATURE_PACKS if p.category == "Python Pack"]
    elif args.packs:
        for raw in args.packs.split(","):
            pid = raw.strip().lower()
            if pid == "all":
                chosen_ids = [p.id for p in FEATURE_PACKS]
                break
            if pid in PACKS_BY_ID and pid not in chosen_ids:
                chosen_ids.append(pid)
            elif pid:
                print(f"Warning: unknown pack '{pid}' (run `python setup.py --list` to see valid IDs).")
    else:
        print("\n============================================================")
        print("  Morph Selective Setup — Pick only the tools you want")
        print("============================================================\n")
        for idx, p in enumerate(FEATURE_PACKS, 1):
            mark = "*" if p.default_selected else " "
            status = "installed" if is_pack_installed(p) else p.size_hint
            print(f"  [{idx:2d}] {mark} {p.name} ({p.id})  —  {status}")
            print(f"         {p.description}")

        print("\n  * = recommended lightweight default pack")
        print("  Enter pack numbers or IDs separated by commas (e.g. 2,3,8 or pdf,ffmpeg)")
        print("  Press Enter for recommended defaults, or type 'all' for everything.\n")
        try:
            raw = input("  Select packs to install: ").strip()
        except EOFError:
            raw = ""

        if not raw:
            chosen_ids = [p.id for p in FEATURE_PACKS if p.default_selected]
        elif raw.lower() == "all":
            chosen_ids = [p.id for p in FEATURE_PACKS]
        else:
            for token in raw.replace(" ", ",").split(","):
                t = token.strip().lower()
                if not t:
                    continue
                if t.isdigit():
                    i = int(t)
                    if 1 <= i <= len(FEATURE_PACKS):
                        pid = FEATURE_PACKS[i - 1].id
                        if pid not in chosen_ids:
                            chosen_ids.append(pid)
                elif t in PACKS_BY_ID and t not in chosen_ids:
                    chosen_ids.append(t)

    venv_py = ensure_venv()
    print(f"\nInstalling packs into .venv: {', '.join(chosen_ids)}\n")

    def _print_progress(pct: int, msg: str) -> None:
        print(f"  [{pct:3d}%] {msg}", flush=True)

    succeeded, errors = install_packs(chosen_ids, python_exe=str(venv_py), progress_cb=_print_progress)

    print("\nSetup finished.")
    if succeeded:
        print(f"  Ready packs: {', '.join(succeeded)}")
    if errors:
        print("  Notes / warnings:")
        for e in errors:
            print(f"   - {e}")

    print("\nLaunch Morph with:")
    if os.name == "nt":
        print(r"  .\.venv\Scripts\python.exe run.py")
        print(r"  Or create a Windows Desktop/Start Menu shortcut: .\create-shortcut.ps1")
    else:
        print("  ./.venv/bin/python run.py")
    print()
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
