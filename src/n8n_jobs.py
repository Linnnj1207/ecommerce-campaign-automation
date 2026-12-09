"""Present the fixed demo jobs to a local n8n instance over loopback."""
from __future__ import annotations

import base64
import csv
import hmac
import json
import os
import socket
import subprocess
import sys
import tempfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from pathlib import Path
from shutil import copyfile
from urllib.parse import parse_qs, urlsplit


class JobsServer(HTTPServer):
    def server_bind(self):
        if sys.platform == "win32":
            self.allow_reuse_address = False
            self.allow_reuse_port = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

ROOT = Path(__file__).resolve().parents[1]
JOBS = {
    "/jobs/proposal": (
        ["src/proposal_gen.py", "--month", "2026-12", "--from-json",
         "data/AI回應/提案_審查修訂_2026-12.json", "--out", "outputs/提案_2026-12_毛利重算.csv"],
        "outputs/提案_2026-12_毛利重算.csv",
    ),
    "/jobs/coupon-report": (["src/coupon_report.py", "--month", "2026-10"], "outputs/優惠碼成效_2026-10.xlsx"),
    "/jobs/ads-report": (
        ["src/weekly_report.py", "--today", "2026-11-27"],
        "outputs/投廣週報_2026-11-16_2026-11-22.xlsx",
    ),
    "/jobs/replay": (["run_all.py"], "outputs/展示首頁.html"),
    "/jobs/coupon-gen": (["src/coupon_gen.py", "--proposals", "data/提案_2026-12_AI草稿.csv"],
                         "outputs/優惠碼設定_2026-12.xlsx"),
    "/jobs/creative-copy": (
        ["src/creative_gen.py", "copy", "--month", "2026-12",
         "--proposals", "data/提案_2026-12_AI草稿.csv", "--from-json",
         "outputs/素材_2026-12/素材_AI回應_2026-12.json"],
        "outputs/素材_2026-12/文案_2026-12.xlsx",
    ),
    "/jobs/dashboard-data": (
        ["src/dashboard_data.py", "outputs/投廣週報_2026-11-16_2026-11-22.xlsx",
         "data/2026年優惠規劃.xlsx", "data/官網訂單匯出_20261001-20261127.csv",
         "outputs/儀表板資料.json"],
        "outputs/儀表板資料.json",
    ),
    "/jobs/dashboard-index": (["src/demo_index.py"], "outputs/展示首頁.html"),
    "/jobs/creative-compose": (["src/creative_gen.py", "compose", "--month", "2026-12",
                                "--proposals", "data/提案_2026-12_AI草稿.csv"], "outputs/素材_2026-12/成品"),
    "/jobs/creative-video": (["src/creative_gen.py", "video", "--month", "2026-12",
                              "--proposals", "data/提案_2026-12_AI草稿.csv"], "outputs/素材_2026-12/成品"),
}
PROPOSALS = ROOT / "data" / "提案_2026-12_AI草稿.csv"
OUTPUTS = {
    "① 12 月活動提案": ["outputs/提案_2026-12_毛利重算.csv"],
    "② 12 月優惠碼": ["outputs/優惠碼_2026-12.txt", "outputs/優惠碼設定_2026-12.xlsx"],
    "③ 10 月優惠碼成效": ["outputs/優惠碼成效_2026-10.xlsx"],
    "④ 12 月文案素材與短影音": ["outputs/素材_2026-12/文案_2026-12.xlsx", "outputs/素材_2026-12/成品"],
    "本機儀表板": ["outputs/儀表板資料.json", "outputs/展示首頁.html"],
    "⑤ 11/16–11/22 投廣週報": ["outputs/投廣週報_2026-11-16_2026-11-22.xlsx", "outputs/投廣週報_主管摘要_2026-11-16.md"],
}


def approval_status() -> dict:
    """R05、R08：列出提案審核狀態，只有「審核通過」才往下產碼與做素材。"""
    with open(PROPOSALS, encoding="utf-8-sig") as f:
        rows = [{"提案": r["提案編號"], "活動": r["活動名稱"], "審核狀態": r["審核狀態"]} for r in csv.DictReader(f)]
    approved = [r for r in rows if r["審核狀態"] == "審核通過"]
    return {"approved_count": len(approved), "approved": approved,
            "blocked": [r for r in rows if r["審核狀態"] != "審核通過"]}


