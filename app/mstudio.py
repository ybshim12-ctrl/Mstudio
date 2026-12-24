# -*- coding: utf-8 -*-
"""Mstudio 0.1.3 - 작품 원작 입력, 원작 작품 분석 (서사 · 연출) 및 영상 제작 보드.
원작: 파일(형식 제한 없음)과 직접 쓴 글. 분석: config/분석_문항.md 의 문항을 그대로 보여 주고 저장한다.
작품 하나 = data/works/<id>.json 하나, 원작 파일 = data/sources/<작품 id>/<파일 id>.

켜져 있는 동안 트레이 아이콘이 있고, 꺼지면 사라진다 (tray.py).
  mstudio.py               사용자가 켤 때: 켜고 브라우저로 화면을 연다 (이미 켜져 있으면 화면만 연다)
  mstudio.py --background  창 없이 켠다. 이미 켜져 있으면 아무 일도 하지 않는다
  agent.py                 에이전트용 명령 (start / stop / restart / status), 창을 열지 않는다"""
import concurrent.futures, ctypes, ipaddress, json, os, re, socket, subprocess, sys, threading, time, urllib.parse, urllib.request, uuid, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import comfy_adapt
import comfy_runner
import review_pack
import runninghub

VERSION = "0.1.3"
PORT = 8823
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
_TS_NET4 = ipaddress.ip_network("100.64.0.0/10")
_TS_NET6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")
_LOCAL_NAME = socket.gethostname().lower()


def allowed_host(host: str) -> bool:
    if not host:
        return False
    h = host.strip().lower()
    if h in HOSTS:
        return True
    if h.startswith("["):
        addr, _, _ = h[1:].partition("]")
    else:
        addr, _, _ = h.partition(":")
    if addr in ("127.0.0.1", "localhost", _LOCAL_NAME) or addr.endswith(".ts.net"):
        return True
    try:
        ip = ipaddress.ip_address(addr)
        return ip in _TS_NET4 or ip in _TS_NET6 or ip.is_private
    except ValueError:
        return False
URL = f"http://127.0.0.1:{PORT}"
ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "app" / "web"
QUESTIONS = ROOT / "config" / "분석_문항.md"
RULES = ROOT / "config" / "영상생성_규칙.md"
TIPS = ROOT / "config" / "제작_팁.md"
PROMPT_GUIDE = ROOT / "config" / "프롬프트_가이드.md"
WORKFLOWS = ROOT / "config" / "workflows"
RESOURCES_TEMPLATE = ROOT / "config" / "resources.json"
RESOURCES = ROOT / "data" / "resources.json"
AGENTS_MD = ROOT / "AGENTS.md"
WORKS = ROOT / "data" / "works"
SOURCES = ROOT / "data" / "sources"
MEDIA = ROOT / "data" / "media"
REVIEWS = ROOT / "data" / "reviews"
DELETED = ROOT / "data" / "deleted"
# 화면에서 바로 보여 주는 형식. 나머지는 저장만 하고, 열면 내려받는다.
TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".jfif": "image/jpeg", ".webp": "image/webp",
         ".gif": "image/gif", ".bmp": "image/bmp", ".avif": "image/avif", ".pdf": "application/pdf",
         ".txt": "text/plain", ".md": "text/plain",
         ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
         ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".m4a": "audio/mp4",
         ".flac": "audio/flac", ".aac": "audio/aac"}
STATIC = {"/": ("index.html", "text/html"), "/static/style.css": ("style.css", "text/css"),
          "/static/app.js": ("app.js", "text/javascript"), "/static/icon.svg": ("icon.svg", "image/svg+xml"),
          "/static/rh_api_guide.png": ("rh_api_guide.png", "image/png")}
LOCK = threading.RLock()
FILE = Path(__file__).resolve()
PYTHONW = Path(sys.executable).with_name("pythonw.exe")
if not PYTHONW.exists():
    PYTHONW = Path(sys.executable)
APP = None                               # 켜진 앱 (App)


def disk_build():
    """지금 디스크에 있는 코드의 표시. 켜져 있는 앱의 BUILD 와 다르면 그 앱은 옛 코드다."""
    files = [FILE, FILE.with_name("tray.py"), FILE.with_name("comfy_adapt.py"), FILE.with_name("comfy_runner.py"), FILE.with_name("runninghub.py"), FILE.with_name("review_pack.py"), *sorted(WEB.iterdir())]
    return max(int(f.stat().st_mtime * 1000) for f in files)


BUILD = disk_build()


class NotFound(Exception):
    pass


class BadRequest(Exception):
    pass


# ---------------------------------------------------------------- 작품 파일
def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def work_path(wid):
    if not re.fullmatch(r"[0-9a-f]{32}", wid):
        raise NotFound(wid)
    return WORKS / f"{wid}.json"


def _clean_seed(v):
    if v is None or v == "":
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _clean_seconds(v):
    if v is None or v == "":
        return None
    try:
        num = float(v)
    except (TypeError, ValueError):
        return None
    if num <= 0:
        return None
    r = round(num, 1)
    return int(r) if r == int(r) else r


def _clean_str_list(v):
    if not isinstance(v, list):
        return []
    out = []
    for x in v:
        s = str(x or "").strip()
        if s:
            out.append(s)
    return out


def _clean_history(items, cur_id="", cur_name=""):
    out = []
    seen = set()
    if isinstance(items, list):
        for h in items:
            if not isinstance(h, dict):
                continue
            fid = str(h.get("file_id") or "").strip()
            if not fid or fid in seen:
                continue
            seen.add(fid)
            out.append({
                "file_id": fid,
                "file_name": str(h.get("file_name") or ""),
                "at": str(h.get("at") or ""),
            })
    cid = str(cur_id or "").strip()
    if cid and cid not in seen:
        out.append({"file_id": cid, "file_name": str(cur_name or ""), "at": ""})
    return out


def _record_history(hist, fid, fname):
    fid = str(fid or "").strip()
    if not fid:
        return hist
    for h in hist:
        if h.get("file_id") == fid:
            if fname and not h.get("file_name"):
                h["file_name"] = str(fname)
            return hist
    hist.append({"file_id": fid, "file_name": str(fname or ""), "at": now()})
    return hist


def normalize_work(w):
    w.setdefault("answers", {})
    w["answers"].pop("undefined", None)
    w.setdefault("sources", [])
    w.pop("parts", None)
    w.pop("anchors", None)
    w.pop("adaptation", None)
    if not isinstance(w.get("media"), dict):
        w["media"] = {}
    for key in ("assets", "clips", "finals"):
        if not isinstance(w.get(key), list):
            w[key] = []
    w["assets"] = [{
        "id": str(a.get("id") or uuid.uuid4().hex[:12]),
        "file_id": str(a.get("file_id") or ""),
        "file_name": str(a.get("file_name") or a.get("name") or ""),
        "workflow": str(a.get("workflow") or "").strip(),
        "refs": _clean_str_list(a.get("refs")),
        "prompt": str(a.get("prompt") or ""),
        "history": _clean_history(a.get("history"), a.get("file_id"), a.get("file_name") or a.get("name")),
    } for a in w["assets"] if isinstance(a, dict)]
    for c in w["clips"]:
        raw_hist = c.get("history") if isinstance(c.get("history"), dict) else {}
        chist = {}
        for slot in ("preshot", "draft", "main"):
            c.setdefault(f"{slot}_id", "")
            c.setdefault(f"{slot}_name", "")
            chist[slot] = _clean_history(raw_hist.get(slot), c.get(f"{slot}_id"), c.get(f"{slot}_name"))
        c["history"] = chist
        c["seconds"] = _clean_seconds(c.get("seconds"))
        c["seed"] = _clean_seed(c.get("seed"))
        c.setdefault("prompt", "")
        c.pop("title", None)
        c.pop("note", None)
        c["refs"] = _clean_refs(w, c.get("refs") or [])
    for f in w["finals"]:
        f.setdefault("title", "")
        f.setdefault("file_id", "")
        f.setdefault("file_name", "")
        f.setdefault("edit_note", "")
        f.setdefault("audio_note", "")
    return w


