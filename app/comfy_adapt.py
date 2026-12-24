# -*- coding: utf-8 -*-
"""Universal ComfyUI /object_info workflow adapter for heterogeneous servers.

Keeps a single standard workflow JSON and automatically adapts node inputs
to each target server's installed node schema right before /prompt submission:
  - Maps renamed input aliases (e.g. enable_chunking <-> enable_temporal_chunking)
  - Supports COMFY_DYNAMICCOMBO_V3 subkeys (e.g. mode.scale, format.quality)
  - Auto-fills newly required widget inputs from schema defaults
  - Strips unsupported extra keys on older server versions
  - Fails fast if a required class_type is not installed on the target server

Usage (import):
    from comfy_adapt import adapt_workflow
    wf_adapted, changes = adapt_workflow("http://127.0.0.1:8000", wf)

Usage (CLI):
    python comfy_adapt.py http://127.0.0.1:8000 workflow.json [--out adapted.json]
"""

import copy
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

_SCHEMA_CACHE: dict[tuple[str, str], dict | None] = {}

MODEL_LOADER_KEYS = ("unet_name", "clip_name", "vae_name", "ckpt_name", "lora_name")

# Bidirectional alias groups for inputs renamed across custom node versions
ALIAS_GROUPS: list[tuple[str, ...]] = [
    ("enable_chunking", "enable_temporal_chunking"),
    ("video_shift", "shift_video"),
    ("audio_shift", "shift_audio"),
]

ALIAS_MAP: dict[str, list[str]] = {}
for _grp in ALIAS_GROUPS:
    for _k in _grp:
        ALIAS_MAP[_k] = [x for x in _grp if x != _k]

_LINK_ONLY_TYPES = {
    "*", "MODEL", "CLIP", "VAE", "LATENT", "IMAGE", "AUDIO", "CONDITIONING",
    "MASK", "NOISE", "GUIDER", "SAMPLER", "SIGMAS", "CONTROL_NET", "CLIP_VISION",
}


def clear_cache():
    """Clear cached ComfyUI node schemas."""
    _SCHEMA_CACHE.clear()


def get_node_schema(server_url: str, class_type: str, refresh: bool = False) -> dict | None:
    base = server_url.rstrip("/")
    key = (base, class_type)
    if not refresh and key in _SCHEMA_CACHE:
        return _SCHEMA_CACHE[key]
    url = f"{base}/object_info/{urllib.parse.quote(class_type, safe='')}"
    try:
        data = json.loads(urllib.request.urlopen(url, timeout=15).read().decode("utf-8"))
        schema = data.get(class_type)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            schema = None
        else:
            raise
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ConnectionError(f"ComfyUI server unreachable: {base} ({e})") from e
    _SCHEMA_CACHE[key] = schema
    return schema


def _extract_default(spec) -> tuple[bool, object]:
    """Return (has_default, value) for a ComfyUI widget input spec."""
    if not isinstance(spec, list) or not spec:
        return False, None
    kind = spec[0]
    meta = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    if isinstance(kind, str) and kind in _LINK_ONLY_TYPES:
        return False, None
    if "default" in meta:
        return True, meta["default"]
    if kind == "COMBO":
        opts = meta.get("options") or []
        return (True, opts[0]) if opts else (False, None)
    if isinstance(kind, list) and kind:
        return True, kind[0]
    if kind == "COMFY_DYNAMICCOMBO_V3":
        opts = meta.get("options") or []
        if opts and isinstance(opts[0], dict) and "key" in opts[0]:
            return True, opts[0]["key"]
    return False, None


