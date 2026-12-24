# -*- coding: utf-8 -*-
"""RunningHub OpenAPI (BYOK + Workflow ID) client for MStudio.

Pure Python standard library implementation. Supports:
  - Account status / balance check (/uc/openapi/accountStatus)
  - File upload (/task/openapi/upload)
  - Workflow task creation (/task/openapi/create)
  - Output polling (/task/openapi/outputs)
  - Output file download
  - Resource probe against MStudio API workflows
"""

from __future__ import annotations

import json
import mimetypes
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

INVITE_URL = "https://www.runninghub.ai?inviteCode=ofw7sm16"
DEFAULT_BASE_URL = "https://www.runninghub.ai"

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif", ".bmp", ".avif"}
_VIDEO_EXTS = {".mp4", ".m4v", ".webm", ".mov"}
_AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac"}


def _post_json(
    base_url: str,
    path: str,
    payload: dict,
    api_key: str | None = None,
    timeout: float = 30.0,
) -> dict:
    url = f"{base_url.rstrip('/')}{path}"
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=data, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        raise RuntimeError(f"RunningHub HTTP {e.code} on {path}: {detail or e.reason}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"RunningHub connection error on {path}: {e}") from e
    try:
        parsed = json.loads(raw)
    except ValueError as e:
        raise RuntimeError(f"RunningHub invalid JSON response on {path}: {raw[:200]}") from e
    if not isinstance(parsed, dict):
        raise RuntimeError(f"RunningHub unexpected response type on {path}")
    return parsed


def infer_file_type(filename: str) -> str:
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in _IMAGE_EXTS:
        return "image"
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _AUDIO_EXTS:
        return "audio"
    return "file"


def account_status(
    api_key: str,
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = 10.0,
) -> dict:
    if not api_key:
        return {"ok": False, "code": None, "error": "RunningHub API 키가 입력되지 않았어요."}
    try:
        resp = _post_json(
            base_url,
            "/uc/openapi/accountStatus",
            {"apikey": api_key, "apiKey": api_key},
            api_key=api_key,
            timeout=timeout,
        )
    except Exception as e:
        return {"ok": False, "code": None, "error": str(e)}
    code = resp.get("code")
    if code == 0:
        data = resp.get("data") if isinstance(resp.get("data"), dict) else {}
        return {
            "ok": True,
            "remain_coins": data.get("remainCoins"),
            "remain_money": data.get("remainMoney"),
            "currency": data.get("currency"),
            "remain_point": data.get("remainPoint"),
            "current_tasks": data.get("currentTaskCounts"),
            "api_type": data.get("apiType"),
            "data": data,
        }
    return {
        "ok": False,
        "code": code,
        "error": resp.get("msg") or "인증/조회 실패",
    }


def _encode_multipart(fields: dict[str, str], file_field: str, filename: str, file_bytes: bytes) -> tuple[bytes, str]:
    boundary = f"----MstudioRH{uuid.uuid4().hex}"
    crlf = b"\r\n"
    safe_name = os.path.basename(filename or "upload.bin").replace('"', "_")
    ctype = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"

    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f"--{boundary}".encode("utf-8") + crlf
            + f'Content-Disposition: form-data; name="{k}"'.encode("utf-8") + crlf
            + crlf
            + str(v).encode("utf-8") + crlf
        )
    parts.append(
        f"--{boundary}".encode("utf-8") + crlf
        + f'Content-Disposition: form-data; name="{file_field}"; filename="{safe_name}"'.encode("utf-8") + crlf
        + f"Content-Type: {ctype}".encode("utf-8") + crlf
        + crlf
        + file_bytes + crlf
    )
    parts.append(f"--{boundary}--".encode("utf-8") + crlf)
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def upload_file(
    api_key: str,
    file_bytes: bytes,
    filename: str,
    file_type: str | None = None,
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = 120.0,
) -> dict:
    if not api_key:
        raise RuntimeError("RunningHub API 키가 입력되지 않았어요.")
    ftype = (file_type or "").strip().lower() or infer_file_type(filename)
    body, content_type = _encode_multipart(
        {"apiKey": api_key, "fileType": ftype},
        "file",
        filename,
        file_bytes,
    )
    url = f"{base_url.rstrip('/')}/task/openapi/upload"
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": content_type,
            "Accept": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        raise RuntimeError(f"RunningHub upload HTTP {e.code}: {detail or e.reason}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"RunningHub upload error: {e}") from e
    try:
        parsed = json.loads(raw)
    except ValueError as e:
        raise RuntimeError(f"RunningHub upload invalid JSON: {raw[:200]}") from e
    if parsed.get("code") != 0:
        raise RuntimeError(f"RunningHub upload failed (code={parsed.get('code')}): {parsed.get('msg')}")
    data = parsed.get("data") if isinstance(parsed.get("data"), dict) else {}
    fname = data.get("fileName")
    if not fname:
        raise RuntimeError("RunningHub upload response missing fileName")
    return {
        "fileName": str(fname),
        "fileType": str(data.get("fileType") or ftype),
    }


def create_task(
    api_key: str,
    workflow_id: str,
    node_info_list: list | None = None,
    base_url: str = DEFAULT_BASE_URL,
    add_metadata: bool = True,
    timeout: float = 30.0,
) -> str:
    if not api_key:
        raise RuntimeError("RunningHub API 키가 입력되지 않았어요.")
    wf_id = str(workflow_id or "").strip()
    if not wf_id:
        raise RuntimeError("RunningHub workflowId가 지정되지 않았어요.")
    resp = _post_json(
        base_url,
        "/task/openapi/create",
        {
            "apiKey": api_key,
            "workflowId": wf_id,
            "nodeInfoList": list(node_info_list or []),
            "addMetadata": bool(add_metadata),
        },
        api_key=api_key,
        timeout=timeout,
    )
    if resp.get("code") != 0:
        code = resp.get("code")
        msg = resp.get("msg")
        if code == 821:
            raise RuntimeError(
                f"RunningHub 유료 포인트 부족 (code=821): 무료 지급 포인트는 API에서 사용할 수 없어요. "
                f"유료 포인트를 충전하거나, 달러 지갑을 사용하려면 Enterprise-Shared API 키를 입력하세요. ({msg})"
            )
        raise RuntimeError(f"RunningHub create failed (code={code}): {msg}")
    data = resp.get("data") if isinstance(resp.get("data"), dict) else {}
    task_id = data.get("taskId")
    if not task_id:
        raise RuntimeError("RunningHub create response missing taskId")
    return str(task_id)


def get_outputs(
    api_key: str,
    task_id: str,
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = 30.0,
) -> dict:
    resp = _post_json(
        base_url,
        "/task/openapi/outputs",
        {"apiKey": api_key, "taskId": str(task_id)},
        api_key=api_key,
        timeout=timeout,
    )
    code = resp.get("code")
    data = resp.get("data")
    if code == 0:
        return {"status": "SUCCESS", "outputs": data if isinstance(data, list) else []}
    if code == 804:
        return {"status": "RUNNING", "outputs": []}
    if code == 813:
        return {"status": "QUEUED", "outputs": []}
    if code == 805:
        return {
            "status": "FAILED",
            "error": resp.get("msg") or "Task failed",
            "failed_reason": data,
            "outputs": [],
        }
    return {
        "status": "ERROR",
        "code": code,
        "error": resp.get("msg") or f"code {code}",
        "outputs": [],
    }


def wait_for_outputs(
    api_key: str,
    task_id: str,
    base_url: str = DEFAULT_BASE_URL,
    poll_interval: float = 3.0,
    timeout: float = 600.0,
) -> dict:
    interval = max(0.05, float(poll_interval))
    deadline = time.monotonic() + max(0.5, float(timeout))
    while True:
        out = get_outputs(api_key, task_id, base_url=base_url, timeout=30.0)
        if out["status"] not in ("QUEUED", "RUNNING"):
            return out
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {"status": "TIMEOUT", "error": f"RunningHub task timed out after {timeout}s", "outputs": []}
        time.sleep(min(interval, remaining))


def download_file(file_url: str, fallback_ext: str = "bin", timeout: float = 120.0) -> tuple[bytes, str]:
    req = urllib.request.Request(file_url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
    except Exception as e:
        raise RuntimeError(f"RunningHub output download failed ({file_url}): {e}") from e
    parsed_path = urllib.parse.urlparse(file_url).path
    base = os.path.basename(urllib.parse.unquote(parsed_path or "")).strip()
    if not base or "." not in base:
        ext = str(fallback_ext or "bin").lstrip(".") or "bin"
        base = f"rh_output.{ext}"
    return data, base


def probe_resource(resource: dict, workflows_dir, timeout: float = 10.0) -> dict:
    base = str(resource.get("url") or DEFAULT_BASE_URL).strip().rstrip("/") or DEFAULT_BASE_URL
    api_key = str(resource.get("api_key") or "").strip()
    wf_ids = resource.get("workflow_ids") if isinstance(resource.get("workflow_ids"), dict) else {}

    workflows = []
    wf_dir = Path(workflows_dir)
    if wf_dir.exists():
        for p in sorted(wf_dir.glob("*.json")):
            try:
                data = json.loads(p.read_bytes().decode("utf-8-sig"))
            except Exception:
                continue
            if not isinstance(data, dict) or isinstance(data.get("nodes"), list):
                continue
            wf_id = str(wf_ids.get(p.name) or "").strip()
            workflows.append({
                "name": p.name,
                "supported": bool(wf_id),
                "workflow_id": wf_id,
                "missing_nodes": [] if wf_id else ["workflowId 미설정"],
                "missing_models": [],
            })

    supported_count = sum(1 for w in workflows if w["supported"])
    total_count = len(workflows)

    if not api_key:
        return {
            "ok": False,
            "url": base,
            "type": "runninghub",
            "error": "RunningHub API 키가 입력되지 않았어요.",
            "supported_count": supported_count,
            "total_count": total_count,
            "workflows": workflows,
        }

    st = account_status(api_key, base, timeout=timeout)
    return {
        "ok": bool(st.get("ok")),
        "url": base,
        "type": "runninghub",
        "remain_coins": st.get("remain_coins"),
        "remain_money": st.get("remain_money"),
        "currency": st.get("currency"),
        "remain_point": st.get("remain_point"),
        "current_tasks": st.get("current_tasks"),
        "api_type": st.get("api_type"),
        "error": st.get("error", ""),
        "supported_count": supported_count,
        "total_count": total_count,
        "workflows": workflows,
    }