def load(wid):
    p = work_path(wid)
    if not p.exists():
        raise NotFound(wid)
    raw = json.loads(p.read_text(encoding="utf-8"))
    return normalize_work(raw)


def save(w):
    WORKS.mkdir(parents=True, exist_ok=True)
    ensure_resources()
    p = work_path(w["id"])
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(w, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def list_works():
    out = []
    for p in WORKS.glob("*.json"):
        w = normalize_work(json.loads(p.read_text(encoding="utf-8")))
        out.append({
            "id": w["id"],
            "name": w["name"],
            "updated": w["updated"],
        })
    return sorted(out, key=lambda w: w["updated"], reverse=True)


def new_work(name):
    w = normalize_work({
        "id": uuid.uuid4().hex,
        "name": name,
        "created": now(),
        "updated": now(),
        "answers": {},
    })
    save(w)
    return w


def delete_work(wid):
    """지운 작품은 data/deleted 로 옮긴다. 원작 파일은 data/sources 에 그대로 남는다."""
    load(wid)
    DELETED.mkdir(parents=True, exist_ok=True)
    os.replace(work_path(wid), DELETED / f"{wid}.json")


# ---------------------------------------------------------------- 컨텍스트 패킷 조립
def parse_question_labels():
    labels = {}
    if not QUESTIONS.exists():
        return labels
    sec_idx = 0
    for line in QUESTIONS.read_text(encoding="utf-8-sig").splitlines():
        s = line.strip()
        if s.startswith("## "):
            sec_idx += 1
        elif sec_idx:
            m = re.match(r"^(\d+)\.\s+(.+)$", s)
            if m:
                title = re.sub(r"\*\*(.+?)\*\*", r"\1", m.group(2))
                labels[f"{sec_idx}.{m.group(1)}"] = title
    return labels


def build_packet(wid):
    w = load(wid)
    labels = parse_question_labels()
    answers = {k: v for k, v in w["answers"].items() if k != "source" and str(v).strip()}
    sources = [{"id": s["id"], "name": s["name"], "size": s["size"]} for s in w["sources"]]
    source_text = str(w["answers"].get("source") or "").strip()
    packet = {
        "work": {"id": w["id"], "name": w["name"], "updated": w["updated"], "sources": sources, "source_text": source_text},
        "answers": answers,
    }
    return packet, labels


def packet_to_markdown(packet, labels):
    w = packet["work"]
    lines = [f"# 영상화 컨텍스트 패킷 — {w['name'] or '(이름 없음)'}"]
    if w["sources"]:
        lines.append("원작 파일: " + ", ".join(s["name"] for s in w["sources"]))

    def render_answers(ans):
        if not ans:
            lines.append("- (기록된 분석 없음)")
            return
        for k in sorted(ans.keys(), key=lambda x: [(0, int(n), "") if n.isdigit() else (1, 0, n) for n in x.split(".")]):
            title = labels.get(k, k)
            lines.append(f"### [{k}] {title}")
            lines.append(ans[k])

    if w.get("source_text"):
        lines.append("\n## 0. 원작 글")
        lines.append(w["source_text"])

    lines.append("\n## 1. 작품 분석")
    render_answers(packet["answers"])

    return "\n".join(lines).strip() + "\n"


# ---------------------------------------------------------------- 원작 파일 & 제작 미디어 파일
def _stream_upload(folder, stream, size):
    """요청 본문을 임시 파일로 스트리밍한 뒤 원자적으로 이동한다."""
    folder.mkdir(parents=True, exist_ok=True)
    fid = uuid.uuid4().hex
    tmp, dst = folder / f"{fid}.tmp", folder / fid
    left = size
    with open(tmp, "wb") as f:
        while left:
            part = stream.read(min(left, 1 << 20))
            if not part:
                raise ConnectionError("올리다가 끊겼어요.")
            f.write(part)
            left -= len(part)
    return fid, tmp, dst


def add_source(wid, name, stream, size):
    """파일을 그대로 저장한다. 원래 이름은 작품 파일에 적고, 디스크에는 파일 id 로 둔다 (같은 이름도 여러 개 둘 수 있다)."""
    with LOCK:
        load(wid)
    fid, tmp, dst = _stream_upload(SOURCES / wid, stream, size)
    try:
        with LOCK:
            w = load(wid)                # 올리는 사이에 지운 작품이면 여기서 멈춘다
            os.replace(tmp, dst)
            entry = {"id": fid, "name": name, "size": size}
            w.setdefault("sources", []).append(entry)
            _sync_clip_refs(w)
            w["updated"] = now()
            save(w)
        return entry
    finally:
        tmp.unlink(missing_ok=True)


def find_source(wid, fid):
    w = load(wid)
    for s in w.get("sources", []):
        if s["id"] == fid:
            return w, s
    raise NotFound(fid)


def delete_source(wid, fid):
    """지운 원작 파일은 data/deleted/files/<작품 id> 로 옮기고, 이름은 작품 파일의 deleted_sources 에 남긴다."""
    w, s = find_source(wid, fid)
    folder = DELETED / "files" / wid
    folder.mkdir(parents=True, exist_ok=True)
    src = SOURCES / wid / fid
    if src.exists():
        os.replace(src, folder / fid)
    w["sources"].remove(s)
    w.setdefault("deleted_sources", []).append(s)
    _sync_clip_refs(w)
    w["updated"] = now()
    save(w)


def add_media(wid, name, stream, size):
    """에셋·클립·합본용 미디어 파일(이미지/영상/오디오)을 data/media/<wid>/<mid> 에 저장한다."""
    with LOCK:
        load(wid)
    mid, tmp, dst = _stream_upload(MEDIA / wid, stream, size)
    try:
        with LOCK:
            w = load(wid)
            os.replace(tmp, dst)
            entry = {"id": mid, "name": name, "size": size}
            w.setdefault("media", {})[mid] = entry
            w["updated"] = now()
            save(w)
        return entry
    finally:
        tmp.unlink(missing_ok=True)


def add_media_bytes(wid, name, data: bytes):
    """바이트 데이터를 data/media/<wid>/<mid> 에 원자적으로 저장한다."""
    MEDIA_DIR = MEDIA / wid
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    mid = uuid.uuid4().hex
    tmp, dst = MEDIA_DIR / f"{mid}.tmp", MEDIA_DIR / mid
    try:
        tmp.write_bytes(data)
        with LOCK:
            w = load(wid)
            os.replace(tmp, dst)
            entry = {"id": mid, "name": name, "size": len(data)}
            w.setdefault("media", {})[mid] = entry
            w["updated"] = now()
            save(w)
        return entry
    finally:
        tmp.unlink(missing_ok=True)


def find_media(wid, mid):
    w = load(wid)
    m = w.get("media", {}).get(mid)
    if not m:
        raise NotFound(mid)
    return w, m


def delete_media(wid, mid):
    w, _ = find_media(wid, mid)
    folder = DELETED / "media" / wid
    folder.mkdir(parents=True, exist_ok=True)
    src = MEDIA / wid / mid
    if src.exists():
        os.replace(src, folder / mid)
    w["media"].pop(mid, None)
    for a in w.get("assets", []):
        if a.get("file_id") == mid:
            a["file_id"] = ""
        if isinstance(a.get("history"), list):
            a["history"] = [h for h in a["history"] if h.get("file_id") != mid]
    for c in w.get("clips", []):
        chist = c.get("history") if isinstance(c.get("history"), dict) else {}
        for slot in ("preshot", "draft", "main"):
            if c.get(f"{slot}_id") == mid:
                c[f"{slot}_id"] = ""
                c[f"{slot}_name"] = ""
            if isinstance(chist.get(slot), list):
                chist[slot] = [h for h in chist[slot] if h.get("file_id") != mid]
    for f in w.get("finals", []):
        if f.get("file_id") == mid:
            f["file_id"] = ""
            f["file_name"] = ""
    _sync_clip_refs(w)
    w["updated"] = now()
    save(w)


# ---------------------------------------------------------------- 에셋 · 클립 · 합본 (Passive 기록)
def _find_by_id(items, item_id):
    for x in items:
        if x.get("id") == item_id:
            return x
    raise NotFound(item_id)


def _sync_clip_refs(w):
    for c in w.get("clips", []):
        c["refs"] = _clean_refs(w, c.get("refs") or [])


def add_asset(wid, body):
    w = load(wid)
    fid = str(body.get("file_id") or "")
    fname = str(body.get("file_name") or body.get("name") or "")
    entry = {
        "id": uuid.uuid4().hex[:12],
        "file_id": fid,
        "file_name": fname,
        "workflow": str(body.get("workflow") or "").strip(),
        "refs": _clean_str_list(body.get("refs")),
        "prompt": str(body.get("prompt") or ""),
        "history": _record_history([], fid, fname),
    }
    if body.get("keep_audio"):
        entry["keep_audio"] = True
    w["assets"].append(entry)
    _sync_clip_refs(w)
    w["updated"] = now()
    save(w)
    return entry


def update_asset(wid, aid, body):
    w = load(wid)
    a = _find_by_id(w["assets"], aid)
    a.setdefault("history", _clean_history([], a.get("file_id"), a.get("file_name")))
    if "file_name" in body:
        a["file_name"] = str(body["file_name"] or "")
    elif "name" in body and not a.get("file_name"):
        a["file_name"] = str(body["name"] or "")
    if "file_id" in body:
        new_fid = str(body["file_id"] or "")
        if a.get("file_id"):
            _record_history(a["history"], a["file_id"], a.get("file_name"))
        a["file_id"] = new_fid
        if new_fid:
            _record_history(a["history"], new_fid, a.get("file_name"))
    if "workflow" in body:
        a["workflow"] = str(body["workflow"] or "").strip()
    if "refs" in body:
        a["refs"] = _clean_str_list(body["refs"])
    if "prompt" in body:
        a["prompt"] = str(body["prompt"] or "")
    if "keep_audio" in body:
        if body["keep_audio"]:
            a["keep_audio"] = True
        else:
            a.pop("keep_audio", None)
    _sync_clip_refs(w)
    w["updated"] = now()
    save(w)
    return a


def delete_asset(wid, aid):
    w = load(wid)
    a = _find_by_id(w["assets"], aid)
    w["assets"].remove(a)
    _sync_clip_refs(w)
    w["updated"] = now()
    save(w)
    return {"ok": True}


def _clean_ref_level(v):
    s = str(v or "").strip().lower()
    if s in ("full", "fully_preserved", "fully_copy"):
        return "full"
    if s in ("weak", "weak_reference"):
        return "weak"
    return ""


def _resolve_ref_by_name(w, fname, level=""):
    target = str(fname or "").strip()
    if not target:
        return None
    lvl = _clean_ref_level(level)
    for a in w.get("assets", []):
        if a.get("file_name") == target:
            return {"kind": "asset", "ref_id": a["id"], "file_id": a.get("file_id", ""), "label": target, "level": lvl}
    for s in w.get("sources", []):
        if s.get("name") == target:
            return {"kind": "source", "ref_id": s["id"], "file_id": s["id"], "label": target, "level": lvl}
    return {"kind": "file", "ref_id": "", "file_id": "", "label": target, "level": lvl}


def _clean_refs(w, refs):
    out = []
    if not isinstance(refs, list):
        return out
    assets_by_id = {a.get("id"): a for a in w.get("assets", []) if isinstance(a, dict) and a.get("id")}
    sources_by_id = {s.get("id"): s for s in w.get("sources", []) if isinstance(s, dict) and s.get("id")}
    for r in refs:
        if isinstance(r, str):
            resolved = _resolve_ref_by_name(w, r)
            if resolved:
                out.append(resolved)
            continue
        if not isinstance(r, dict):
            continue
        kind = str(r.get("kind") or "asset")
        ref_id = str(r.get("ref_id") or "")
        file_id = str(r.get("file_id") or "")
        label = str(r.get("label") or "")
        lvl = _clean_ref_level(r.get("level"))
        if kind == "asset" and ref_id in assets_by_id:
            a = assets_by_id[ref_id]
            out.append({
                "kind": "asset",
                "ref_id": a["id"],
                "file_id": a.get("file_id", ""),
                "label": a.get("file_name") or label,
                "level": lvl,
            })
            continue
        if kind == "source" and ref_id in sources_by_id:
            s = sources_by_id[ref_id]
            out.append({
                "kind": "source",
                "ref_id": s["id"],
                "file_id": s["id"],
                "label": s.get("name") or label,
                "level": lvl,
            })
            continue
        if label:
            resolved = _resolve_ref_by_name(w, label, lvl)
            if resolved:
                out.append(resolved)
                continue
        out.append({"kind": kind, "ref_id": ref_id, "file_id": file_id, "label": label, "level": lvl})
    return out


def _clip_response(c):
    warnings = []
    unresolved = [r["label"] for r in c.get("refs", []) if r.get("label") and not r.get("ref_id") and not r.get("file_id")]
    if unresolved:
        warnings.append(f"미해결 레퍼런스: {', '.join(unresolved)}")
    prompt = c.get("prompt") or ""
    has_audio_ref = any(
        os.path.splitext(r.get("label") or "")[1].lower() in (".flac", ".mp3", ".wav", ".ogg", ".m4a", ".aac")
        for r in c.get("refs", [])
    )
    if has_audio_ref and prompt.strip() and "<d>[" not in prompt:
        warnings.append("오디오 레퍼런스가 있으나 프롬프트에 <d>[Language]...</d> 대사 태그가 없습니다")
    if "retention_analysis:" in prompt and "weak_reference" in prompt and "fully_preserved" not in prompt:
        warnings.append("캐릭터·핵심 에셋은 weak_reference 대신 fully_preserved 권장")
    return {**c, "warnings": warnings} if warnings else c


def add_clip(wid, body):
    w = load(wid)
    chist = {}
    entry = {
        "id": uuid.uuid4().hex[:12],
        "preshot_id": str(body.get("preshot_id") or ""),
        "preshot_name": str(body.get("preshot_name") or ""),
        "draft_id": str(body.get("draft_id") or ""),
        "draft_name": str(body.get("draft_name") or ""),
        "main_id": str(body.get("main_id") or ""),
        "main_name": str(body.get("main_name") or ""),
        "seconds": _clean_seconds(body.get("seconds")),
        "seed": _clean_seed(body.get("seed")),
        "prompt": str(body.get("prompt") or ""),
        "refs": _clean_refs(w, body.get("refs") or []),
    }
    for slot in ("preshot", "draft", "main"):
        chist[slot] = _record_history([], entry[f"{slot}_id"], entry[f"{slot}_name"])
    entry["history"] = chist
    w["clips"].append(entry)
    w["updated"] = now()
    save(w)
    return _clip_response(entry)


def update_clip(wid, cid, body):
    w = load(wid)
    c = _find_by_id(w["clips"], cid)
    chist = c.setdefault("history", {"preshot": [], "draft": [], "main": []})
    for slot in ("preshot", "draft", "main"):
        chist.setdefault(slot, _clean_history([], c.get(f"{slot}_id"), c.get(f"{slot}_name")))
        if f"{slot}_id" in body and c.get(f"{slot}_id"):
            _record_history(chist[slot], c[f"{slot}_id"], c.get(f"{slot}_name"))
    for k in ("preshot_id", "preshot_name", "draft_id", "draft_name", "main_id", "main_name", "prompt"):
        if k in body:
            c[k] = str(body[k] or "")
    for slot in ("preshot", "draft", "main"):
        if f"{slot}_id" in body and c.get(f"{slot}_id"):
            _record_history(chist[slot], c[f"{slot}_id"], c.get(f"{slot}_name"))
    if "seconds" in body:
        c["seconds"] = _clean_seconds(body["seconds"])
    if "seed" in body:
        c["seed"] = _clean_seed(body["seed"])
    if "refs" in body:
        c["refs"] = _clean_refs(w, body["refs"])
    w["updated"] = now()
    save(w)
    return _clip_response(c)


def delete_clip(wid, cid):
    w = load(wid)
    c = _find_by_id(w["clips"], cid)
    w["clips"].remove(c)
    w["updated"] = now()
    save(w)
    return {"ok": True}


def add_final(wid, body):
    w = load(wid)
    entry = {
        "id": uuid.uuid4().hex[:12],
        "title": str(body.get("title") or "").strip() or f"합본 v{len(w['finals']) + 1}",
        "file_id": str(body.get("file_id") or ""),
        "file_name": str(body.get("file_name") or ""),
        "edit_note": str(body.get("edit_note") or ""),
        "audio_note": str(body.get("audio_note") or ""),
    }
    w["finals"].append(entry)
    w["updated"] = now()
    save(w)
    return entry


def update_final(wid, fid, body):
    w = load(wid)
    f = _find_by_id(w["finals"], fid)
    for k in ("title", "file_id", "file_name", "edit_note", "audio_note"):
        if k in body:
            f[k] = str(body[k] or "")
    w["updated"] = now()
    save(w)
    return f


def delete_final(wid, fid):
    w = load(wid)
    f = _find_by_id(w["finals"], fid)
    w["finals"].remove(f)
    w["updated"] = now()
    save(w)
    return {"ok": True}


# ---------------------------------------------------------------- 내장 워크플로우 & ComfyUI 서버 목록
def _safe_wf_name(name):
    base = str(name or "").replace("\\", "/").split("/")[-1].strip()
    if not base or base in (".", "..") or not base.lower().endswith(".json") or re.search(r'[<>:"/\\|?*]', base):
        raise BadRequest("올바른 .json 워크플로우 파일 이름이 아니에요.")
    return base


def _detect_wf_info(raw_bytes):
    try:
        data = json.loads(raw_bytes.decode("utf-8-sig"))
    except Exception:
        return "INVALID", 0
    if isinstance(data, dict) and isinstance(data.get("nodes"), list):
        return "UI", len(data["nodes"])
    if isinstance(data, dict):
        return "API", len(data)
    return "JSON", 0


def list_workflows(fmt_filter=None):
    WORKFLOWS.mkdir(parents=True, exist_ok=True)
    out = []
    for p in WORKFLOWS.glob("*.json"):
        st = p.stat()
        fmt, nodes = _detect_wf_info(p.read_bytes())
        if fmt_filter and fmt.lower() != fmt_filter.lower():
            continue
        out.append({
            "name": p.name,
            "size": st.st_size,
            "updated": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
            "format": fmt,
            "nodes": nodes,
        })
    return sorted(out, key=lambda x: (0 if x["format"] == "API" else 1, x["name"].lower()))


def save_workflow(name, stream, size):
    fname = _safe_wf_name(name)
    raw = stream.read(size)
    fmt, nodes = _detect_wf_info(raw)
    if fmt == "INVALID":
        raise BadRequest("유효한 JSON 파일이 아니에요.")
    WORKFLOWS.mkdir(parents=True, exist_ok=True)
    dst = WORKFLOWS / fname
    tmp = WORKFLOWS / f".{fname}.tmp"
    try:
        tmp.write_bytes(raw)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)
    st = dst.stat()
    return {
        "name": fname,
        "size": st.st_size,
        "updated": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
        "format": fmt,
        "nodes": nodes,
    }


