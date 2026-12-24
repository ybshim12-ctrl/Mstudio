# -*- coding: utf-8 -*-
"""Built-in asynchronous ComfyUI generation runner for MStudio.

Runs ComfyUI workflows in background worker threads (max 1 active job per server
to avoid VRAM OOM, parallel dispatch across multiple enabled ComfyUI servers):
  1. Uploads referenced images/audios to target server via POST /upload/image
  2. Patches built-in api_*.json workflow parameters (prompt, seed, seconds, refs, prefix)
  3. Adapts node schemas via comfy_adapt.adapt_workflow
  4. Submits /prompt, polls /history/<prompt_id>, downloads output via /view
  5. Immediately saves into MStudio /media and updates asset/clip slot (preserving history & syncing refs)
"""

from __future__ import annotations

import copy
import json
import mimetypes
import os
import random
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import comfy_adapt
import runninghub

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif", ".bmp", ".avif"}
AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac"}
VIDEO_EXTS = {".mp4", ".m4v", ".webm", ".mov"}


class ServerSubmitError(RuntimeError):
    """Raised when a specific ComfyUI server fails before/during /prompt queueing."""
    pass


def _encode_upload_multipart(filename: str, data: bytes) -> tuple[bytes, str]:
    boundary = f"----MstudioComfy{uuid.uuid4().hex}"
    crlf = b"\r\n"
    safe = os.path.basename(filename or "ref.bin").replace('"', "_")
    ctype = mimetypes.guess_type(safe)[0] or "application/octet-stream"
    parts = [
        f"--{boundary}".encode("utf-8") + crlf
        + b'Content-Disposition: form-data; name="overwrite"' + crlf + crlf
        + b"true" + crlf,
        f"--{boundary}".encode("utf-8") + crlf
        + f'Content-Disposition: form-data; name="image"; filename="{safe}"'.encode("utf-8") + crlf
        + f"Content-Type: {ctype}".encode("utf-8") + crlf + crlf
        + data + crlf,
        f"--{boundary}--".encode("utf-8") + crlf,
    ]
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _comfy_upload(server_url: str, filename: str, data: bytes, timeout: float = 60.0) -> str:
    base = server_url.rstrip("/")
    body, ctype = _encode_upload_multipart(filename, data)
    req = urllib.request.Request(
        f"{base}/upload/image",
        data=body,
        method="POST",
        headers={"Content-Type": ctype},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            res = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        raise ServerSubmitError(f"ComfyUI /upload/image 실패 ({base}): {e}") from e
    name = str(res.get("name") or filename)
    sub = str(res.get("subfolder") or "").strip("/")
    return f"{sub}/{name}" if sub else name


def _comfy_prompt(server_url: str, wf: dict, client_id: str, timeout: float = 30.0) -> str:
    base = server_url.rstrip("/")
    payload = json.dumps({"prompt": wf, "client_id": client_id}).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/prompt",
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            res = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")[:350]
        except Exception:
            pass
        raise ServerSubmitError(f"ComfyUI /prompt HTTP {e.code} ({base}): {detail or e.reason}") from e
    except Exception as e:
        raise ServerSubmitError(f"ComfyUI /prompt 연결 실패 ({base}): {e}") from e
    pid = res.get("prompt_id")
    if not pid:
        raise ServerSubmitError(f"ComfyUI /prompt 응답에 prompt_id가 없어요 ({base}): {res}")
    return str(pid)


def _comfy_poll_history(
    server_url: str,
    prompt_id: str,
    cancel_ev: threading.Event,
    poll_interval: float = 1.5,
    timeout: float = 1800.0,
) -> dict:
    base = server_url.rstrip("/")
    deadline = time.monotonic() + timeout
    while True:
        if cancel_ev.is_set():
            try:
                req = urllib.request.Request(f"{base}/interrupt", data=b"{}", method="POST")
                urllib.request.urlopen(req, timeout=5).read()
            except Exception:
                pass
            raise RuntimeError("사용자가 생성을 취소했어요.")
        try:
            with urllib.request.urlopen(f"{base}/history/{urllib.parse.quote(prompt_id)}", timeout=15) as resp:
                hist = json.loads(resp.read().decode("utf-8"))
            if isinstance(hist, dict) and prompt_id in hist:
                entry = hist[prompt_id]
                status = entry.get("status") or {}
                if status.get("status_str") == "error":
                    raise RuntimeError(f"ComfyUI 실행 오류: {status.get('messages') or 'error'}")
                if entry.get("outputs"):
                    return entry
        except urllib.error.URLError:
            pass
        if time.monotonic() > deadline:
            raise RuntimeError("ComfyUI 생성 시간이 초과되었어요.")
        time.sleep(poll_interval)


def _extract_first_output(entry: dict) -> dict | None:
    outputs = entry.get("outputs") or {}
    # Prefer video/audio/image outputs in priority order
    for key in ("gifs", "videos", "audio", "images"):
        for node_out in outputs.values():
            if not isinstance(node_out, dict):
                continue
            items = node_out.get(key)
            if isinstance(items, list) and items:
                first = items[0]
                if isinstance(first, dict) and first.get("filename"):
                    return first
    return None


def _comfy_download(server_url: str, out_info: dict, timeout: float = 120.0) -> tuple[bytes, str]:
    base = server_url.rstrip("/")
    qs = urllib.parse.urlencode({
        "filename": out_info["filename"],
        "subfolder": out_info.get("subfolder") or "",
        "type": out_info.get("type") or "output",
    })
    with urllib.request.urlopen(f"{base}/view?{qs}", timeout=timeout) as resp:
        return resp.read(), str(out_info["filename"])


def _random_seed() -> int:
    return random.randint(1, 2**31 - 1)


def _video_has_audio(path: Path) -> bool:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        ff = shutil.which("ffmpeg")
        if ff:
            cand = Path(ff).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
            if cand.exists():
                ffprobe = str(cand)
    if not ffprobe:
        return False
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=15,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        return "audio" in (r.stdout or "").lower()
    except Exception:
        return False


def _mux_audio_from_source(video_bytes: bytes, src_video_path: Path) -> bytes:
    """Mux original audio stream from src_video_path onto generated depth video if present."""
    ff = shutil.which("ffmpeg")
    if not ff or not src_video_path.exists() or not _video_has_audio(src_video_path):
        return video_bytes
    try:
        with tempfile.TemporaryDirectory(prefix="mstudio_mux_") as td:
            in_vid = Path(td) / "depth.mp4"
            out_vid = Path(td) / "depth_aud.mp4"
            in_vid.write_bytes(video_bytes)
            r = subprocess.run(
                [
                    ff, "-y", "-v", "error",
                    "-i", str(in_vid),
                    "-i", str(src_video_path),
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-shortest",
                    str(out_vid),
                ],
                capture_output=True, text=True, timeout=60,
                creationflags=0x08000000 if os.name == "nt" else 0,
            )
            if r.returncode == 0 and out_vid.exists() and out_vid.stat().st_size > 0:
                return out_vid.read_bytes()
    except Exception:
        pass
    return video_bytes


def _probe_video_geom(path: Path) -> tuple[int, int, float]:
    """Return (width, height, fps) via ffprobe, or (0, 0, 0.0) on failure."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        ff = shutil.which("ffmpeg")
        if ff:
            cand = Path(ff).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
            if cand.exists():
                ffprobe = str(cand)
    if not ffprobe:
        return 0, 0, 0.0
    try:
        r = subprocess.run(
            [
                ffprobe, "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height,r_frame_rate",
                "-of", "csv=p=0", str(path),
            ],
            capture_output=True, text=True, timeout=15,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        parts = [p.strip() for p in (r.stdout or "").strip().split(",")]
        if len(parts) >= 2:
            w, h = int(parts[0]), int(parts[1])
            fps = 0.0
            if len(parts) >= 3 and parts[2]:
                if "/" in parts[2]:
                    num, _, den = parts[2].partition("/")
                    d = float(den) if float(den) != 0 else 1.0
                    fps = float(num) / d
                else:
                    fps = float(parts[2])
            return w, h, fps
    except Exception:
        pass
    return 0, 0, 0.0


def _prepare_depth_input_video(
    src_video_path: Path,
    orig_name: str,
    max_short_side: int = 544,
    target_fps: int = 24,
) -> tuple[bytes, str]:
    """Downscale reference video before Depth upload (short side <= 544px, 24fps, no audio).

    Keeps original file untouched (for audio muxing) and safely falls back to original bytes
    if ffmpeg is unavailable or already within target size.
    """
    ff = shutil.which("ffmpeg")
    if not ff or not src_video_path.exists():
        return src_video_path.read_bytes(), orig_name
    w, h, fps = _probe_video_geom(src_video_path)
    ext = os.path.splitext(orig_name)[1].lower()
    if w > 0 and h > 0 and min(w, h) <= max_short_side and (fps <= 0 or fps <= target_fps + 0.5) and ext == ".mp4":
        return src_video_path.read_bytes(), orig_name
    vf = (
        f"scale=w='if(gt(iw,ih),trunc({max_short_side}*iw/ih/32)*32,{max_short_side})'"
        f":h='if(gt(iw,ih),{max_short_side},trunc({max_short_side}*ih/iw/32)*32)'"
    )
    stem = os.path.splitext(os.path.basename(orig_name or src_video_path.name))[0] or "ref"
    out_name = f"{stem}_{max_short_side}p.mp4"
    try:
        with tempfile.TemporaryDirectory(prefix="mstudio_depth_in_") as td:
            out_path = Path(td) / out_name
            r = subprocess.run(
                [
                    ff, "-y", "-v", "error",
                    "-i", str(src_video_path),
                    "-vf", vf,
                    "-r", str(target_fps),
                    "-an",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    str(out_path),
                ],
                capture_output=True, text=True, timeout=120,
                creationflags=0x08000000 if os.name == "nt" else 0,
            )
            if r.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
                return out_path.read_bytes(), out_name
    except Exception:
        pass
    return src_video_path.read_bytes(), orig_name


class ComfyRunner:
    def __init__(
        self,
        *,
        lock: threading.RLock,
        workflows_dir: Path,
        media_dir: Path,
        sources_dir: Path,
        load_work,
        load_resources,
        add_media_bytes,
        update_asset,
        update_clip,
    ):
        self._lock = lock
        self._workflows_dir = workflows_dir
        self._media_dir = media_dir
        self._sources_dir = sources_dir
        self._load_work = load_work
        self._load_resources = load_resources
        self._add_media_bytes = add_media_bytes
        self._update_asset = update_asset
        self._update_clip = update_clip

        self._q_lock = threading.Lock()
        self._jobs: dict[str, dict] = {}
        self._order: list[str] = []
        self._queue: list[str] = []
        self._busy_servers: set[str] = set()
        self._cancel_events: dict[str, threading.Event] = {}

    def _public_job(self, j: dict) -> dict:
        return {
            "id": j["id"],
            "work_id": j["work_id"],
            "target": j["target"],
            "item_id": j["item_id"],
            "label": j["label"],
            "provider": j.get("provider") or "comfyui",
            "status": j["status"],
            "server": j.get("server") or "",
            "seed": j.get("seed"),
            "error": j.get("error") or "",
            "created": j["created"],
            "updated": j["updated"],
        }

    def list_jobs(self, work_id: str | None = None) -> list[dict]:
        with self._q_lock:
            out = []
            for jid in reversed(self._order):
                j = self._jobs.get(jid)
                if not j:
                    continue
                if work_id and j["work_id"] != work_id:
                    continue
                out.append(self._public_job(j))
                if len(out) >= 60:
                    break
            return out

    def _enabled_servers(self, provider: str | None = None) -> list[dict]:
        with self._lock:
            items = self._load_resources()
        out = []
        for r in items:
            if not r.get("enabled"):
                continue
            rtype = "runninghub" if r.get("type") == "runninghub" else "comfyui"
            if provider and rtype != provider:
                continue
            url = str(r.get("url") or "").strip().rstrip("/")
            if not url:
                continue
            if rtype == "runninghub":
                if str(r.get("api_key") or "").strip():
                    out.append({
                        "key": f"rh:{r['id']}",
                        "type": "runninghub",
                        "id": r["id"],
                        "url": url,
                        "api_key": str(r["api_key"]).strip(),
                        "workflow_ids": r.get("workflow_ids") or {},
                    })
            else:
                out.append({
                    "key": f"comfy:{r['id']}",
                    "type": "comfyui",
                    "id": r["id"],
                    "url": url,
                })
        return out

    def enqueue(
        self,
        work_id: str,
        target: str,
        item_id: str,
        label: str = "",
        seed: int | None = None,
        provider: str = "comfyui",
    ) -> dict:
        prov = "runninghub" if str(provider or "").strip().lower() == "runninghub" else "comfyui"
        servers = self._enabled_servers(prov)
        if not servers:
            if prov == "runninghub":
                raise ValueError("사용 중인 RunningHub 서버(API 키 포함)가 없어요. [작동 규칙] 탭에서 RunningHub를 설정해 주세요.")
            raise ValueError("사용 중인 로컬 ComfyUI 서버가 없어요. [작동 규칙] 탭에서 ComfyUI 서버를 켜 주세요.")
        jid = uuid.uuid4().hex[:12]
        now_s = time.strftime("%Y-%m-%d %H:%M:%S")
        job = {
            "id": jid,
            "work_id": work_id,
            "target": target,
            "item_id": item_id,
            "label": label,
            "provider": prov,
            "status": "queued",
            "server": "",
            "seed": seed,
            "error": "",
            "tried_servers": [],
            "created": now_s,
            "updated": now_s,
        }
        with self._q_lock:
            self._jobs[jid] = job
            self._order.append(jid)
            self._queue.append(jid)
            self._cancel_events[jid] = threading.Event()
            # Keep memory bounded
            if len(self._order) > 120:
                drop = self._order[:-120]
                self._order = self._order[-120:]
                for old_id in drop:
                    if self._jobs.get(old_id, {}).get("status") not in ("queued", "running"):
                        self._jobs.pop(old_id, None)
                        self._cancel_events.pop(old_id, None)
        self._dispatch()
        return self._public_job(job)

    def cancel(self, jid: str) -> dict:
        with self._q_lock:
            j = self._jobs.get(jid)
            if not j:
                raise KeyError(jid)
            ev = self._cancel_events.get(jid)
            if ev:
                ev.set()
            if j["status"] == "queued":
                if jid in self._queue:
                    self._queue.remove(jid)
                j["status"] = "cancelled"
                j["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
            return self._public_job(j)

    def _dispatch(self):
        servers = self._enabled_servers()
        if not servers:
            return
        to_start: list[tuple[str, dict]] = []
        with self._q_lock:
            for srv in servers:
                if not self._queue:
                    break
                skey = srv["key"]
                if skey in self._busy_servers:
                    continue
                pick_idx = None
                for i, q_jid in enumerate(self._queue):
                    qj = self._jobs.get(q_jid)
                    if not qj or qj["status"] != "queued":
                        continue
                    if (qj.get("provider") or "comfyui") != srv["type"]:
                        continue
                    if skey not in (qj.get("tried_servers") or []):
                        pick_idx = i
                        break
                if pick_idx is None:
                    continue
                jid = self._queue.pop(pick_idx)
                j = self._jobs[jid]
                self._busy_servers.add(skey)
                j["status"] = "running"
                j["server"] = srv["url"]
                j["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
                to_start.append((jid, srv))
        for jid, srv in to_start:
            threading.Thread(target=self._run_worker, args=(jid, srv), daemon=True).start()

    def _run_worker(self, jid: str, srv: dict):
        skey = srv["key"]
        try:
            with self._q_lock:
                j = dict(self._jobs[jid])
                cancel_ev = self._cancel_events[jid]
            used_seed = self._execute_job(j, srv, cancel_ev)
            with self._q_lock:
                cur = self._jobs.get(jid)
                if cur:
                    cur["status"] = "done"
                    cur["seed"] = used_seed
                    cur["error"] = ""
                    cur["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
        except ServerSubmitError as e:
            prov = srv["type"]
            servers = self._enabled_servers(prov)
            with self._q_lock:
                cur = self._jobs.get(jid)
                if cur:
                    tried = cur.setdefault("tried_servers", [])
                    if skey not in tried:
                        tried.append(skey)
                    remaining = [s for s in servers if s["key"] not in tried]
                    if remaining and not self._cancel_events.get(jid, threading.Event()).is_set():
                        cur["status"] = "queued"
                        cur["server"] = ""
                        cur["error"] = f"{srv['url']} 실패 → 동일 유형 다른 서버 재시도 ({e})"
                        cur["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
                        self._queue.insert(0, jid)
                    else:
                        cur["status"] = "error"
                        cur["error"] = str(e)
                        cur["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
        except Exception as e:
            with self._q_lock:
                cur = self._jobs.get(jid)
                if cur:
                    cur["status"] = "cancelled" if self._cancel_events.get(jid, threading.Event()).is_set() else "error"
                    cur["error"] = str(e)
                    cur["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
        finally:
            with self._q_lock:
                self._busy_servers.discard(skey)
            self._dispatch()

    def _load_wf(self, name: str) -> dict:
        p = self._workflows_dir / name
        if not p.exists():
            raise RuntimeError(f"워크플로우 파일을 찾을 수 없어요: {name}")
        return json.loads(p.read_bytes().decode("utf-8-sig"))

    def _resolve_local_file(self, w: dict, label_or_ref) -> tuple[Path, str] | None:
        wid = w["id"]
        if isinstance(label_or_ref, dict):
            kind = label_or_ref.get("kind") or "asset"
            fid = str(label_or_ref.get("file_id") or "").strip()
            lbl = str(label_or_ref.get("label") or "").strip()
            if fid:
                base = self._sources_dir if kind == "source" else self._media_dir
                p = base / wid / fid
                if p.exists():
                    return p, lbl or fid
            if not lbl:
                return None
            target = lbl
        else:
            target = str(label_or_ref or "").strip()
            if not target:
                return None

        for a in w.get("assets", []):
            if a.get("file_name") == target and a.get("file_id"):
                p = self._media_dir / wid / a["file_id"]
                if p.exists():
                    return p, target
        for s in w.get("sources", []):
            if s.get("name") == target and s.get("id"):
                p = self._sources_dir / wid / s["id"]
                if p.exists():
                    return p, target
        return None

    def _execute_job(self, j: dict, srv: dict, cancel_ev: threading.Event) -> int:
        wid = j["work_id"]
        target = j["target"]
        item_id = j["item_id"]
        with self._lock:
            w = copy.deepcopy(self._load_work(wid))

        if srv.get("type") == "runninghub":
            if target == "asset":
                return self._run_asset_rh(w, item_id, j.get("seed"), srv, cancel_ev)
            if target in ("clip_preshot", "clip_draft", "clip_main"):
                return self._run_clip_rh(w, item_id, target.split("_", 1)[1], j.get("seed"), srv, cancel_ev)
            raise RuntimeError(f"지원하지 않는 target이에요: {target}")

        server_url = srv["url"]
        if target == "asset":
            return self._run_asset(w, item_id, j.get("seed"), server_url, cancel_ev)
        if target in ("clip_preshot", "clip_draft", "clip_main"):
            return self._run_clip(w, item_id, target.split("_", 1)[1], j.get("seed"), server_url, cancel_ev)
        raise RuntimeError(f"지원하지 않는 target이에요: {target}")

    def _rh_poll_and_download(self, srv: dict, task_id: str, cancel_ev: threading.Event) -> tuple[bytes, str]:
        deadline = time.monotonic() + 1800.0
        while True:
            if cancel_ev.is_set():
                raise RuntimeError("사용자가 생성을 취소했어요.")
            out = runninghub.get_outputs(srv["api_key"], task_id, base_url=srv["url"])
            st = out.get("status")
            if st == "SUCCESS":
                items = out.get("outputs") or []
                first = next((x for x in items if isinstance(x, dict) and x.get("fileUrl")), None)
                if not first:
                    raise RuntimeError("RunningHub 결과 파일 URL을 찾지 못했어요.")
                return runninghub.download_file(first["fileUrl"], fallback_ext=str(first.get("fileType") or "bin"))
            if st not in ("QUEUED", "RUNNING"):
                raise RuntimeError(f"RunningHub 실행 실패 ({st}): {out.get('error') or out.get('failed_reason') or ''}")
            if time.monotonic() > deadline:
                raise RuntimeError("RunningHub 생성 시간이 초과되었어요.")
            time.sleep(2.0)

    def _rh_r2v_ref_nodes(
        self,
        img_names: list[str],
        aud_names: list[str],
        vid_name: str | None = None,
        vid_has_audio: bool = False,
    ) -> list[dict]:
        """Standardized RunningHub R2V multi-ref nodeInfoList (matches tools/build_rh_workflows.py)."""
        nodes: list[dict] = []
        for idx in range(8):
            if idx < len(img_names):
                nodes.append({"nodeId": str(301 + idx), "fieldName": "image", "fieldValue": img_names[idx]})
                nodes.append({"nodeId": str(311 + idx), "fieldName": "switch", "fieldValue": True})
            else:
                nodes.append({"nodeId": str(311 + idx), "fieldName": "switch", "fieldValue": False})
        for idx in range(4):
            if idx < len(aud_names):
                nodes.append({"nodeId": str(321 + idx), "fieldName": "audio", "fieldValue": aud_names[idx]})
                nodes.append({"nodeId": str(331 + idx), "fieldName": "switch", "fieldValue": True})
            else:
                nodes.append({"nodeId": str(331 + idx), "fieldName": "switch", "fieldValue": False})
        if vid_name:
            nodes.append({"nodeId": "341", "fieldName": "video", "fieldValue": vid_name})
            nodes.append({"nodeId": "342", "fieldName": "switch", "fieldValue": True})
            nodes.append({"nodeId": "343", "fieldName": "switch", "fieldValue": bool(vid_has_audio)})
        else:
            nodes.append({"nodeId": "342", "fieldName": "switch", "fieldValue": False})
            nodes.append({"nodeId": "343", "fieldName": "switch", "fieldValue": False})
        return nodes

    def _run_asset_rh(self, w: dict, aid: str, req_seed: int | None, srv: dict, cancel_ev: threading.Event) -> int:
        a = next((x for x in w.get("assets", []) if x.get("id") == aid), None)
        if not a:
            raise RuntimeError("에셋을 찾을 수 없어요.")
        prompt = str(a.get("prompt") or "").strip()
        fname = str(a.get("file_name") or "").strip()
        ext = os.path.splitext(fname)[1].lower()
        refs = a.get("refs") or []
        wf_name = str(a.get("workflow") or "").strip()
        if wf_name == "api_asset_t2i_6mp.json":
            wf_name = "api_asset_t2i_ideogram46.json"
        elif wf_name in ("api_asset_edit_6mp.json", "api_asset_i2i_6mp.json"):
            wf_name = "api_asset_edit_ideogram46.json"
        if not wf_name:
            if ext in AUDIO_EXTS:
                wf_name = "api_voice_h3_0.1mp_10step.json"
            elif ext in VIDEO_EXTS:
                wf_name = "api_asset_video_depth.json"
            elif refs:
                wf_name = "api_asset_edit_ideogram46.json"
            else:
                wf_name = "api_asset_t2i_ideogram46.json"
        if wf_name != "api_asset_video_depth.json" and not prompt:
            raise RuntimeError("에셋 생성 프롬프트가 비어 있어요.")

        wf_id = str((srv.get("workflow_ids") or {}).get(wf_name) or "").strip()
        if not wf_id:
            raise ServerSubmitError(f"RunningHub에 '{wf_name}'의 Workflow ID가 매핑되지 않았어요.")

        seed = int(req_seed) if req_seed else _random_seed()
        prefix = f"MStudio/{os.path.splitext(fname or aid)[0]}"
        node_info: list[dict] = []
        src_vid_path: Path | None = None

        try:
            if wf_name == "api_asset_video_depth.json":
                found_vid = next((self._resolve_local_file(w, r) for r in refs if self._resolve_local_file(w, r)), None)
                if not found_vid:
                    raise RuntimeError("Depth 변환에 필요한 원본 레퍼런스 비디오를 찾을 수 없어요.")
                src_vid_path = found_vid[0]
                up_bytes, up_name = _prepare_depth_input_video(found_vid[0], found_vid[1])
                up = runninghub.upload_file(srv["api_key"], up_bytes, up_name, file_type="video", base_url=srv["url"])
                node_info = [
                    {"nodeId": "1", "fieldName": "video", "fieldValue": up["fileName"]},
                    {"nodeId": "3", "fieldName": "filename_prefix", "fieldValue": prefix},
                ]
            elif wf_name == "api_voice_h3_0.1mp_10step.json":
                up_imgs = []
                for r in refs:
                    found = self._resolve_local_file(w, r)
                    if found:
                        up = runninghub.upload_file(srv["api_key"], found[0].read_bytes(), found[1], base_url=srv["url"])
                        up_imgs.append(up["fileName"])
                node_info = [
                    {"nodeId": "127", "fieldName": "unet_name", "fieldValue": "minimax_h3_ref2va_pruned_turbo_int8_convrot.safetensors"},
                    {"nodeId": "192", "fieldName": "strength_model", "fieldValue": 0},
                    {"nodeId": "186", "fieldName": "value", "fieldValue": prompt},
                    {"nodeId": "145", "fieldName": "megapixels", "fieldValue": 0.1},
                    {"nodeId": "185", "fieldName": "steps", "fieldValue": 10},
                    {"nodeId": "129", "fieldName": "noise_seed", "fieldValue": seed},
                    {"nodeId": "130", "fieldName": "filename_prefix", "fieldValue": prefix},
                    *self._rh_r2v_ref_nodes(up_imgs, []),
                ]
            elif wf_name == "api_asset_edit_ideogram46.json":
                up_imgs = []
                for r in refs:
                    found = self._resolve_local_file(w, r)
                    if found:
                        up = runninghub.upload_file(srv["api_key"], found[0].read_bytes(), found[1], base_url=srv["url"])
                        up_imgs.append(up["fileName"])
                if not up_imgs:
                    raise RuntimeError(f"편집 워크플로우({wf_name})에 필요한 참조 이미지가 아직 생성/업로드되지 않았어요.")
                node_info = [
                    {"nodeId": "55", "fieldName": "image", "fieldValue": up_imgs[0]},
                    {"nodeId": "5", "fieldName": "value", "fieldValue": prompt},
                    {"nodeId": "7", "fieldName": "seed", "fieldValue": seed},
                    {"nodeId": "11", "fieldName": "noise_seed", "fieldValue": seed},
                    {"nodeId": "62", "fieldName": "switch", "fieldValue": True},
                    {"nodeId": "18", "fieldName": "filename_prefix", "fieldValue": prefix},
                ]
                for idx in range(2, 9):
                    if idx - 1 < len(up_imgs):
                        node_info.append({"nodeId": str(300 + idx), "fieldName": "image", "fieldValue": up_imgs[idx - 1]})
                        node_info.append({"nodeId": str(310 + idx), "fieldName": "switch", "fieldValue": True})
                    else:
                        node_info.append({"nodeId": str(310 + idx), "fieldName": "switch", "fieldValue": False})
            else:
                node_info = [
                    {"nodeId": "5", "fieldName": "value", "fieldValue": prompt},
                    {"nodeId": "7", "fieldName": "seed", "fieldValue": seed},
                    {"nodeId": "11", "fieldName": "noise_seed", "fieldValue": seed},
                    {"nodeId": "18", "fieldName": "filename_prefix", "fieldValue": prefix},
                ]
            task_id = runninghub.create_task(srv["api_key"], wf_id, node_info_list=node_info, base_url=srv["url"])
        except RuntimeError as e:
            if "참조 이미지가 아직" in str(e):
                raise
            raise ServerSubmitError(str(e)) from e

        data, out_name = self._rh_poll_and_download(srv, task_id, cancel_ev)
        if wf_name == "api_asset_video_depth.json" and a.get("keep_audio") and src_vid_path:
            data = _mux_audio_from_source(data, src_vid_path)
        save_name = fname or out_name
        med = self._add_media_bytes(w["id"], save_name, data)
        with self._lock:
            patch = {"file_id": med["id"]}
            if not fname:
                patch["file_name"] = out_name
            self._update_asset(w["id"], aid, patch)
        return seed

    def _run_clip_rh(self, w: dict, cid: str, slot: str, req_seed: int | None, srv: dict, cancel_ev: threading.Event) -> int:
        c = next((x for x in w.get("clips", []) if x.get("id") == cid), None)
        if not c:
            raise RuntimeError("클립을 찾을 수 없어요.")
        prompt = str(c.get("prompt") or "").strip()
        if not prompt:
            raise RuntimeError("클립 프롬프트가 비어 있어요.")

        img_names: list[str] = []
        aud_names: list[str] = []
        vid_name: str | None = None
        vid_has_audio = False
        try:
            for r in c.get("refs") or []:
                found = self._resolve_local_file(w, r)
                if not found:
                    continue
                p, lbl = found
                ext = os.path.splitext(lbl)[1].lower()
                if ext in VIDEO_EXTS:
                    if vid_name is None:
                        up = runninghub.upload_file(srv["api_key"], p.read_bytes(), lbl, file_type="video", base_url=srv["url"])
                        vid_name = up["fileName"]
                        vid_has_audio = _video_has_audio(p)
                elif ext in AUDIO_EXTS:
                    up = runninghub.upload_file(srv["api_key"], p.read_bytes(), lbl, base_url=srv["url"])
                    aud_names.append(up["fileName"])
                elif ext in IMAGE_EXTS:
                    up = runninghub.upload_file(srv["api_key"], p.read_bytes(), lbl, base_url=srv["url"])
                    img_names.append(up["fileName"])
        except Exception as e:
            raise ServerSubmitError(f"RunningHub 참조 파일 업로드 실패: {e}") from e

        if slot == "preshot":
            wf_name = "api_asset_edit_ideogram46.json" if img_names else "api_asset_t2i_ideogram46.json"
            wf_id = str((srv.get("workflow_ids") or {}).get(wf_name) or "").strip()
            if not wf_id:
                raise ServerSubmitError(f"RunningHub에 '{wf_name}'의 Workflow ID가 매핑되지 않았어요.")
            seed = int(req_seed) if req_seed else _random_seed()
            node_info = [
                {"nodeId": "5", "fieldName": "value", "fieldValue": prompt},
                {"nodeId": "7", "fieldName": "seed", "fieldValue": seed},
                {"nodeId": "11", "fieldName": "noise_seed", "fieldValue": seed},
                {"nodeId": "18", "fieldName": "filename_prefix", "fieldValue": f"MStudio/preshot_{cid}"},
            ]
            if img_names:
                node_info.insert(0, {"nodeId": "55", "fieldName": "image", "fieldValue": img_names[0]})
                node_info.append({"nodeId": "62", "fieldName": "switch", "fieldValue": False})
                for idx in range(2, 9):
                    if idx - 1 < len(img_names):
                        node_info.append({"nodeId": str(300 + idx), "fieldName": "image", "fieldValue": img_names[idx - 1]})
                        node_info.append({"nodeId": str(310 + idx), "fieldName": "switch", "fieldValue": True})
                    else:
                        node_info.append({"nodeId": str(310 + idx), "fieldName": "switch", "fieldValue": False})
        else:
            wf_name = "api_r2v_draft_0.2mp_2step.json" if slot == "draft" else "api_r2v_hd_0.5mp_8plus2.json"
            wf_id = str((srv.get("workflow_ids") or {}).get(wf_name) or "").strip()
            if not wf_id:
                raise ServerSubmitError(f"RunningHub에 '{wf_name}'의 Workflow ID가 매핑되지 않았어요.")
            if req_seed:
                seed = int(req_seed)
            elif slot == "main" and c.get("seed"):
                seed = int(c["seed"])
            else:
                seed = _random_seed()
            is_draft = slot == "draft"
            node_info = [
                {"nodeId": "127", "fieldName": "unet_name", "fieldValue": "minimax_h3_ref2va_pruned_turbo_int8_convrot.safetensors"},
                {"nodeId": "192", "fieldName": "strength_model", "fieldValue": 0},
                {"nodeId": "186", "fieldName": "value", "fieldValue": prompt},
                {"nodeId": "145", "fieldName": "megapixels", "fieldValue": 0.2 if is_draft else 0.5},
                {"nodeId": "185", "fieldName": "steps", "fieldValue": 2 if is_draft else 8},
                {"nodeId": "132", "fieldName": "value", "fieldValue": float(c.get("seconds") or 5)},
                {"nodeId": "129", "fieldName": "noise_seed", "fieldValue": seed},
                {"nodeId": "144", "fieldName": "filename_prefix", "fieldValue": f"MStudio/{slot}_{cid}"},
                *self._rh_r2v_ref_nodes(img_names, aud_names, vid_name, vid_has_audio),
            ]
            if not is_draft:
                node_info.append({"nodeId": "199", "fieldName": "strength_model", "fieldValue": 0})

        try:
            task_id = runninghub.create_task(srv["api_key"], wf_id, node_info_list=node_info, base_url=srv["url"])
        except Exception as e:
            raise ServerSubmitError(str(e)) from e

        data, out_name = self._rh_poll_and_download(srv, task_id, cancel_ev)
        med = self._add_media_bytes(w["id"], out_name, data)
        with self._lock:
            patch = {f"{slot}_id": med["id"], f"{slot}_name": med["name"]}
            if slot in ("draft", "main"):
                patch["seed"] = seed
            self._update_clip(w["id"], cid, patch)
        return seed

    def _run_asset(self, w: dict, aid: str, req_seed: int | None, server_url: str, cancel_ev: threading.Event) -> int:
        a = next((x for x in w.get("assets", []) if x.get("id") == aid), None)
        if not a:
            raise RuntimeError("에셋을 찾을 수 없어요.")
        prompt = str(a.get("prompt") or "").strip()
        fname = str(a.get("file_name") or "").strip()
        ext = os.path.splitext(fname)[1].lower()
        refs = a.get("refs") or []
        wf_name = str(a.get("workflow") or "").strip()
        if wf_name == "api_asset_t2i_6mp.json":
            wf_name = "api_asset_t2i_ideogram46.json"
        elif wf_name in ("api_asset_edit_6mp.json", "api_asset_i2i_6mp.json"):
            wf_name = "api_asset_edit_ideogram46.json"
        if not wf_name:
            if ext in AUDIO_EXTS:
                wf_name = "api_voice_h3_0.1mp_10step.json"
            elif ext in VIDEO_EXTS:
                wf_name = "api_asset_video_depth.json"
            elif refs:
                wf_name = "api_asset_edit_ideogram46.json"
            else:
                wf_name = "api_asset_t2i_ideogram46.json"
        if wf_name != "api_asset_video_depth.json" and not prompt:
            raise RuntimeError("에셋 생성 프롬프트가 비어 있어요.")

        wf = self._load_wf(wf_name)
        seed = int(req_seed) if req_seed else _random_seed()
        prefix = f"MStudio/{os.path.splitext(fname or aid)[0]}"
        src_vid_path: Path | None = None

        if wf_name == "api_asset_video_depth.json":
            found_vid = next((self._resolve_local_file(w, r) for r in refs if self._resolve_local_file(w, r)), None)
            if not found_vid:
                raise RuntimeError("Depth 변환에 필요한 원본 레퍼런스 비디오를 찾을 수 없어요.")
            src_vid_path = found_vid[0]
            up_bytes, up_name = _prepare_depth_input_video(found_vid[0], found_vid[1])
            up_vid = _comfy_upload(server_url, up_name, up_bytes)
            wf["1"]["inputs"]["video"] = up_vid
            wf["3"]["inputs"]["filename_prefix"] = prefix
            wf = comfy_adapt.prefer_tensorrt_depth(server_url, wf)
        elif wf_name == "api_voice_h3_0.1mp_10step.json":
            up_imgs = []
            for r in refs:
                found = self._resolve_local_file(w, r)
                if found:
                    up_imgs.append(_comfy_upload(server_url, found[1], found[0].read_bytes()))
            wf["186"]["inputs"]["text"] = prompt
            wf["142"]["inputs"]["image_paths"] = "\n".join(up_imgs)
            wf["129"]["inputs"]["noise_seed"] = seed
            wf["130"]["inputs"]["filename_prefix"] = prefix
        elif wf_name == "api_asset_edit_ideogram46.json":
            up_imgs = []
            for r in refs:
                found = self._resolve_local_file(w, r)
                if found:
                    up_imgs.append(_comfy_upload(server_url, found[1], found[0].read_bytes()))
            if not up_imgs:
                raise RuntimeError(f"편집 워크플로우({wf_name})에 필요한 참조 이미지가 아직 생성/업로드되지 않았어요.")
            wf = comfy_adapt.attach_edit_images(wf, up_imgs)
            wf["5"]["inputs"]["value"] = prompt
            wf["7"]["inputs"]["seed"] = seed
            wf["11"]["inputs"]["noise_seed"] = seed
            wf["18"]["inputs"]["filename_prefix"] = prefix
        else:
            wf["5"]["inputs"]["value"] = prompt
            wf["7"]["inputs"]["seed"] = seed
            wf["11"]["inputs"]["noise_seed"] = seed
            wf["18"]["inputs"]["filename_prefix"] = prefix

        try:
            adapted, _ = comfy_adapt.adapt_workflow(server_url, wf)
        except Exception as e:
            raise ServerSubmitError(f"노드 호환/연결 실패 ({server_url}): {e}") from e
        pid = _comfy_prompt(server_url, adapted, f"mstudio_{uuid.uuid4().hex[:8]}")
        hist = _comfy_poll_history(server_url, pid, cancel_ev)
        out_info = _extract_first_output(hist)
        if not out_info:
            raise RuntimeError("ComfyUI 결과 파일을 찾지 못했어요.")
        data, out_name = _comfy_download(server_url, out_info)
        if wf_name == "api_asset_video_depth.json" and a.get("keep_audio") and src_vid_path:
            data = _mux_audio_from_source(data, src_vid_path)

        save_name = fname or out_name
        med = self._add_media_bytes(w["id"], save_name, data)
        with self._lock:
            patch = {"file_id": med["id"]}
            if not fname:
                patch["file_name"] = out_name
            self._update_asset(w["id"], aid, patch)
        return seed

    def _run_clip(self, w: dict, cid: str, slot: str, req_seed: int | None, server_url: str, cancel_ev: threading.Event) -> int:
        c = next((x for x in w.get("clips", []) if x.get("id") == cid), None)
        if not c:
            raise RuntimeError("클립을 찾을 수 없어요.")
        prompt = str(c.get("prompt") or "").strip()
        if not prompt:
            raise RuntimeError("클립 프롬프트가 비어 있어요.")

        img_names: list[str] = []
        aud_names: list[str] = []
        vid_entries: list[dict] = []
        for r in c.get("refs") or []:
            found = self._resolve_local_file(w, r)
            if not found:
                continue
            p, lbl = found
            ext = os.path.splitext(lbl)[1].lower()
            uploaded = _comfy_upload(server_url, lbl, p.read_bytes())
            if ext in AUDIO_EXTS:
                aud_names.append(uploaded)
            elif ext in VIDEO_EXTS:
                vid_entries.append({"name": uploaded, "has_audio": _video_has_audio(p)})
            elif ext in IMAGE_EXTS:
                img_names.append(uploaded)

        if slot == "preshot":
            seed = int(req_seed) if req_seed else _random_seed()
            if img_names:
                wf = comfy_adapt.attach_edit_images(self._load_wf("api_asset_edit_ideogram46.json"), img_names)
                # 대표 스틸은 새 장면 구도 합성이므로 원본 픽셀 복원(Snapback)은 우회
                if "18" in wf and "14" in wf:
                    wf["18"]["inputs"]["images"] = ["14", 0]
            else:
                wf = self._load_wf("api_asset_t2i_ideogram46.json")
            wf["5"]["inputs"]["value"] = prompt
            wf["7"]["inputs"]["seed"] = seed
            wf["11"]["inputs"]["noise_seed"] = seed
            wf["18"]["inputs"]["filename_prefix"] = f"MStudio/preshot_{cid}"
        else:
            if req_seed:
                seed = int(req_seed)
            elif slot == "main" and c.get("seed"):
                seed = int(c["seed"])
            else:
                seed = _random_seed()
            wf_name = "api_r2v_draft_0.2mp_2step.json" if slot == "draft" else "api_r2v_hd_0.5mp_8plus2.json"
            wf = self._load_wf(wf_name)
            wf["186"]["inputs"]["text"] = prompt
            wf["142"]["inputs"]["image_paths"] = "\n".join(img_names)
            wf["142"]["inputs"]["audio_sources"] = json.dumps(
                [{"id": f"a{i + 1}", "path": name, "enabled": True} for i, name in enumerate(aud_names)],
                ensure_ascii=False,
            )
            wf["132"]["inputs"]["value"] = float(c.get("seconds") or 5)
            wf["129"]["inputs"]["noise_seed"] = seed
            wf["144"]["inputs"]["filename_prefix"] = f"MStudio/{slot}_{cid}"
            if vid_entries:
                wf = comfy_adapt.attach_r2v_videos(wf, vid_entries)

        try:
            adapted, _ = comfy_adapt.adapt_workflow(server_url, wf)
        except Exception as e:
            raise ServerSubmitError(f"노드 호환/연결 실패 ({server_url}): {e}") from e
        pid = _comfy_prompt(server_url, adapted, f"mstudio_{uuid.uuid4().hex[:8]}")
        hist = _comfy_poll_history(server_url, pid, cancel_ev)
        out_info = _extract_first_output(hist)
        if not out_info:
            raise RuntimeError("ComfyUI 결과 파일을 찾지 못했어요.")
        data, out_name = _comfy_download(server_url, out_info)

        med = self._add_media_bytes(w["id"], out_name, data)
        with self._lock:
            patch = {f"{slot}_id": med["id"], f"{slot}_name": med["name"]}
            if slot in ("draft", "main"):
                patch["seed"] = seed
            self._update_clip(w["id"], cid, patch)
        return seed