def _collect_allowed_inputs(schema: dict, cur_inputs: dict) -> tuple[dict, dict]:
    """Return (required_specs, optional_specs) including active COMFY_DYNAMICCOMBO_V3 subkeys."""
    inp_def = schema.get("input", {})
    req = dict(inp_def.get("required", {}))
    opt = dict(inp_def.get("optional", {}))

    expanded = set()
    while True:
        added = False
        for parent_key, spec in list(req.items()) + list(opt.items()):
            if parent_key in expanded:
                continue
            if isinstance(spec, list) and spec and spec[0] == "COMFY_AUTOGROW_V3":
                expanded.add(parent_key)
                prefix = f"{parent_key}."
                for ck in cur_inputs:
                    if ck.startswith(prefix):
                        opt.setdefault(ck, ["*", {}])
                continue
            if isinstance(spec, list) and spec and spec[0] == "COMFY_DYNAMICCOMBO_V3":
                expanded.add(parent_key)
                meta = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
                options = meta.get("options") or []
                selected_val = cur_inputs.get(parent_key)
                chosen = None
                for o in options:
                    if isinstance(o, dict) and o.get("key") == selected_val:
                        chosen = o
                        break
                if chosen is None and options and isinstance(options[0], dict):
                    chosen = options[0]
                if chosen:
                    sub_inp = chosen.get("inputs") or {}
                    for sk, sspec in (sub_inp.get("required") or {}).items():
                        req[f"{parent_key}.{sk}"] = sspec
                        added = True
                    for sk, sspec in (sub_inp.get("optional") or {}).items():
                        opt[f"{parent_key}.{sk}"] = sspec
                        added = True
        if not added:
            break
    return req, opt


def adapt_workflow(
    server_url: str,
    workflow: dict,
    strict_missing_node: bool = True,
) -> tuple[dict, list[str]]:
    """Adapt an API-format ComfyUI prompt dict to target server_url's /object_info."""
    wf = copy.deepcopy(workflow)
    changes: list[str] = []

    for nid, node in wf.items():
        if not isinstance(node, dict) or "class_type" not in node:
            continue
        ctype = node["class_type"]
        schema = get_node_schema(server_url, ctype)
        if schema is None:
            if strict_missing_node:
                raise RuntimeError(f"Node '{ctype}' (id={nid}) is not installed on {server_url}")
            changes.append(f"[{nid}:{ctype}] WARN not installed on server")
            continue

        inputs = node.setdefault("inputs", {})
        req, opt = _collect_allowed_inputs(schema, inputs)
        allowed = set(req.keys()) | set(opt.keys())

        # 1. Alias mapping for renamed inputs
        for k in list(inputs.keys()):
            if k not in allowed and k in ALIAS_MAP:
                for alt in ALIAS_MAP[k]:
                    if alt in allowed:
                        inputs[alt] = inputs.pop(k)
                        changes.append(f"[{nid}:{ctype}] alias {k} -> {alt}")
                        break

        # Recompute active dynamic combo subkeys after any alias mapping
        req, opt = _collect_allowed_inputs(schema, inputs)
        allowed = set(req.keys()) | set(opt.keys())

        # 2. Fill missing required widget inputs from schema defaults
        for rk, rspec in req.items():
            if rk not in inputs:
                ok, val = _extract_default(rspec)
                if ok:
                    inputs[rk] = val
                    changes.append(f"[{nid}:{ctype}] default {rk}={val!r}")

        # 3. Strip unsupported extra keys
        for k in list(inputs.keys()):
            if k not in allowed:
                inputs.pop(k)
                changes.append(f"[{nid}:{ctype}] drop unsupported '{k}'")

    return wf, changes