def delete_workflow(name):
    fname = _safe_wf_name(name)
    p = WORKFLOWS / fname
    if not p.exists():
        raise NotFound(fname)
    folder = DELETED / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    os.replace(p, folder / fname)
    return {"ok": True}


def ensure_resources():
    if RESOURCES.exists():
        return
    RESOURCES.parent.mkdir(parents=True, exist_ok=True)
    tmp = RESOURCES.with_suffix(".tmp")
    try:
        if RESOURCES_TEMPLATE.exists():
            tmp.write_bytes(RESOURCES_TEMPLATE.read_bytes())
        else:
            tmp.write_text("[]", encoding="utf-8")
        os.replace(tmp, RESOURCES)
    finally:
        tmp.unlink(missing_ok=True)


def _mask_key(k: str) -> str:
    s = str(k or "").strip()
    if not s:
        return ""
    if len(s) >= 10:
        return f"{s[:4]}…{s[-4:]}"
    return "****"


def _clean_wf_ids(d) -> dict:
    if not isinstance(d, dict):
        return {}
    out = {}
    for k, v in d.items():
        ks = str(k or "").strip()
        vs = str(v or "").strip()
        if ks and vs:
            out[ks] = vs
    return out


def _public_resource(r: dict) -> dict:
    rtype = "runninghub" if r.get("type") == "runninghub" else "comfyui"
    out = {
        "id": str(r.get("id") or ""),
        "type": rtype,
        "url": str(r.get("url") or (runninghub.DEFAULT_BASE_URL if rtype == "runninghub" else "")).strip(),
        "traits": str(r.get("traits") or "").strip(),
        "enabled": bool(r.get("enabled", True)),
    }
    if rtype == "runninghub":
        raw_key = str(r.get("api_key") or "").strip()
        out["workflow_ids"] = _clean_wf_ids(r.get("workflow_ids"))
        out["has_api_key"] = bool(raw_key)
        out["api_key_masked"] = _mask_key(raw_key)
    return out