def outputs_summary() -> dict:
    """五項驗收產出：檔案是否存在、更新時間；成品資料夾列出檔名。"""
    out = {}
    for title, paths in OUTPUTS.items():
        items = []
        for p in paths:
            fp = ROOT / p
            if fp.is_dir():
                files = sorted(x.name for x in fp.iterdir() if x.is_file())
                items.append({"path": p, "files": files, "count": len(files)})
            else:
                items.append({"path": p, "exists": fp.is_file(),
                              "updated": datetime.fromtimestamp(fp.stat().st_mtime).strftime("%Y-%m-%d %H:%M") if fp.is_file() else None})
        out[title] = items
    codes = ROOT / "outputs" / "優惠碼_2026-12.txt"
    out["12 月優惠碼字串"] = codes.read_text(encoding="utf-8").strip() if codes.is_file() else ""
    return out


INFO = {"/jobs/approval-status": approval_status, "/jobs/outputs": outputs_summary}
APPROVAL_JOBS = {"/jobs/coupon-gen", "/jobs/creative-copy", "/jobs/creative-compose", "/jobs/creative-video"}
APPROVAL_PUBLISH = "/jobs/publish-approved-outputs"
DESIGN_IMAGE = "/jobs/design-image"
IMAGE_MAX_BYTES = 5 * 1024 * 1024
CREATIVE_DIR = Path("素材_2026-12")


def run_approval_job(path, params, image_request=None):
    """Generate from a fresh master snapshot and enforce the exact approved version."""
    from common import is_approval_reference
    from master_sheet import KEY, _from_public

    proposal = params.get("proposal", [""])[0]
    version = params.get("version", [""])[0].lower()
    if set(params) - {"proposal", "version"}:
        return 400, {"error": "invalid_approval_parameters"}
    if not is_approval_reference(proposal, version):
        return 400, {"error": "invalid_approval_reference"}

    sheet_id = os.environ.get("LUMI_APPROVAL_SHEET_ID")
    if not sheet_id:
        return 503, {"error": "approval_master_not_configured"}
    master = _from_public(sheet_id, os.environ.get("LUMI_SHEET_GID", ""))
    rows = master.set_index(KEY)
    if (proposal not in rows.index or rows.at[proposal, "審核狀態"] != "審核通過"
            or rows.at[proposal, "核准版本"].lower() != version):
        return 409, {"error": "approval_version_not_current", "proposal": proposal, "version": version}

    output_root = ROOT / "outputs"
    if path == DESIGN_IMAGE:
        return design_image(master, proposal, version, image_request)
    if path == APPROVAL_PUBLISH:
        from publish_approved_outputs import publish_approved_outputs

        checkout = ROOT.parent / "work" / "n8n-state" / "approved-outputs-publisher"
        result = publish_approved_outputs(ROOT, checkout, proposal, version)
        return 200, {"job": path, "proposal": proposal, "version": version, **result}

    args, _ = JOBS[path]
    args = list(args)
    if path in {"/jobs/creative-compose", "/jobs/creative-video"}:
        args += ["--id", proposal]
    if path == "/jobs/creative-copy":
        from creative_gen import parse_json_any

        saved = ROOT / args[args.index("--from-json") + 1]
        drafts = parse_json_any(saved.read_text(encoding="utf-8"))
        if not any(draft.get("提案編號") == proposal for draft in drafts):
            from master_sheet import env

            if not (env("GEMINI_API_KEY") or env("GOOGLE_API_KEY")):
                return 409, {"error": "creative_draft_or_gemini_key_required", "proposal": proposal}
            args = args[:args.index("--from-json")]

    with tempfile.TemporaryDirectory(prefix="lumi-approval-") as temp:
        snapshot = Path(temp) / "master.csv"
        master.to_csv(snapshot, index=False, encoding="utf-8-sig")
        if path == "/jobs/creative-compose":
            # The GitHub generator accepts --id for video, but uses CSV rows for compose.
            with PROPOSALS.open(encoding="utf-8-sig", newline="") as source:
                proposals = csv.DictReader(source)
                fields = proposals.fieldnames
                selected = next((row for row in proposals if row["提案編號"] == proposal), None)
            if selected is None:
                return 409, {"error": "approved_proposal_missing_from_source", "proposal": proposal}
            scoped = Path(temp) / "proposal.csv"
            with scoped.open("w", encoding="utf-8-sig", newline="") as target:
                writer = csv.DictWriter(target, fieldnames=fields)
                writer.writeheader()
                writer.writerow(selected)
            args[args.index("--proposals") + 1] = str(scoped)
        if path == "/jobs/coupon-gen":
            job_result = Path(temp) / "coupons.json"
            args += ["--job-result", str(job_result)]
        result = subprocess.run(
            [sys.executable, *args, "--master", str(snapshot)], cwd=ROOT, timeout=480,
            check=False,
        )
        if result.returncode == 0 and path == "/jobs/coupon-gen":
            data = json.loads(job_result.read_text(encoding="utf-8"))
            coupon = next((row for row in data["codes"] if row["提案"] == proposal), None)
            skipped = next((row for row in data["skipped"] if row["提案"] == proposal), None)
            return 200, {
                "job": path, "proposal": proposal, "version": version,
                "coupon": coupon, "coupon_skip_reason": skipped["原因"] if skipped else "",
            }
    if result.returncode:
        return 500, {"error": "job_failed", "job": path, "exit_code": result.returncode}
    payload = {"job": path, "proposal": proposal, "version": version}
    if path == "/jobs/creative-video":
        payload["video_exists"] = (
            output_root / CREATIVE_DIR / "成品" / f"{proposal}_{version}_短影音.mp4"
        ).is_file()
    return 200, payload