def attach_edit_images(workflow: dict, image_names: list[str]) -> dict:
    """Attach 1 or more reference images to an edit workflow.

    Supports:
      - Ideogram 4.6 (`api_asset_edit_ideogram46.json`): wires every image through
        `LoadImage -> ResizeImageMaskNode (stretch to multiple 32, lanczos)` into BOTH
        `Ideogram46MagicPrompt` (`images.image1..N`, 1-indexed) and
        `ReferenceMultiLatent` (`images.image0..N-1`, 0-indexed) in identical order.
      - Legacy MiniMax H3 Image (`MiniMaxH3ImageConditioning`): fallback compatibility.
    """
    names = [str(n).strip() for n in (image_names or []) if str(n).strip()]
    if not names:
        raise ValueError("image_names must contain at least one image filename.")
    wf = copy.deepcopy(workflow)

    # --- Ideogram 4.6 path ---
    magic_id = next(
        (nid for nid, node in wf.items() if isinstance(node, dict) and node.get("class_type") == "Ideogram46MagicPrompt"),
        None,
    )
    ref_lat_id = next(
        (nid for nid, node in wf.items() if isinstance(node, dict) and node.get("class_type") == "ReferenceMultiLatent"),
        None,
    )
    if magic_id is not None and ref_lat_id is not None:
        magic_inputs = wf[magic_id].setdefault("inputs", {})
        ref_inputs = wf[ref_lat_id].setdefault("inputs", {})

        for k in list(magic_inputs.keys()):
            if k.startswith("images.image"):
                magic_inputs.pop(k, None)
        for k in list(ref_inputs.keys()):
            if k.startswith("images.image"):
                ref_inputs.pop(k, None)

        first_load_id = next(
            (nid for nid, node in wf.items() if isinstance(node, dict) and node.get("class_type") == "LoadImage"),
            None,
        )
        if first_load_id is None:
            first_load_id = "55"
            wf[first_load_id] = {"class_type": "LoadImage", "inputs": {"image": names[0]}}
        else:
            wf[first_load_id].setdefault("inputs", {})["image"] = names[0]

        first_resize_id = next(
            (nid for nid, node in wf.items() if isinstance(node, dict) and node.get("class_type") == "ResizeImageMaskNode"),
            None,
        )
        if first_resize_id is None:
            first_resize_id = "56"
            wf[first_resize_id] = {
                "class_type": "ResizeImageMaskNode",
                "inputs": {
                    "input": [first_load_id, 0],
                    "resize_type": "stretch to multiple",
                    "resize_type.multiple": 32,
                    "scale_method": "lanczos",
                },
            }

        # Image 1 (edit source) -> MagicPrompt images.image1 (1-indexed) & ReferenceMultiLatent images.image0 (0-indexed)
        magic_inputs["images.image1"] = [first_resize_id, 0]
        ref_inputs["images.image0"] = [first_resize_id, 0]

        # Additional reference images -> identical order in both nodes
        for idx, fname in enumerate(names[1:], start=2):
            load_id = f"ref_load_{idx}"
            resize_id = f"ref_resize_{idx}"
            wf[load_id] = {"class_type": "LoadImage", "inputs": {"image": fname}}
            wf[resize_id] = {
                "class_type": "ResizeImageMaskNode",
                "inputs": {
                    "input": [load_id, 0],
                    "resize_type": "stretch to multiple",
                    "resize_type.multiple": 32,
                    "scale_method": "lanczos",
                },
            }
            magic_inputs[f"images.image{idx}"] = [resize_id, 0]
            ref_inputs[f"images.image{idx - 1}"] = [resize_id, 0]

        return wf

    # --- Legacy MiniMax H3 Image fallback ---
    cond_id = next(
        (nid for nid, node in wf.items() if isinstance(node, dict) and node.get("class_type") == "MiniMaxH3ImageConditioning"),
        None,
    )
    if cond_id is None:
        raise ValueError("Ideogram46MagicPrompt/ReferenceMultiLatent or MiniMaxH3ImageConditioning node not found in workflow.")
    cond_inputs = wf[cond_id].setdefault("inputs", {})

    for k in list(cond_inputs.keys()):
        if k.startswith("images.image_") and k != "images.image_1":
            cond_inputs.pop(k, None)

    first_load_id = next(
        (nid for nid, node in wf.items() if isinstance(node, dict) and node.get("class_type") == "LoadImage"),
        None,
    )
    if first_load_id is None:
        first_load_id = "45"
        wf[first_load_id] = {"class_type": "LoadImage", "inputs": {"image": names[0]}}
    else:
        wf[first_load_id].setdefault("inputs", {})["image"] = names[0]

    if "images.image_1" not in cond_inputs:
        resize_id = "48"
        if resize_id not in wf:
            wf[resize_id] = {
                "class_type": "ResizeImageMaskNode",
                "inputs": {
                    "input": [first_load_id, 0],
                    "resize_type": "scale to multiple",
                    "resize_type.multiple": 32,
                    "scale_method": "area",
                },
            }
        cond_inputs["images.image_1"] = [resize_id, 0]

    for idx, fname in enumerate(names[1:], start=2):
        load_id = f"ref_load_{idx}"
        resize_id = f"ref_resize_{idx}"
        wf[load_id] = {"class_type": "LoadImage", "inputs": {"image": fname}}
        wf[resize_id] = {
            "class_type": "ResizeImageMaskNode",
            "inputs": {
                "input": [load_id, 0],
                "resize_type": "scale to multiple",
                "resize_type.multiple": 32,
                "scale_method": "area",
            },
        }
        cond_inputs[f"images.image_{idx}"] = [resize_id, 0]

    return wf