def _raw_resource(r: dict) -> dict:
    rtype = "runninghub" if r.get("type") == "runninghub" else "comfyui"
    out = {
        "id": str(r.get("id") or uuid.uuid4().hex[:12]),
        "type": rtype,
        "url": str(r.get("url") or (runninghub.DEFAULT_BASE_URL if rtype == "runninghub" else "")).strip(),
        "traits": str(r.get("traits") or "").strip(),
        "enabled": bool(r.get("enabled", True)),
    }
    if rtype == "runninghub":
        raw_key = str(r.get("api_key") or "").strip()
        if raw_key:
            out["api_key"] = raw_key
        out["workflow_ids"] = _clean_wf_ids(r.get("workflow_ids"))
    return out


def load_resources(include_secrets: bool = False):
    ensure_resources()
    if not RESOURCES.exists():
        return []
    data = json.loads(RESOURCES.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        return []
    raw_items = [_raw_resource(r) for r in data if isinstance(r, dict)]
    if include_secrets:
        return raw_items
    return [_public_resource(r) for r in raw_items]


def save_resources(items):
    RESOURCES.parent.mkdir(parents=True, exist_ok=True)
    tmp = RESOURCES.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, RESOURCES)


def add_resource(body):
    items = load_resources(include_secrets=True)
    rtype = "runninghub" if str(body.get("type") or "").strip().lower() == "runninghub" else "comfyui"
    default_url = runninghub.DEFAULT_BASE_URL if rtype == "runninghub" else ""
    entry = {
        "id": uuid.uuid4().hex[:12],
        "type": rtype,
        "url": str(body.get("url") or default_url).strip() or default_url,
        "traits": str(body.get("traits") or "").strip(),
        "enabled": bool(body.get("enabled", True)),
    }
    if rtype == "runninghub":
        api_key = str(body.get("api_key") or "").strip()
        if api_key:
            entry["api_key"] = api_key
        entry["workflow_ids"] = _clean_wf_ids(body.get("workflow_ids"))
    items.append(entry)
    save_resources(items)
    return _public_resource(entry)


def update_resource(rid, body):
    items = load_resources(include_secrets=True)
    r = _find_by_id(items, rid)
    if "type" in body:
        r["type"] = "runninghub" if str(body.get("type") or "").strip().lower() == "runninghub" else "comfyui"
    for k in ("url", "traits"):
        if k in body:
            r[k] = str(body[k] or "").strip()
    if "enabled" in body:
        r["enabled"] = bool(body["enabled"])
    if r.get("type") == "runninghub":
        if not r.get("url"):
            r["url"] = runninghub.DEFAULT_BASE_URL
        if "api_key" in body:
            new_key = str(body.get("api_key") or "").strip()
            if new_key:
                r["api_key"] = new_key
            else:
                r.pop("api_key", None)
        if "workflow_ids" in body:
            r["workflow_ids"] = _clean_wf_ids(body.get("workflow_ids"))
        else:
            r.setdefault("workflow_ids", {})
    save_resources(items)
    return _public_resource(r)


def delete_resource(rid):
    items = load_resources(include_secrets=True)
    r = _find_by_id(items, rid)
    items.remove(r)
    save_resources(items)
    return {"ok": True}


