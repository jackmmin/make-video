"""Rewrite README.md with the latest commits of the remote branch (origin/main).

Run after pushing:  py scripts/update_readme.py   then commit README.md and push again.
README refresh commits themselves are left out of the list (they would only list each other).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRANCH = "origin/main"
COUNT = 5
README_SUBJECT = "README 커밋 이력 갱신"
LEGACY_README_SUBJECTS = {"Update README commit history"}  # earlier English subject


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout.strip()


def repo_url() -> str:
    url = git("remote", "get-url", "origin")
    if url.startswith("git@"):
        url = "https://" + url[4:].replace(":", "/", 1)
    return url.removesuffix(".git")


def main() -> None:
    git("fetch", "--quiet", "origin")
    sep = "\x1f"
    lines = git("log", BRANCH, "-n", str(COUNT * 4), "--date=short", f"--format=%H{sep}%h{sep}%ad{sep}%s").splitlines()
    commits = [line.split(sep) for line in lines]
    commits = [c for c in commits if c[3] != README_SUBJECT and c[3] not in LEGACY_README_SUBJECTS][:COUNT]

    url = repo_url()
    rows = "\n".join(
        f"| {date} | {subject.replace('|', '&#124;')} | [`{short}`]({url}/commit/{full}) |"
        for full, short, date, subject in commits
    )
    text = (
        "# make-video\n\n"
        f"## 최근 커밋 {len(commits)}개\n\n"
        "| 날짜 | 내용 | 커밋 |\n|---|---|---|\n"
        f"{rows}\n\n"
        f"이전 이력은 [전체 커밋 목록]({url}/commits/main)에서 볼 수 있습니다.\n"
    )
    (ROOT / "README.md").write_text(text, encoding="utf-8", newline="\n")
    print(f"README.md updated with {len(commits)} commits")


if __name__ == "__main__":
    main()