def attach_r2v_videos(wf: dict, video_entries: list[dict | str]) -> dict:
    """Attach 1..3 reference videos (VHS_LoadVideo) to DenoMiniMaxH3ReferenceToVideo.

    Each entry in video_entries can be a filename string or
    {"name": "<uploaded_filename>", "has_audio": bool}.
    """
    entries: list[tuple[str, bool]] = []
    for e in video_entries:
        if isinstance(e, dict):
            nm = str(e.get("name") or "").strip()
            has_aud = bool(e.get("has_audio"))
        else:
            nm = str(e or "").strip()
            has_aud = False
        if nm:
            entries.append((nm, has_aud))
    entries = entries[:3]

    r2v_node = next(
        (n for n in wf.values() if isinstance(n, dict) and n.get("class_type") == "DenoMiniMaxH3ReferenceToVideo"),
        None,
    )
    if not r2v_node:
        return wf

    r2v_inputs = r2v_node.setdefault("inputs", {})
    for k in list(r2v_inputs.keys()):
        if k.startswith("ref_videos.ref_video_") or k.startswith("ref_video_audios.ref_video_audio_"):
            r2v_inputs.pop(k, None)

    for idx, (fname, has_aud) in enumerate(entries):
        vid_id = f"ref_vid_{idx}"
        wf[vid_id] = {
            "class_type": "VHS_LoadVideo",
            "inputs": {
                "video": fname,
                "force_rate": 24,
                "custom_width": 0,
                "custom_height": 0,
                "frame_load_cap": 0,
                "skip_first_frames": 0,
                "select_every_nth": 1,
            },
        }
        r2v_inputs[f"ref_videos.ref_video_{idx}"] = [vid_id, 0]
        if has_aud:
            r2v_inputs[f"ref_video_audios.ref_video_audio_{idx}"] = [vid_id, 2]

    return wf


def prefer_tensorrt_depth(server_url: str, wf: dict, timeout: float = 8.0) -> dict:
    """If server has a built DepthAnythingTensorrt .engine, swap DepthAnythingV2Preprocessor to TensorRT."""
    depth_nid = next(
        (nid for nid, n in wf.items() if isinstance(n, dict) and n.get("class_type") == "DepthAnythingV2Preprocessor"),
        None,
    )
    if not depth_nid:
        return wf
    try:
        schema = get_node_schema(server_url, "DepthAnythingTensorrt", refresh=True)
    except Exception:
        return wf
    if not schema:
        return wf
    req = (schema.get("input") or {}).get("required") or {}
    opts = _extract_combo_options(req.get("engine"))
    if not opts:
        return wf
    # Prefer v2 base/large fp16 engine if multiple exist
    ordered = sorted(opts, key=lambda x: (0 if "v2" in x.lower() else 1, 0 if "vitb" in x.lower() or "base" in x.lower() else 1, x))
    src_img = wf[depth_nid].get("inputs", {}).get("image")
    wf[depth_nid] = {
        "class_type": "DepthAnythingTensorrt",
        "inputs": {
            "images": src_img,
            "engine": ordered[0],
        },
    }
    return wf