def _pick_runninghub_resource(rid=None):
    items = load_resources(include_secrets=True)
    if rid:
        r = _find_by_id(items, str(rid).strip())
        if r.get("type") != "runninghub":
            raise BadRequest("선택한 리소스는 RunningHub 서버가 아니에요.")
    else:
        r = next((x for x in items if x.get("type") == "runninghub" and x.get("enabled")), None)
        if not r:
            raise BadRequest("사용 중인 RunningHub 서버가 등록되지 않았어요.")
    if not str(r.get("api_key") or "").strip():
        raise BadRequest("RunningHub API 키가 입력되지 않았어요.")
    return r


def run_runninghub_task(body):
    with LOCK:
        res = _pick_runninghub_resource(body.get("rid"))
    wf_name = str(body.get("workflow") or "").strip()
    wf_id = str(body.get("workflow_id") or "").strip() or (res.get("workflow_ids") or {}).get(wf_name, "")
    if not wf_id:
        raise BadRequest("workflow_id 또는 매핑된 workflow 이름이 필요해요.")
    node_info_list = body.get("node_info_list") or []
    add_metadata = bool(body.get("add_metadata", True))
    task_id = runninghub.create_task(
        res["api_key"],
        wf_id,
        node_info_list=node_info_list,
        base_url=res["url"],
        add_metadata=add_metadata,
    )
    if not body.get("wait", True):
        return {"ok": True, "task_id": task_id, "status": "QUEUED"}
    poll_interval = float(body.get("poll_interval", 3.0))
    timeout_sec = float(body.get("timeout", 600.0))
    res_out = runninghub.wait_for_outputs(
        res["api_key"],
        task_id,
        base_url=res["url"],
        poll_interval=poll_interval,
        timeout=timeout_sec,
    )
    if res_out.get("status") != "SUCCESS":
        return {"ok": False, "task_id": task_id, **res_out}
    reg = body.get("register")
    registered = []
    if isinstance(reg, dict) and str(reg.get("work_id") or "").strip():
        wid = str(reg["work_id"]).strip()
        target = str(reg.get("target") or "asset").strip()
        downloaded = []
        for item in res_out.get("outputs") or []:
            if not isinstance(item, dict) or not item.get("fileUrl"):
                continue
            fext = str(item.get("fileType") or "bin")
            dbytes, dname = runninghub.download_file(item["fileUrl"], fallback_ext=fext)
            downloaded.append((dname, dbytes))
        for idx, (dname, dbytes) in enumerate(downloaded):
            med = add_media_bytes(wid, dname, dbytes)
            with LOCK:
                if target == "asset":
                    obj = add_asset(wid, {"file_id": med["id"], "file_name": med["name"]})
                    registered.append({"target": "asset", "media": med, "item": obj})
                elif target in ("clip_draft", "clip_main", "clip_preshot"):
                    if idx == 0:
                        slot = target.split("_", 1)[1]
                        patch = {f"{slot}_id": med["id"], f"{slot}_name": med["name"]}
                        if "prompt" in reg:
                            patch["prompt"] = reg["prompt"]
                        if "refs" in reg:
                            patch["refs"] = reg["refs"]
                        clip_id = str(reg.get("clip_id") or "").strip()
                        obj = update_clip(wid, clip_id, patch) if clip_id else add_clip(wid, patch)
                        registered.append({"target": target, "media": med, "item": obj})
                    else:
                        registered.append({"target": "media", "media": med})
                elif target == "final":
                    obj = add_final(wid, {
                        "title": str(reg.get("title") or "").strip() or med["name"],
                        "file_id": med["id"],
                        "file_name": med["name"],
                        "edit_note": str(reg.get("edit_note") or ""),
                        "audio_note": str(reg.get("audio_note") or ""),
                    })
                    registered.append({"target": "final", "media": med, "item": obj})
                else:
                    registered.append({"target": "media", "media": med})
    return {
        "ok": True,
        "task_id": task_id,
        "status": "SUCCESS",
        "outputs": res_out.get("outputs") or [],
        "registered": registered,
    }


def _probe_video_duration(video_path: Path) -> float:
    ff = review_pack._find_ffmpeg()
    ffprobe = str(Path(ff).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe"))
    if not os.path.exists(ffprobe):
        ffprobe = shutil.which("ffprobe") or ""
    if not ffprobe:
        return 5.0
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video_path)],
            capture_output=True, text=True, timeout=15,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        val = float((r.stdout or "").strip())
        if val > 0:
            clamped = max(2.0, min(15.0, val))
            return round(clamped * 2.0) / 2.0
    except Exception:
        pass
    return 5.0


def _extract_first_frame_png(video_path: Path) -> bytes:
    ff = review_pack._find_ffmpeg()
    r = subprocess.run(
        [ff, "-v", "error", "-i", str(video_path), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
        capture_output=True, timeout=30,
        creationflags=0x08000000 if os.name == "nt" else 0,
    )
    if r.returncode != 0 or not r.stdout:
        err = (r.stderr or b"").decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"첫 프레임 추출 실패: {err or 'ffmpeg 오류'}")
    return r.stdout


def prepare_ref_video(wid: str, body: dict) -> dict:
    src_kind = str(body.get("source_kind") or "asset").strip().lower()
    src_id = str(body.get("source_id") or "").strip()
    if not src_id:
        raise BadRequest("레퍼런스 비디오를 선택해 주세요.")
    make_depth = bool(body.get("make_depth", True))
    make_i2i = bool(body.get("make_i2i", True))
    keep_audio = bool(body.get("keep_audio", False))
    create_clip = bool(body.get("create_clip", True))
    auto_gen = bool(body.get("auto_generate", False))
    provider = str(body.get("provider") or "comfyui").strip().lower()
    if provider not in ("comfyui", "runninghub"):
        provider = "comfyui"
    ref_assets = _clean_str_list(body.get("ref_assets"))
    i2i_prompt = str(body.get("i2i_prompt") or "").strip()

    with LOCK:
        w = load(wid)
        if src_kind == "source":
            s = _find_by_id(w.get("sources", []), src_id)
            vid_path = SOURCES / wid / s["id"]
            src_name = str(s.get("name") or s["id"])
        else:
            a = _find_by_id(w.get("assets", []), src_id)
            if not a.get("file_id"):
                raise BadRequest("선택한 에셋에 업로드된 비디오 파일이 없어요.")
            vid_path = MEDIA / wid / a["file_id"]
            src_name = str(a.get("file_name") or a["file_id"])
    if not vid_path.exists():
        raise NotFound(src_name)

    stem = os.path.splitext(os.path.basename(src_name))[0] or "ref_video"
    png_bytes = _extract_first_frame_png(vid_path)
    duration = _probe_video_duration(vid_path)

    frame0_name = f"{stem}_frame0.png"
    depth_name = f"{stem}_depth.mp4"
    styled_name = f"{stem}_styled.png"

    med_frame0 = add_media_bytes(wid, frame0_name, png_bytes)

    def _upsert_asset(fname: str, patch: dict) -> dict:
        w_cur = load(wid)
        existing = next((x for x in w_cur.get("assets", []) if x.get("file_name") == fname), None)
        if existing:
            return update_asset(wid, existing["id"], patch)
        return add_asset(wid, {"file_name": fname, **patch})

    depth_asset = None
    i2i_asset = None
    clip_obj = None
    with LOCK:
        frame0_asset = _upsert_asset(frame0_name, {"file_id": med_frame0["id"]})
        if make_depth:
            depth_asset = _upsert_asset(depth_name, {
                "workflow": "api_asset_video_depth.json",
                "refs": [src_name],
                "prompt": "",
                "keep_audio": keep_audio,
            })
        if make_i2i:
            i2i_refs = [frame0_name] + [r for r in ref_assets if r != frame0_name]
            default_i2i = (
                "Edit image 1 to apply the requested character appearance and visual style"
                + (" from image 2" if len(i2i_refs) > 1 else "")
                + ", while preserving the exact camera angle, pose, framing, and composition of image 1."
            )
            i2i_asset = _upsert_asset(styled_name, {
                "workflow": "api_asset_edit_ideogram46.json",
                "refs": i2i_refs,
                "prompt": i2i_prompt or default_i2i,
            })
        if create_clip:
            clip_refs = []
            if make_i2i:
                clip_refs.append({"label": styled_name, "level": "full"})
            else:
                clip_refs.append({"label": frame0_name, "level": "full"})
            if make_depth:
                clip_refs.append({"label": depth_name, "level": "full"})
            tasks = ["keyframe completion", "reference generation"]
            if keep_audio:
                tasks.append("audio reuse")
            starter_prompt = "\n".join([
                "subject_definitions:",
                "- <Picture 1>: Restyled first frame defining the subject appearance, lighting, and visual texture.",
                "- <Video 1>: Depth motion reference defining the exact subject movement, pacing, and camera trajectory.",
                "",
                f"summary: [{' + '.join(tasks)}] Follow the exact motion and camera movement of <Video 1>, starting seamlessly from <Picture 1>.",
                "",
                "retention_analysis:",
                "- <Picture 1>: fully_preserved",
                "- <Video 1>: attribute_transfer",
                "",
                "detailed_description:",
                "Cinematic live-action footage matching the lighting, color palette, and subject identity of <Picture 1>.",
                "[Shot 1] Opening directly from <Picture 1>, the subject performs the exact motion and camera trajectory guided by <Video 1>. <cutoff>",
                "",
                "overall_soundscape: Natural ambient room tone and subtle foley matching the movement.",
                "non_diegetic_music: N/A",
            ])
            clip_obj = add_clip(wid, {
                "seconds": duration,
                "refs": clip_refs,
                "prompt": starter_prompt,
            })

    jobs = []
    if auto_gen:
        if depth_asset:
            try:
                jobs.append(RUNNER.enqueue(wid, "asset", depth_asset["id"], depth_name, provider=provider))
            except ValueError as e:
                raise BadRequest(str(e))
        if i2i_asset and str(i2i_asset.get("prompt") or "").strip():
            try:
                jobs.append(RUNNER.enqueue(wid, "asset", i2i_asset["id"], styled_name, provider=provider))
            except ValueError as e:
                raise BadRequest(str(e))

    return {
        "ok": True,
        "duration": duration,
        "frame0": frame0_asset,
        "depth_asset": depth_asset,
        "i2i_asset": i2i_asset,
        "clip": _clip_response(clip_obj) if clip_obj else None,
        "jobs": jobs,
    }


