"""Publish only a confirmed campaign's web-facing outputs to the site repository."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from common import is_approval_reference

REMOTE = "https://github.com/Linnnj1207/ecommerce-campaign-automation.git"
BRANCH = "main"


def approved_output_paths(root: Path, proposal: str, version: str) -> list[Path]:
    if not is_approval_reference(proposal, version):
        raise ValueError("活動編號或核准版本格式錯誤")
    media = Path("outputs/素材_2026-12")
    prefix = f"{proposal}_{version}"
    base = [
        Path("outputs/優惠碼_2026-12.txt"),
        Path("outputs/優惠碼設定_2026-12.xlsx"),
        Path("outputs/2026年優惠規劃_更新.xlsx"),
        media / "文案_2026-12.xlsx",
        media / "生圖提示詞_2026-12.md",
        media / "素材_AI回應_2026-12.json",
        media / "成品" / f"{prefix}_方圖.png",
        media / "成品" / f"{prefix}_直圖.png",
    ]
    for path in base:
        if not (root / path).is_file():
            raise FileNotFoundError(f"缺少正式產出：{path}")
    optional = [
        media / f"腳本_{proposal}.md",
        media / "成品" / f"{prefix}_短影音.mp4",
    ]
    return base + [path for path in optional if (root / path).is_file()]


def publish_approved_outputs(
    root: Path, checkout: Path, proposal: str, version: str, *, dry_run: bool = False,
) -> dict:
    def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(checkout), *args],
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"},
            text=True, encoding="utf-8", errors="replace", capture_output=True,
            timeout=120, check=check,
        )

    if git("remote", "get-url", "origin").stdout.strip() != REMOTE:
        raise RuntimeError("GitHub 發布目錄的 origin 與展示頁儲存庫不符")
    paths = approved_output_paths(root, proposal, version)
    outputs = (root / "outputs").resolve()
    worktree = checkout.resolve()
    path_names = [path.as_posix() for path in paths]
    for path in paths:
        if not (root / path).resolve().is_relative_to(outputs):
            raise RuntimeError(f"來源檔案指向 outputs 外部：{path}")
        if not (checkout / path).resolve().is_relative_to(worktree):
            raise RuntimeError(f"發布路徑指向 Git 工作目錄外部：{path}")
    for attempt in range(2):
        git("fetch", "--depth=1", "origin", BRANCH)
        git("reset", "--mixed", "FETCH_HEAD")
        for path in paths:
            destination = checkout / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / path, destination)
        git("add", "--force", "--", *path_names)
        fields = git("diff", "--cached", "--name-status", "--no-renames", "-z").stdout.split("\0")[:-1]
        staged = [{"status": status, "path": path} for status, path in zip(fields[::2], fields[1::2])]
        if any(entry["path"] not in path_names or entry["status"] not in {"A", "M"} for entry in staged):
            raise RuntimeError("Git 暫存區出現未允許發布的檔案")
        if dry_run:
            return {"published": False, "dry_run": True, "changes": staged}
        if not staged:
            return {"published": False, "reason": "unchanged"}
        git(
            "-c", "user.name=lumi automation",
            "-c", "user.email=lumi-automation@users.noreply.github.com",
            "commit", "-m", f"Publish approved campaign {proposal} {version}",
        )
        pushed = git("push", "origin", f"HEAD:refs/heads/{BRANCH}", check=False)
        if pushed.returncode == 0:
            return {"published": True, "commit": git("rev-parse", "HEAD").stdout.strip()}
        if attempt or not any(reason in pushed.stderr for reason in ("fetch first", "non-fast-forward")):
            raise RuntimeError("GitHub 拒絕核准產出推送，請檢查授權或分支規則。")
    raise RuntimeError("GitHub 同步未完成")