def get_all_object_info(server_url: str, timeout: float = 10.0) -> dict:
    """Fetch full /object_info dict from a ComfyUI server."""
    base = server_url.rstrip("/")
    url = f"{base}/object_info"
    try:
        data = json.loads(urllib.request.urlopen(url, timeout=timeout).read().decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError) as e:
        raise ConnectionError(f"ComfyUI server unreachable: {base} ({e})") from e


def _extract_combo_options(spec) -> set[str] | None:
    """Extract normalized option strings from a ComfyUI COMBO/list widget spec."""
    if not isinstance(spec, list) or not spec:
        return None
    kind = spec[0]
    meta = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    raw_opts = None
    if isinstance(kind, list):
        raw_opts = kind
    elif kind == "COMBO" and isinstance(meta.get("options"), list):
        raw_opts = meta["options"]
    if raw_opts is None:
        return None
    out = set()
    for o in raw_opts:
        if isinstance(o, str):
            out.add(o.replace("\\", "/"))
    return out


def probe_workflows(server_url: str, workflows_dir, timeout: float = 10.0) -> dict:
    """Probe a ComfyUI server's /object_info against all API workflows in workflows_dir."""
    base = server_url.rstrip("/")
    try:
        obj_info = get_all_object_info(base, timeout=timeout)
    except Exception as e:
        return {
            "ok": False,
            "url": base,
            "error": str(e),
            "supported_count": 0,
            "total_count": 0,
            "workflows": [],
        }

    wf_dir = Path(workflows_dir)
    results = []
    for p in sorted(wf_dir.glob("*.json")):
        try:
            data = json.loads(p.read_bytes().decode("utf-8-sig"))
        except Exception:
            continue
        if not isinstance(data, dict) or isinstance(data.get("nodes"), list):
            continue

        missing_nodes_set = set()
        missing_models = []
        seen_models = set()

        for node in data.values():
            if not isinstance(node, dict) or "class_type" not in node:
                continue
            ctype = node["class_type"]
            schema = obj_info.get(ctype)
            if not isinstance(schema, dict):
                missing_nodes_set.add(ctype)
                continue

            inp_def = schema.get("input") or {}
            specs = {}
            specs.update(inp_def.get("optional") or {})
            specs.update(inp_def.get("required") or {})

            inputs = node.get("inputs") or {}
            if not isinstance(inputs, dict):
                continue
            for k in MODEL_LOADER_KEYS:
                val = inputs.get(k)
                if not isinstance(val, str) or not val.strip():
                    continue
                opts = _extract_combo_options(specs.get(k))
                if opts:
                    norm = val.replace("\\", "/")
                    if norm not in opts:
                        tag = f"{k}:{val}"
                        if tag not in seen_models:
                            seen_models.add(tag)
                            missing_models.append(tag)

        missing_nodes = sorted(missing_nodes_set)
        results.append({
            "name": p.name,
            "supported": not missing_nodes and not missing_models,
            "missing_nodes": missing_nodes,
            "missing_models": missing_models,
        })

    supported_count = sum(1 for r in results if r["supported"])
    return {
        "ok": True,
        "url": base,
        "supported_count": supported_count,
        "total_count": len(results),
        "workflows": results,
    }


def main():
    if len(sys.argv) < 3:
        print("Usage: python comfy_adapt.py <server_url> <workflow.json> [--out adapted.json]", file=sys.stderr)
        sys.exit(2)
    server_url = sys.argv[1]
    wf_path = sys.argv[2]
    out_path = None
    if "--out" in sys.argv:
        i = sys.argv.index("--out")
        out_path = sys.argv[i + 1]

    with open(wf_path, "r", encoding="utf-8") as f:
        wf = json.load(f)
    adapted, changes = adapt_workflow(server_url, wf)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(adapted, f, ensure_ascii=False, indent=2)
    print(f"Server: {server_url} | Changes: {len(changes)}")
    for ch in changes:
        print("  -", ch)


if __name__ == "__main__":
    main()
