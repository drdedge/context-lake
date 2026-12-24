#!/usr/bin/env python3
"""Copy the note-taking, curation and trace skills into LangSmith Context Hub.

Sends only the files under plugin/skills. They are generic instructions: no notes, facts, pages or briefing from
the lake are read or sent, so nothing private-side can reach LangSmith this way.

ecl-baseline and ecl-contribute are left out. They read people's mail and files, and an agent run from LangSmith would
copy what it reads into its traces. ecl-librarian is left out because it reads the lake itself.

Needs `pip install "langsmith>=0.7.35"` and LANGSMITH_API_KEY.
  python plugin/langsmith/push_skills.py --dry-run
  python plugin/langsmith/push_skills.py
"""

from __future__ import annotations

import argparse
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"
NOT_FOR_LANGSMITH = {"ecl-baseline", "ecl-contribute", "ecl-librarian"}


def skill_files(skill_dir: Path) -> dict[str, str]:
    """Every file of one skill, keyed by its path inside the skill."""
    return {
        path.relative_to(skill_dir).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(skill_dir.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Copy the assistant skills into LangSmith Context Hub.")
    parser.add_argument("--dry-run", action="store_true", help="list what would be sent, and send nothing")
    args = parser.parse_args(argv)
    skills = {d.name: skill_files(d) for d in sorted(SKILLS_DIR.iterdir()) if (d / "SKILL.md").is_file() and d.name not in NOT_FOR_LANGSMITH}

    if args.dry_run:
        for name, files in skills.items():
            print(f"would push {name}: {', '.join(files)}")
        return 0

    from langsmith import Client
    from langsmith.schemas import FileEntry

    client = Client()
    for name, files in skills.items():
        print(client.push_skill(name, files={path: FileEntry(content=text) for path, text in files.items()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