def probe_resource_entry(r):
    if r.get("type") == "runninghub":
        res = runninghub.probe_resource(r, WORKFLOWS, timeout=8.0)
    else:
        res = comfy_adapt.probe_workflows(r["url"], WORKFLOWS, timeout=8.0)
    return {"id": r["id"], "url": r["url"], "enabled": r["enabled"], **res}


RUNNER = comfy_runner.ComfyRunner(
    lock=LOCK,
    workflows_dir=WORKFLOWS,
    media_dir=MEDIA,
    sources_dir=SOURCES,
    load_work=load,
    load_resources=lambda: load_resources(include_secrets=True),
    add_media_bytes=add_media_bytes,
    update_asset=update_asset,
    update_clip=update_clip,
)


# ---------------------------------------------------------------- 서버
class Handler(BaseHTTPRequestHandler):
    timeout = 10                         # 브라우저가 미리 열어 둔 빈 연결이 종료를 막지 않게 한다

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def send_source(self, wid, fid):
        with LOCK:
            _, s = find_source(wid, fid)
            p = SOURCES / wid / fid
            if not p.exists():
                raise NotFound(fid)
            data = p.read_bytes()
        ctype = TYPES.get(os.path.splitext(s["name"])[1].lower())
        name = urllib.parse.quote(s["name"].replace("\\", "/").split("/")[-1], safe="")
        self.send(200, data, ctype or "application/octet-stream",
                  {"Content-Disposition": f"{'inline' if ctype else 'attachment'}; filename*=UTF-8''{name}"})

    def send_media(self, wid, mid):
        with LOCK:
            _, m = find_media(wid, mid)
            p = MEDIA / wid / mid
            if not p.exists():
                raise NotFound(mid)
            total = p.stat().st_size
        ctype = TYPES.get(os.path.splitext(m["name"])[1].lower()) or "application/octet-stream"
        name = urllib.parse.quote(m["name"].replace("\\", "/").split("/")[-1], safe="")
        disp = f"{'inline' if ctype != 'application/octet-stream' else 'attachment'}; filename*=UTF-8''{name}"
        rng = self.headers.get("Range")
        if rng and total > 0:
            mr = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip())
            if mr and (mr[1] or mr[2]):
                start = int(mr[1]) if mr[1] else max(0, total - int(mr[2]))
                end = int(mr[2]) if mr[2] else total - 1
                if not mr[1]:
                    end = total - 1
                if start >= total or end < start:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total}")
                    self.end_headers()
                    return
                end = min(end, total - 1)
                length = end - start + 1
                with open(p, "rb") as f:
                    f.seek(start)
                    data = f.read(length)
                self.send(206, data, ctype, {
                    "Accept-Ranges": "bytes",
                    "Content-Range": f"bytes {start}-{end}/{total}",
                    "Content-Disposition": disp,
                })
                return
        data = p.read_bytes()
        self.send(200, data, ctype, {"Accept-Ranges": "bytes", "Content-Disposition": disp})

    def handle_any(self):
        with APP.working():
            self.respond()

    def respond(self):
        try:
            size = int(self.headers.get("Content-Length") or 0)
            # 다른 웹사이트가 이 서버를 부르지 못하게 한다 (로컬 + Tailscale 허용)
            if not allowed_host(self.headers.get("Host") or "") or (self.command != "GET" and self.headers.get("X-Mstudio") != "1"):
                return self.send(403, {"error": "허용되지 않은 요청이에요."})
            path, _, query = self.path.partition("?")
            if self.command == "GET" and path in STATIC:
                name, ctype = STATIC[path]
                full_ctype = ctype + "; charset=utf-8" if (ctype.startswith("text/") or ctype.endswith("+xml")) else ctype
                return self.send(200, (WEB / name).read_bytes(), full_ctype)
            if self.command == "GET" and path.lower() in ("/llms.txt", "/agents.md"):
                if not AGENTS_MD.exists():
                    raise NotFound(path)
                return self.send(200, AGENTS_MD.read_bytes(), "text/markdown; charset=utf-8")
            up = re.fullmatch(r"/api/works/([^/]+)/sources", path)
            if up and self.command == "POST":
                name = urllib.parse.parse_qs(query).get("name", [""])[0]
                return self.send(200, add_source(up[1], name, self.rfile, size))
            one = re.fullmatch(r"/api/works/([^/]+)/sources/([0-9a-f]{32})", path)
            if one and self.command == "GET":
                return self.send_source(one[1], one[2])
            mup = re.fullmatch(r"/api/works/([^/]+)/media", path)
            if mup and self.command == "POST":
                name = urllib.parse.parse_qs(query).get("name", [""])[0]
                return self.send(200, add_media(mup[1], name, self.rfile, size))
            mone = re.fullmatch(r"/api/works/([^/]+)/media/([0-9a-f]{32})", path)
            if mone and self.command == "GET":
                return self.send_media(mone[1], mone[2])
            if path == "/api/workflows" and self.command == "POST":
                name = urllib.parse.parse_qs(query).get("name", [""])[0]
                return self.send(200, save_workflow(name, self.rfile, size))
            wone = re.fullmatch(r"/api/workflows/([^/]+)", path)
            if wone and self.command == "GET":
                fname = _safe_wf_name(urllib.parse.unquote(wone[1]))
                p = WORKFLOWS / fname
                if not p.exists():
                    raise NotFound(fname)
                dl = urllib.parse.parse_qs(query).get("download", ["0"])[0] == "1"
                qname = urllib.parse.quote(fname, safe="")
                return self.send(200, p.read_bytes(), "application/json; charset=utf-8",
                                 {"Content-Disposition": f"{'attachment' if dl else 'inline'}; filename*=UTF-8''{qname}"})
            raw = self.rfile.read(size)
            qs = urllib.parse.parse_qs(query)
            if self.command == "GET" and path == "/api/jobs":
                wid_f = (qs.get("work_id") or [None])[0] or None
                return self.send(200, RUNNER.list_jobs(wid_f))
            jcan = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/cancel", path)
            if self.command == "POST" and jcan:
                try:
                    return self.send(200, RUNNER.cancel(jcan[1]))
                except KeyError:
                    raise NotFound(jcan[1])
            gen_re = re.fullmatch(r"/api/works/([^/]+)/generate", path)
            if self.command == "POST" and gen_re:
                body = json.loads(raw.decode("utf-8")) if raw else {}
                wid = gen_re[1]
                target = str(body.get("target") or "").strip().lower()
                provider = str(body.get("provider") or "comfyui").strip().lower()
                if provider not in ("comfyui", "runninghub"):
                    raise BadRequest("provider는 comfyui 또는 runninghub여야 해요.")
                seed = _clean_seed(body.get("seed"))
                with LOCK:
                    w = load(wid)
                if target == "assets_missing":
                    created_jobs = []
                    for a in w.get("assets", []):
                        is_depth = a.get("workflow") == "api_asset_video_depth.json"
                        if not a.get("file_id") and (str(a.get("prompt") or "").strip() or (is_depth and a.get("refs"))):
                            try:
                                created_jobs.append(RUNNER.enqueue(wid, "asset", a["id"], a.get("file_name") or a["id"], provider=provider))
                            except ValueError as e:
                                raise BadRequest(str(e))
                    return self.send(200, {"ok": True, "jobs": created_jobs})
                if target == "asset":
                    aid = str(body.get("id") or "").strip()
                    a = _find_by_id(w.get("assets", []), aid)
                    try:
                        job = RUNNER.enqueue(wid, "asset", aid, a.get("file_name") or aid, seed=seed, provider=provider)
                    except ValueError as e:
                        raise BadRequest(str(e))
                    return self.send(200, {"ok": True, "job": job})
                if target in ("clip_draft", "clip_main", "clip_preshot"):
                    cid = str(body.get("id") or "").strip()
                    c = _find_by_id(w.get("clips", []), cid)
                    idx = w["clips"].index(c) + 1
                    try:
                        job = RUNNER.enqueue(wid, target, cid, f"#{idx} {target.split('_', 1)[1]}", seed=seed, provider=provider)
                    except ValueError as e:
                        raise BadRequest(str(e))
                    return self.send(200, {"ok": True, "job": job})
                raise BadRequest("target은 asset, assets_missing, clip_draft, clip_main, clip_preshot 중 하나여야 해요.")
            refv_re = re.fullmatch(r"/api/works/([^/]+)/ref-video-prep", path)
            if self.command == "POST" and refv_re:
                body = json.loads(raw.decode("utf-8")) if raw else {}
                return self.send(200, prepare_ref_video(refv_re[1], body))
            if self.command == "POST" and path == "/api/reviews/open":
                REVIEWS.mkdir(parents=True, exist_ok=True)
                os.startfile(str(REVIEWS))
                return self.send(200, {"ok": True, "folder": str(REVIEWS)})
            rev_exp = re.fullmatch(r"/api/works/([^/]+)/review-export", path)
            if self.command == "POST" and rev_exp:
                body = json.loads(raw.decode("utf-8")) if raw else {}
                target = str(body.get("target") or "assets").strip().lower()
                with LOCK:
                    w = load(rev_exp[1])
                if target == "assets":
                    out = review_pack.export_assets_review(w, MEDIA, REVIEWS)
                elif target in ("preshot", "draft", "main"):
                    out = review_pack.export_clips_review(w, MEDIA, REVIEWS, kind=target)
                else:
                    raise BadRequest("target은 assets, preshot, draft, main 중 하나여야 해요.")
                return self.send(200, out)
            if self.command == "GET" and path == "/api/runninghub/config":
                return self.send(200, {"invite_url": runninghub.INVITE_URL, "default_url": runninghub.DEFAULT_BASE_URL})
            if self.command == "POST" and path == "/api/runninghub/upload":
                ctype_hdr = (self.headers.get("Content-Type") or "").lower()
                if "application/json" in ctype_hdr:
                    body = json.loads(raw.decode("utf-8")) if raw else {}
                    with LOCK:
                        res = _pick_runninghub_resource(body.get("rid"))
                        wid = str(body.get("work_id") or "").strip()
                        mid = str(body.get("media_id") or "").strip()
                        sid = str(body.get("source_id") or "").strip()
                        if mid:
                            _, meta = find_media(wid, mid)
                            fpath = MEDIA / wid / mid
                        elif sid:
                            _, meta = find_source(wid, sid)
                            fpath = SOURCES / wid / sid
                        else:
                            raise BadRequest("media_id 또는 source_id가 필요해요.")
                        if not fpath.exists():
                            raise NotFound(mid or sid)
                        file_bytes = fpath.read_bytes()
                        fname = meta["name"]
                        ftype = body.get("file_type")
                    up_res = runninghub.upload_file(
                        res["api_key"], file_bytes, fname, file_type=ftype, base_url=res["url"]
                    )
                    return self.send(200, up_res)
                else:
                    rid = (qs.get("rid") or [None])[0]
                    fname = (qs.get("name") or ["upload.bin"])[0]
                    ftype = (qs.get("file_type") or [None])[0]
                    with LOCK:
                        res = _pick_runninghub_resource(rid)
                    up_res = runninghub.upload_file(
                        res["api_key"], raw, fname, file_type=ftype, base_url=res["url"]
                    )
                    return self.send(200, up_res)
            if self.command == "POST" and path == "/api/runninghub/status":
                body = json.loads(raw.decode("utf-8")) if raw else {}
                task_id = str(body.get("task_id") or "").strip()
                if not task_id:
                    raise BadRequest("task_id가 필요해요.")
                with LOCK:
                    res = _pick_runninghub_resource(body.get("rid"))
                st_res = runninghub.get_outputs(res["api_key"], task_id, base_url=res["url"])
                return self.send(200, st_res)
            if self.command == "POST" and path == "/api/runninghub/run":
                body = json.loads(raw.decode("utf-8")) if raw else {}
                return self.send(200, run_runninghub_task(body))
            if self.command == "GET" and path == "/api/resources/probe":
                with LOCK:
                    items = load_resources(include_secrets=True)
                include_all = (qs.get("all") or ["0"])[0] == "1"
                targets = items if include_all else [r for r in items if r.get("enabled")]
                if not targets:
                    return self.send(200, [])
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(targets))) as ex:
                    results = list(ex.map(probe_resource_entry, targets))
                return self.send(200, results)
            probe_one = re.fullmatch(r"/api/resources/([A-Za-z0-9_-]{4,32})/probe", path)
            if self.command == "GET" and probe_one:
                with LOCK:
                    target = _find_by_id(load_resources(include_secrets=True), probe_one[1])
                return self.send(200, probe_resource_entry(target))
            with LOCK:
                result = self.api(path, json.loads(raw.decode("utf-8")) if raw else {}, qs)
            self.send(200, result)
            if path == "/api/quit":
                APP.quit()
        except BadRequest as e:
            self.send(400, {"error": str(e)})
        except NotFound:
            self.send(404, {"error": "찾을 수 없어요."})
        except ConnectionError:
            pass
        except Exception as e:
            self.send(500, {"error": f"{type(e).__name__}: {e}"})

    do_GET = do_POST = do_PUT = do_DELETE = handle_any

    def api(self, path, body, qs):
        m = self.command
        if m == "GET" and path == "/api/status":
            return {"app": "Mstudio", "version": VERSION, "build": BUILD, "pid": os.getpid(), "port": PORT}
        if m == "GET" and path == "/api/questions":
            return {"text": QUESTIONS.read_text(encoding="utf-8-sig")}
        if m == "GET" and path == "/api/rules":
            return {"text": RULES.read_text(encoding="utf-8-sig") if RULES.exists() else ""}
        if m == "GET" and path == "/api/tips":
            return {"text": TIPS.read_text(encoding="utf-8-sig") if TIPS.exists() else ""}
        if m == "GET" and path == "/api/prompt-guide":
            return {"text": PROMPT_GUIDE.read_text(encoding="utf-8-sig") if PROMPT_GUIDE.exists() else ""}
        if m == "GET" and path == "/api/workflows":
            fmt_filter = (qs.get("format") or [None])[0] or None
            return list_workflows(fmt_filter)
        wone = re.fullmatch(r"/api/workflows/([^/]+)", path)
        if wone and m == "DELETE":
            return delete_workflow(urllib.parse.unquote(wone[1]))
        res_re = re.fullmatch(r"/api/resources(?:/([A-Za-z0-9_-]{4,32}))?", path)
        if res_re:
            rid = res_re[1]
            if m == "GET" and not rid:
                return load_resources()
            if m == "POST" and not rid:
                return add_resource(body)
            if m == "PUT" and rid:
                return update_resource(rid, body)
            if m == "DELETE" and rid:
                return delete_resource(rid)
            raise NotFound(path)
        if m == "GET" and path == "/api/works":
            return list_works()
        if m == "POST" and path == "/api/works":
            return new_work(str(body.get("name") or ""))
        if m == "POST" and path == "/api/quit":
            return {"ok": True}

        # 원작 파일 · 미디어 목록 및 삭제
        src_col = re.fullmatch(r"/api/works/([^/]+)/sources", path)
        if src_col and m == "GET":
            return load(src_col[1])["sources"]
        med_col = re.fullmatch(r"/api/works/([^/]+)/media", path)
        if med_col and m == "GET":
            return list(load(med_col[1])["media"].values())
        one = re.fullmatch(r"/api/works/([^/]+)/sources/([0-9a-f]{32})", path)
        if one and m == "DELETE":
            delete_source(one[1], one[2])
            return {"ok": True}
        mone = re.fullmatch(r"/api/works/([^/]+)/media/([0-9a-f]{32})", path)
        if mone and m == "DELETE":
            delete_media(mone[1], mone[2])
            return {"ok": True}

        # 에셋 · 클립 · 합본 컬렉션 CRUD
        coll_re = re.fullmatch(r"/api/works/([^/]+)/(assets|clips|finals)(?:/([0-9a-f]{12}))?", path)
        if coll_re:
            wid, kind, item_id = coll_re.groups()
            ops = {
                "assets": (add_asset, update_asset, delete_asset),
                "clips": (add_clip, update_clip, delete_clip),
                "finals": (add_final, update_final, delete_final),
            }[kind]
            if m == "GET" and not item_id:
                items = load(wid)[kind]
                return [_clip_response(c) for c in items] if kind == "clips" else items
            if m == "POST" and not item_id:
                return ops[0](wid, body)
            if m == "PUT" and item_id:
                return ops[1](wid, item_id, body)
            if m == "DELETE" and item_id:
                return ops[2](wid, item_id)
            raise NotFound(path)

        # 컨텍스트 패킷
        pkt = re.fullmatch(r"/api/works/([^/]+)/packet", path)
        if pkt and m == "GET":
            fmt = (qs.get("format") or ["json"])[0]
            packet, labels = build_packet(pkt[1])
            if fmt == "md":
                return {"markdown": packet_to_markdown(packet, labels)}
            return packet

        # 작품 기본 CRUD 및 빈칸 저장
        hit = re.fullmatch(r"/api/works/([^/]+)(/answer)?", path)
        if not hit:
            raise NotFound(path)
        wid, answer = hit.groups()
        if m == "GET" and not answer:
            w = load(wid)
            return {**w, "clips": [_clip_response(c) for c in w.get("clips", [])]}
        if m == "DELETE" and not answer:
            delete_work(wid)
            return {"ok": True}
        if m == "PUT":
            w = load(wid)
            if answer:
                akey = str(body.get("key") or "").strip()
                if not akey or akey == "undefined":
                    raise BadRequest("올바른 문항 키가 아니에요.")
                w["answers"][akey] = str(body["value"])
            else:
                w["name"] = str(body["name"])
            w["updated"] = now()
            save(w)
            return {"ok": True, "updated": w["updated"]}
        raise NotFound(path)