def design_image(master, proposal, version, request):
    from PIL import Image, ImageOps, UnidentifiedImageError
    from creative_gen import apply_versions, check_fonts, compose_one, find_image, load_approved
    from publish_approved_outputs import publish_approved_outputs

    action, kind = request.get("action"), request.get("kind")
    if action not in {"download", "upload", "restore"} or kind not in {"方圖", "直圖"}:
        return 400, {"error": "invalid_image_request"}
    folder = ROOT / "outputs" / CREATIVE_DIR
    filename = f"{proposal}_{version}_{kind}.png"
    stem = Path(filename).stem
    revision_path = folder / "版本紀錄" / f"{stem}.json"
    revision_state = (json.loads(revision_path.read_text(encoding="utf-8")) if revision_path.is_file()
                      else {"current": 1, "previous": 1, "highest": 1})
    if action == "download":
        ref = {"提案編號": proposal, "核准版本": version}
        source = find_image(folder / "原圖", ref, kind)
        if source is None or (version != "v1" and source.stem != Path(filename).stem):
            return 404, {"error": "original_missing"}
        if source.stat().st_size > IMAGE_MAX_BYTES:
            return 413, {"error": "image_too_large"}
        download_name = f"{stem}_V{revision_state['current']}{source.suffix}"
        return 200, {"filename": download_name, "image": base64.b64encode(source.read_bytes()).decode("ascii")}

    if action == "upload":
        try:
            payload = request.get("image")
            if not isinstance(payload, str):
                return 400, {"error": "invalid_image"}
            data = base64.b64decode(payload, validate=True)
            if not data or len(data) > IMAGE_MAX_BYTES:
                return 413, {"error": "image_too_large"}
            with Image.open(BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
                if image.width * image.height > 24_000_000 or getattr(image, "n_frames", 1) != 1:
                    return 400, {"error": "unsupported_image_dimensions"}
                original = ImageOps.exif_transpose(image).convert("RGB")
        except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError):
            return 400, {"error": "invalid_image"}

    with tempfile.TemporaryDirectory(prefix="lumi-design-") as tmp:
        stage = Path(tmp)
        picture_dir = stage / "outputs" / CREATIVE_DIR
        source = picture_dir / "原圖" / filename
        result = picture_dir / "成品" / filename
        source.parent.mkdir(parents=True)
        result.parent.mkdir(parents=True)
        revision = revision_state["previous"] if action == "restore" else revision_state["highest"] + 1
        revision_filename = f"{stem}_V{revision}.png"
        if action == "restore":
            saved = tuple(folder / name / "版本" / revision_filename for name in ("原圖", "成品"))
            previous = saved if revision != revision_state["current"] and all(path.is_file() for path in saved) else (
                previous_design_image(folder, proposal, version, kind)
            )
            if previous is None:
                return 404, {"error": "previous_image_missing"}
            copyfile(previous[0], source)
            copyfile(previous[1], result)
        else:
            master_path = stage / "master.csv"
            master.to_csv(master_path, index=False, encoding="utf-8-sig")
            rows, _ = load_approved(PROPOSALS, "2026-12", str(master_path))
            approved = apply_versions(rows, None)
            approved = approved.loc[approved["提案編號"] == proposal]
            if len(approved) != 1:
                return 409, {"error": "approved_proposal_missing_from_source"}
            original.save(source)
            if source.stat().st_size > IMAGE_MAX_BYTES:
                return 413, {"error": "image_too_large"}
            check_fonts()
            composed, _ = compose_one(approved.iloc[0].to_dict(), kind, source.parent)
            composed.save(result)
        for staged in (source, result):
            copyfile(staged, staged.with_name(revision_filename))
        published = publish_approved_outputs(
            stage, ROOT.parent / "work" / "n8n-state" / "approved-outputs-publisher",
            proposal, version, image_kind=kind, image_revision=revision,
        )
        live_paths = [folder / path.parent.name / filename for path in (source, result)]
        staged_paths = (source, result)
        changed = revision != revision_state["current"] or any(
            not live.is_file() or live.read_bytes() != staged.read_bytes()
            for live, staged in zip(live_paths, staged_paths)
        )
        if changed:
            stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
            for live, staged in zip(live_paths, staged_paths):
                live.parent.mkdir(parents=True, exist_ok=True)
                if live.is_file():
                    archive = live.parent / "歷史"
                    archive.mkdir(exist_ok=True)
                    copyfile(live, archive / f"{live.stem}_{stamp}.png")
                    previous = live.parent / "版本" / f"{stem}_V{revision_state['current']}.png"
                    previous.parent.mkdir(exist_ok=True)
                    if not previous.is_file():
                        copyfile(live, previous)
                replacement = live.with_suffix(".tmp")
                copyfile(staged, replacement)
                replacement.replace(live)
        for staged in (source, result):
            archive = folder / staged.parent.name / "版本"
            archive.mkdir(parents=True, exist_ok=True)
            copyfile(staged, archive / revision_filename)
        new_state = {
            "current": revision,
            "previous": revision_state["current"] if changed or action == "upload" else revision_state["previous"],
            "highest": max(revision_state["highest"], revision),
        }
        revision_path.parent.mkdir(parents=True, exist_ok=True)
        revision_tmp = revision_path.with_suffix(".tmp")
        revision_tmp.write_text(json.dumps(new_state), encoding="utf-8")
        revision_tmp.replace(revision_path)
    return 200, {"filename": revision_filename, "revision": revision, **published}