class Server(ThreadingHTTPServer):
    allow_reuse_address = False          # Windows 에서 같은 포트를 두 번 여는 것을 막는다
    allow_reuse_port = False
    daemon_threads = True                # 끝까지 기다릴 요청은 App.quit 이 센다


# ---------------------------------------------------------------- 켜진 앱: 서버 + 트레이 아이콘
class App:
    def __init__(self, server, show):
        self.server, self.show = server, show
        self.active, self.cond, self.quitting = 0, threading.Condition(), False
        self.icon = None

    def working(self):
        app = self

        class Working:
            def __enter__(self):
                with app.cond:
                    app.active += 1

            def __exit__(self, *a):
                with app.cond:
                    app.active -= 1
                    app.cond.notify_all()
        return Working()

    def started(self):                   # 트레이 아이콘이 뜬 뒤에 서버를 연다: 아이콘이 있다 = 켜져 있다
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        if self.show:
            webbrowser.open(URL)

    def quit(self, then=None):
        with self.cond:
            if self.quitting:
                return
            self.quitting = True
        threading.Thread(target=self._quit, args=(then,), daemon=True).start()

    def _quit(self, then):               # 진행 중인 저장·올리기를 끝낸 뒤에 아이콘을 지우고 프로세스를 깔끔히 종료한다
        try:
            self.icon.closing()
        except Exception:
            pass                         # 아이콘 색을 못 바꿔도 끄는 일은 계속한다
        self.server.shutdown()
        self.server.server_close()
        with self.cond:
            self.cond.wait_for(lambda: self.active == 0, timeout=10)
        if then:
            then()
        try:
            self.icon.stop()
        finally:
            os._exit(0)

    def restart(self):
        self.quit(then=spawn_background)


# ---------------------------------------------------------------- 켜기, 끄기
def status():
    try:
        with urllib.request.urlopen(URL + "/api/status", timeout=3) as r:
            s = json.loads(r.read())
        return s if s.get("app") == "Mstudio" else None
    except Exception:
        return None


def request_quit(wait=60):
    """켜져 있는 앱을 끄고, 꺼질 때까지 기다린다."""
    req = urllib.request.Request(URL + "/api/quit", data=b"{}", method="POST", headers={"X-Mstudio": "1"})
    try:
        urllib.request.urlopen(req, timeout=5).read()
    except OSError:
        pass
    end = time.time() + wait
    while time.time() < end:
        if not status():
            return True
        time.sleep(0.3)
    return False


def spawn_background():
    subprocess.Popen([str(PYTHONW), str(FILE), "--background"], cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True, creationflags=0x00000008 | 0x00000200)   # DETACHED | NEW_GROUP


def fail(message, background):
    if background:
        (ROOT / "data").mkdir(exist_ok=True)
        with open(ROOT / "data" / "error.log", "a", encoding="utf-8") as f:
            f.write(f"{now()} {message}\n")
    else:
        ctypes.windll.user32.MessageBoxW(0, message, f"Mstudio {VERSION}", 0x10)
    sys.exit(1)


def main():
    global APP
    background = "--background" in sys.argv[1:]
    s = status()
    if s and background:
        return
    if s and s.get("build") == BUILD:
        webbrowser.open(URL)
        return
    if s:                                # 옛 코드로 켜져 있으면 끄고 새 코드로 켠다
        request_quit()
    try:
        import tray
    except ImportError as e:
        fail(f"트레이 아이콘을 만들 수 없어요: {e}", background)
    WORKS.mkdir(parents=True, exist_ok=True)
    ensure_resources()
    end = time.time() + 10
    while True:
        try:
            srv = Server(("0.0.0.0", PORT), Handler)
            break
        except OSError as e:
            if status():                 # 거의 동시에 두 번 켰다: 먼저 켜진 쪽을 쓴다
                if not background:
                    webbrowser.open(URL)
                return
            if time.time() > end:
                fail(f"Mstudio {VERSION} 를 열 수 없어요 (포트 {PORT}).\n{e}", background)
            time.sleep(0.3)
    APP = App(srv, show=not background)
    APP.icon = tray.Tray(APP, VERSION, URL, ROOT)
    APP.icon.run()                       # 종료할 때까지 여기에서 기다린다


if __name__ == "__main__":
    main()