def previous_design_image(folder, proposal, version, kind):
    """Return the latest original and composed image archived together."""
    stem = f"{proposal}_{version}_{kind}"
    originals = folder / "原圖" / "歷史"
    results = folder / "成品" / "歷史"
    date_format = "%Y%m%d%H%M%S%f"
    for old_result in sorted(results.glob(f"{stem}_*.png"), reverse=True):
        suffix = old_result.stem.removeprefix(stem + "_")
        old_source = originals / old_result.name
        if old_source.is_file():
            return old_source, old_result
        # Uploads before paired archives gave the two copies separate timestamps.
        try:
            finished = datetime.strptime(suffix, date_format)
            earlier = [path for path in originals.glob(f"{stem}_*.png")
                       if 0 <= (finished - datetime.strptime(
                           path.stem.removeprefix(stem + "_"), date_format)).total_seconds() < 1]
        except ValueError:
            continue
        if earlier:
            return max(earlier), old_result
    if version == "v1":
        legacy = tuple(folder / name / f"{proposal}_{kind}.png" for name in ("原圖", "成品"))
        current = folder / "成品" / f"{stem}.png"
        if current.is_file() and all(path.is_file() for path in legacy):
            if current.read_bytes() != legacy[1].read_bytes():
                return legacy
    return None


class JobsHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self.respond(200, {"ready": True})
        else:
            self.respond(404, {"error": "unknown_route"})

    def do_POST(self):
        expected = self.server.job_token.encode("utf-8")
        received = self.headers.get("X-Lumi-Job-Token", "").encode("utf-8")
        if not hmac.compare_digest(expected, received):
            self.respond(401, {"error": "invalid_job_token"})
            return
        route = urlsplit(self.path)
        if route.path == DESIGN_IMAGE:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 7 * 1024 * 1024 or self.headers.get("Transfer-Encoding"):
                    self.respond(413, {"error": "image_too_large"})
                    return
                request = json.loads(self.rfile.read(length))
                if not isinstance(request, dict):
                    raise ValueError("expected JSON object")
                status, payload = run_approval_job(route.path, parse_qs(route.query), request)
                self.respond(status, payload)
            except (ValueError, UnicodeError):
                self.respond(400, {"error": "invalid_image_request"})
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                print(f"Design image job failed: {error}", file=sys.stderr, flush=True)
                self.respond(500, {"error": "image_job_failed"})
            return
        if self.headers.get("Content-Length", "0") != "0" or self.headers.get("Transfer-Encoding"):
            self.respond(400, {"error": "job_body_not_supported"})
            return
        if route.path in APPROVAL_JOBS | {APPROVAL_PUBLISH} and route.query:
            try:
                status, payload = run_approval_job(route.path, parse_qs(route.query))
                self.respond(status, payload)
            except subprocess.TimeoutExpired:
                self.respond(504, {"error": "job_timed_out"})
            except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
                print(f"Approval job failed: {error}", file=sys.stderr, flush=True)
                self.respond(500, {"error": "approval_job_failed"})
            return
        if self.path in INFO:
            try:
                self.respond(200, INFO[self.path]())
            except Exception as e:  # noqa: BLE001
                self.respond(500, {"error": "info_failed", "detail": str(e)})
            return
        job = JOBS.get(self.path)
        if not job:
            self.respond(404, {"error": "unknown_job"})
            return
        if self.path in {"/jobs/coupon-gen", "/jobs/creative-copy", "/jobs/creative-compose", "/jobs/creative-video"}:
            if not approval_status()["approved_count"]:
                self.respond(409, {"error": "no_approved_proposals"})
                return
        args, output = job
        target = ROOT / output
        before = {p.name: p.stat().st_mtime_ns for p in target.glob("*") if p.is_file()}
        try:
            result = subprocess.run([sys.executable, *args], cwd=ROOT, timeout=480, check=False)
        except subprocess.TimeoutExpired:
            self.respond(504, {"error": "job_timed_out"})
            return
        suffix = {"/jobs/creative-compose": ".png", "/jobs/creative-video": ".mp4"}.get(self.path)
        if suffix:
            available = any(p.stat().st_mtime_ns != before.get(p.name) for p in target.glob(f"*{suffix}"))
        else:
            available = target.is_file()
        if result.returncode or not available:
            self.respond(500, {"error": "job_failed", "exit_code": result.returncode})
            return
        payload = {"job": self.path.removeprefix("/jobs/"), "output": output}
        if self.path == "/jobs/dashboard-data":
            payload["dashboard"] = json.loads(target.read_text(encoding="utf-8"))
        self.respond(200, payload)

    def respond(self, status, payload):
        content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


if __name__ == "__main__":
    token = os.environ.get("LUMI_JOB_TOKEN", "")
    if len(token) < 24:
        raise SystemExit("Set LUMI_JOB_TOKEN to a randomly generated token of at least 24 characters.")
    port = int(os.environ.get("LUMI_JOBS_PORT", "8791"))
    with JobsServer(("127.0.0.1", port), JobsHandler) as server:
        server.job_token = token
        print(f"lumi local jobs: http://127.0.0.1:{port}", flush=True)
        server.serve_forever()
