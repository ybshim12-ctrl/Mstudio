# -*- coding: utf-8 -*-
"""Deterministic builder for RunningHub-compatible MiniMax H3 R2V UI workflows.

Reads C:\\Mstudio0.1.3\\config\\workflows\\Deno_MiniMax_H3_R2V_Turbo_8plus2_memopt.json
and emits 3 clean RunningHub UI-format workflows using standardized fixed node IDs:
  - RH_H3_R2V_HD.json    (0.5MP -> 2x HD, 8+2)
  - RH_H3_R2V_Draft.json (0.2MP, 2+0 single pass)
  - RH_H3_Voice.json     (0.1MP, 10+0 single pass, FLAC audio only)

Standardized Node ID Contract (shared with app/comfy_runner.py):
  - 186 : PrimitiveStringMultiline (value = prompt)
  - 132 : PrimitiveFloat (value = seconds)
  - 129 : RandomNoise (noise_seed = seed)
  - 144 : VHS_VideoCombine (filename_prefix, HD & Draft)
  - 130 : SaveAudioAdvanced (filename_prefix, Voice FLAC)
  - 301..308 : LoadImage (image) + 311..318 : ComfySwitchNode (switch)  [8 ref images]
  - 321..324 : LoadAudio (audio) + 331..334 : ComfySwitchNode (switch)  [4 ref audios]
  - 341 : VHS_LoadVideo (video)  + 342/343  : ComfySwitchNode (switch)  [1 ref video + optional audio]
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_UI = ROOT / "config" / "workflows" / "Deno_MiniMax_H3_R2V_Turbo_8plus2_memopt.json"
OUT_DIR = ROOT / "tools" / "rh_workflows"

MAX_REF_IMAGES = 8
MAX_REF_AUDIOS = 4

# Valid RunningHub-hosted tiny placeholder files so ComfyUI pre-validation
# always passes for disabled ComfySwitchNode slots (never actually loaded at runtime).
RH_DUMMY_PNG = "api/72f7d687d23701e1f9365a917f3b6bae26ecf55130e30d14ea0cbcc9a03ef548.png"
RH_DUMMY_WAV = "api/358c6dcef4442790decb0a5c03fb320154f9d1dd5b4618e301f9e6661a413cb5.wav"
RH_DUMMY_MP4 = "api/900f4092d8f79e8988b3dd07511fb532a06406079ffb0e12c787bb6b1c0de4d7.mp4"

SECOND_PASS_NODES = {194, 197, 198, 199, 200, 202, 203, 204, 209, 216, 217, 218, 220}


def _build_base(src_wf: dict, *, megapixels: float, steps: int, single_pass: bool, voice_only: bool) -> dict:
    wf = copy.deepcopy(src_wf)
    drop_ids = {142, 219}
    if single_pass:
        drop_ids |= SECOND_PASS_NODES
    if voice_only:
        drop_ids |= {122, 144, 205}

    new_nodes = []
    node200 = None
    node196 = None
    node121 = None
    node122 = None

    for n in wf["nodes"]:
        nid = n["id"]
        if nid in drop_ids:
            continue
        if nid == 127:
            n["widgets_values"] = ["minimax_h3_ref2va_pruned_turbo_int8_convrot.safetensors", "default"]
        elif nid == 192:
            wv = list(n.get("widgets_values") or [])
            if len(wv) >= 2:
                wv[1] = 0.0
            n["widgets_values"] = wv
        elif nid == 145:
            wv = list(n.get("widgets_values") or [])
            if len(wv) >= 3:
                wv[2] = megapixels
            n["widgets_values"] = wv
        elif nid == 185:
            n["widgets_values"] = ["simple", steps, 1]
        elif nid == 132:
            n["widgets_values"] = [3.0]
        elif nid == 186:
            n["type"] = "PrimitiveStringMultiline"
            n["title"] = "Prompt"
            n["inputs"] = [{"name": "value", "type": "STRING", "widget": {"name": "value"}, "link": None}]
            n["outputs"] = [{"name": "STRING", "type": "STRING", "links": [334]}]
            n["widgets_values"] = ["A bright studio portrait speaking softly."]
        elif nid == 141:
            n["type"] = "MiniMaxH3ReferenceToVideo"
            n["title"] = "MiniMax H3 Reference to Video"
            inputs = [
                {"name": "clip", "type": "CLIP", "link": 283},
                {"name": "vae", "type": "VAE", "link": 284},
                {"name": "audio_vae", "type": "VAE", "link": 285},
            ]
            for i in range(MAX_REF_IMAGES):
                inputs.append({"name": f"ref_images.ref_image_{i}", "type": "IMAGE", "link": 501 + i})
            inputs.append({"name": "ref_videos.ref_video_0", "type": "IMAGE", "link": 541})
            inputs.append({"name": "ref_video_audios.ref_video_audio_0", "type": "AUDIO", "link": 542})
            for i in range(MAX_REF_AUDIOS):
                inputs.append({"name": f"ref_audios.ref_audio_{i}", "type": "AUDIO", "link": 511 + i})
            inputs.extend([
                {"name": "prompt", "type": "STRING", "widget": {"name": "prompt"}, "link": 334},
                {"name": "width", "type": "INT", "widget": {"name": "width"}, "link": 296},
                {"name": "height", "type": "INT", "widget": {"name": "height"}, "link": 297},
                {"name": "length", "type": "INT", "widget": {"name": "length"}, "link": 298},
                {"name": "ref_image_size", "type": "COMBO", "widget": {"name": "ref_image_size"}, "link": None},
            ])
            n["inputs"] = inputs
        elif nid == 200:
            node200 = n
        elif nid == 196:
            node196 = n
        elif nid == 121:
            node121 = n
        elif nid == 122:
            node122 = n
        new_nodes.append(n)

    kept_ids = {n["id"] for n in new_nodes}

    # Bypass 219 in HD mode: 200[0] -> 209[0]
    if not single_pass and node200:
        for o in node200.get("outputs", []):
            if o.get("links") and 371 in o["links"]:
                o["links"] = [377 if x == 371 else x for x in o["links"]]

    # Slot offsets on node 141
    prompt_slot = 3 + MAX_REF_IMAGES + 2 + MAX_REF_AUDIOS
    width_slot = prompt_slot + 1
    height_slot = prompt_slot + 2
    length_slot = prompt_slot + 3
    vid_slot = 3 + MAX_REF_IMAGES
    vidaud_slot = vid_slot + 1
    aud_base_slot = vidaud_slot + 1

    new_links = []
    for lk in wf["links"]:
        lid, sn, ss, dn, ds, tp = lk
        if lid in (291, 371):
            continue
        if lid == 377 and not single_pass:
            lk = [377, 200, 0, 209, 0, "MODEL"]
            sn, dn = 200, 209
        if sn not in kept_ids or dn not in kept_ids:
            continue
        if lid == 334:
            lk = [334, 186, 0, 141, prompt_slot, "STRING"]
        elif lid == 296:
            lk = [296, 145, 1, 141, width_slot, "INT"]
        elif lid == 297:
            lk = [297, 145, 2, 141, height_slot, "INT"]
        elif lid == 298:
            lk = [298, 131, 1, 141, length_slot, "INT"]
        new_links.append(lk)

    # Single-pass wiring: 196(LTXVSeparateAVLatent) -> 122(VAEDecode) & 121(VAEDecodeAudio)
    if single_pass and node196:
        if not voice_only and node122:
            node196["outputs"][0]["links"] = [601]
            node122["inputs"][0]["link"] = 601
            new_links.append([601, 196, 0, 122, 0, "LATENT"])
        else:
            node196["outputs"][0]["links"] = []
        if node121:
            node196["outputs"][1]["links"] = [602]
            node121["inputs"][0]["link"] = 602
            new_links.append([602, 196, 1, 121, 0, "LATENT"])

    # Voice-only output: 121(VAEDecodeAudio) -> 130(SaveAudioAdvanced FLAC)
    if voice_only and node121:
        node121["outputs"][0]["links"] = [603]
        new_nodes.append({
            "id": 130,
            "type": "SaveAudioAdvanced",
            "pos": [1800, 200],
            "size": [320, 160],
            "flags": {},
            "order": 30,
            "mode": 0,
            "inputs": [
                {"name": "audio", "type": "AUDIO", "link": 603},
                {"name": "filename_prefix", "type": "STRING", "widget": {"name": "filename_prefix"}, "link": None},
                {"name": "format", "type": "COMBO", "widget": {"name": "format"}, "link": None},
            ],
            "outputs": [],
            "properties": {"Node name for S&R": "SaveAudioAdvanced"},
            "widgets_values": ["MStudio/voice", "flac"],
        })
        new_links.append([603, 121, 0, 130, 0, "AUDIO"])

    # Clean dangling link references on kept nodes
    valid_lids = {lk[0] for lk in new_links}
    for n in new_nodes:
        for inp in n.get("inputs", []):
            if inp.get("link") is not None and inp["link"] not in valid_lids:
                inp["link"] = None
        for out in n.get("outputs", []):
            if isinstance(out.get("links"), list):
                out["links"] = [x for x in out["links"] if x in valid_lids]

    # Add 8 lazy-switched LoadImage slots (301..308 -> 311..318 -> 141)
    for i in range(MAX_REF_IMAGES):
        img_id = 301 + i
        sw_id = 311 + i
        l_in = 551 + i
        l_out = 501 + i
        new_nodes.append({
            "id": img_id, "type": "LoadImage", "pos": [-1600, -700 + i * 220], "size": [270, 190],
            "flags": {}, "order": 0, "mode": 0,
            "inputs": [{"name": "image", "type": "COMBO", "widget": {"name": "image"}, "link": None}],
            "outputs": [
                {"name": "IMAGE", "type": "IMAGE", "links": [l_in]},
                {"name": "MASK", "type": "MASK", "links": None},
            ],
            "properties": {"Node name for S&R": "LoadImage"},
            "widgets_values": [RH_DUMMY_PNG, "image"],
        })
        new_nodes.append({
            "id": sw_id, "type": "ComfySwitchNode", "pos": [-1240, -700 + i * 220], "size": [220, 110],
            "flags": {}, "order": 1, "mode": 0,
            "inputs": [
                {"name": "switch", "type": "BOOLEAN", "widget": {"name": "switch"}, "link": None},
                {"name": "on_false", "type": "*", "link": None},
                {"name": "on_true", "type": "*", "link": l_in},
            ],
            "outputs": [{"name": "output", "type": "*", "links": [l_out]}],
            "properties": {"Node name for S&R": "ComfySwitchNode"},
            "widgets_values": [False],
        })
        new_links.append([l_in, img_id, 0, sw_id, 2, "IMAGE"])
        new_links.append([l_out, sw_id, 0, 141, 3 + i, "IMAGE"])

    # Add 4 lazy-switched LoadAudio slots (321..324 -> 331..334 -> 141)
    for i in range(MAX_REF_AUDIOS):
        aud_id = 321 + i
        sw_id = 331 + i
        l_in = 571 + i
        l_out = 511 + i
        new_nodes.append({
            "id": aud_id, "type": "LoadAudio", "pos": [-1600, 1200 + i * 190], "size": [270, 140],
            "flags": {}, "order": 0, "mode": 0,
            "inputs": [{"name": "audio", "type": "COMBO", "widget": {"name": "audio"}, "link": None}],
            "outputs": [{"name": "AUDIO", "type": "AUDIO", "links": [l_in]}],
            "properties": {"Node name for S&R": "LoadAudio"},
            "widgets_values": [RH_DUMMY_WAV, "", ""],
        })
        new_nodes.append({
            "id": sw_id, "type": "ComfySwitchNode", "pos": [-1240, 1200 + i * 190], "size": [220, 110],
            "flags": {}, "order": 1, "mode": 0,
            "inputs": [
                {"name": "switch", "type": "BOOLEAN", "widget": {"name": "switch"}, "link": None},
                {"name": "on_false", "type": "*", "link": None},
                {"name": "on_true", "type": "*", "link": l_in},
            ],
            "outputs": [{"name": "output", "type": "*", "links": [l_out]}],
            "properties": {"Node name for S&R": "ComfySwitchNode"},
            "widgets_values": [False],
        })
        new_links.append([l_in, aud_id, 0, sw_id, 2, "AUDIO"])
        new_links.append([l_out, sw_id, 0, 141, aud_base_slot + i, "AUDIO"])

    # Add 1 lazy-switched VHS_LoadVideo slot (341 -> 342 frames / 343 audio -> 141)
    new_nodes.append({
        "id": 341, "type": "VHS_LoadVideo", "pos": [-1600, 2100], "size": [280, 260],
        "flags": {}, "order": 0, "mode": 0,
        "inputs": [
            {"name": "meta_batch", "type": "VHS_BatchManager", "link": None},
            {"name": "vae", "type": "VAE", "link": None},
        ],
        "outputs": [
            {"name": "IMAGE", "type": "IMAGE", "links": [581]},
            {"name": "frame_count", "type": "INT", "links": None},
            {"name": "audio", "type": "AUDIO", "links": [582]},
            {"name": "video_info", "type": "VHS_VIDEOINFO", "links": None},
        ],
        "properties": {"Node name for S&R": "VHS_LoadVideo"},
        "widgets_values": {
            "video": RH_DUMMY_MP4,
            "force_rate": 24,
            "custom_width": 0,
            "custom_height": 0,
            "frame_load_cap": 0,
            "skip_first_frames": 0,
            "select_every_nth": 1,
            "format": "None",
        },
    })
    new_nodes.append({
        "id": 342, "type": "ComfySwitchNode", "pos": [-1240, 2100], "size": [220, 110],
        "flags": {}, "order": 1, "mode": 0,
        "inputs": [
            {"name": "switch", "type": "BOOLEAN", "widget": {"name": "switch"}, "link": None},
            {"name": "on_false", "type": "*", "link": None},
            {"name": "on_true", "type": "*", "link": 581},
        ],
        "outputs": [{"name": "output", "type": "*", "links": [541]}],
        "properties": {"Node name for S&R": "ComfySwitchNode"},
        "widgets_values": [False],
    })
    new_nodes.append({
        "id": 343, "type": "ComfySwitchNode", "pos": [-1240, 2240], "size": [220, 110],
        "flags": {}, "order": 1, "mode": 0,
        "inputs": [
            {"name": "switch", "type": "BOOLEAN", "widget": {"name": "switch"}, "link": None},
            {"name": "on_false", "type": "*", "link": None},
            {"name": "on_true", "type": "*", "link": 582},
        ],
        "outputs": [{"name": "output", "type": "*", "links": [542]}],
        "properties": {"Node name for S&R": "ComfySwitchNode"},
        "widgets_values": [False],
    })
    new_links.extend([
        [581, 341, 0, 342, 2, "IMAGE"],
        [582, 341, 2, 343, 2, "AUDIO"],
        [541, 342, 0, 141, vid_slot, "IMAGE"],
        [542, 343, 0, 141, vidaud_slot, "AUDIO"],
    ])

    # Re-ensure link IDs on node 141 inputs are synced
    for n in new_nodes:
        if n["id"] == 141:
            for i in range(MAX_REF_IMAGES):
                n["inputs"][3 + i]["link"] = 501 + i
            n["inputs"][vid_slot]["link"] = 541
            n["inputs"][vidaud_slot]["link"] = 542
            for i in range(MAX_REF_AUDIOS):
                n["inputs"][aud_base_slot + i]["link"] = 511 + i

    wf["nodes"] = new_nodes
    wf["links"] = new_links
    wf["last_node_id"] = max(n["id"] for n in new_nodes) + 1
    wf["last_link_id"] = max(lk[0] for lk in new_links) + 1
    return wf


SRC_IDEO_T2I = ROOT / "config" / "workflows" / "image_ideogram_4_6_text_to_image.json"
SRC_IDEO_EDIT = ROOT / "config" / "workflows" / "image_ideogram_4_6_image_edit.json"


def _build_ideogram46_t2i(src_wf: dict) -> dict:
    wf = copy.deepcopy(src_wf)
    for n in wf["nodes"]:
        nid = n["id"]
        if nid == 5:
            n["widgets_values"] = ["A clean studio photograph of a minimalist white ceramic mug on a bright oak desk, soft natural daylight."]
            n.pop("widgets_values_named", None)
        elif nid == 7:
            n["widgets_values"] = ["", 42, "fixed", 2048, 0.7, 20, 0.8]
            n.pop("widgets_values_named", None)
        elif nid == 16:
            n["widgets_values"] = ["16:9 (Widescreen)", 2.0, 32]
            n.pop("widgets_values_named", None)
        elif nid == 18:
            n["widgets_values"] = ["MStudio/asset_t2i"]
            n.pop("widgets_values_named", None)
    return wf


def _build_ideogram46_edit(src_wf: dict) -> dict:
    """Ideogram 4.6 I2I + multi-ref (8 slots total: 55 + 302..308 gated by 312..318) + Snapback switch 62."""
    wf = copy.deepcopy(src_wf)
    new_nodes = []
    for n in wf["nodes"]:
        nid = n["id"]
        if nid == 63:  # drop ImageCompare UI-only node
            continue
        if nid == 5:
            n["widgets_values"] = ["Keep the exact composition and lighting, change the background to a clean bright studio."]
            n.pop("widgets_values_named", None)
        elif nid == 55:
            n["widgets_values"] = [RH_DUMMY_PNG, "image"]
            n.pop("widgets_values_named", None)
        elif nid == 56:
            n["mode"] = 0  # activate ResizeImageMaskNode (template had mode=4)
            n["widgets_values"] = ["stretch to multiple", 32, "lanczos"]
            n.pop("widgets_values_named", None)
        elif nid == 7:
            n["widgets_values"] = ["", 42, "fixed", 2048, 0.7, 20, 0.8]
            n.pop("widgets_values_named", None)
            base_in = [inp for inp in n.get("inputs", []) if not str(inp.get("name", "")).startswith("images.image")]
            base_in.append({"name": "images.image1", "shape": 7, "type": "IMAGE", "link": 41})
            for idx in range(2, MAX_REF_IMAGES + 1):
                base_in.append({"name": f"images.image{idx}", "shape": 7, "type": "IMAGE", "link": 700 + idx})
            n["inputs"] = base_in
        elif nid == 59:
            n["widgets_values"] = ["keep resolution"]
            n.pop("widgets_values_named", None)
            base_in = [inp for inp in n.get("inputs", []) if not str(inp.get("name", "")).startswith("images.image")]
            base_in.append({"name": "images.image0", "shape": 7, "type": "IMAGE", "link": 49})
            for idx in range(2, MAX_REF_IMAGES + 1):
                base_in.append({"name": f"images.image{idx - 1}", "shape": 7, "type": "IMAGE", "link": 720 + idx})
            n["inputs"] = base_in
        elif nid == 61:
            n["widgets_values"] = [8.0, 6.0, 40.0, True]
            n.pop("widgets_values_named", None)
        elif nid == 14:
            # 14(VAEDecode) -> 61(Snapback) [link 44] AND 62(ComfySwitchNode.on_false) [link 741]
            n["outputs"][0]["links"] = [44, 741]
        elif nid == 18:
            n["inputs"][0]["link"] = 742
            n["outputs"] = [{"name": "images", "type": "IMAGE", "links": None}]
            n["widgets_values"] = ["MStudio/asset_edit"]
            n.pop("widgets_values_named", None)
        new_nodes.append(n)

    # Update node 56 outputs: feeds 60(36), 59(49), 7(41), 61(43)
    for n in new_nodes:
        if n["id"] == 55:
            n["outputs"][0]["links"] = [29]
        elif n["id"] == 56:
            n["outputs"][0]["links"] = [36, 49, 41, 43]
        elif n["id"] == 61:
            n["outputs"][0]["links"] = [45]

    new_links = []
    for lk in wf["links"]:
        lid, sn, ss, dn, ds, tp = lk
        if dn == 63 or sn == 63:
            continue
        if lid == 41:
            lk = [41, 56, 0, 7, 5, "IMAGE"]
        elif lid == 43:
            lk = [43, 56, 0, 61, 1, "IMAGE"]
        elif lid == 45:
            lk = [45, 61, 0, 62, 2, "IMAGE"]
        new_links.append(lk)

    # Add node 62: ComfySwitchNode for optional Snapback (True=edit snapback, False=preshot raw VAEDecode)
    new_nodes.append({
        "id": 62, "type": "ComfySwitchNode", "pos": [2920, 760], "size": [220, 110],
        "flags": {}, "order": 24, "mode": 0,
        "inputs": [
            {"name": "switch", "type": "BOOLEAN", "widget": {"name": "switch"}, "link": None},
            {"name": "on_false", "type": "*", "link": 741},
            {"name": "on_true", "type": "*", "link": 45},
        ],
        "outputs": [{"name": "output", "type": "*", "links": [742]}],
        "title": "Use Snapback (False for preshot)",
        "properties": {"Node name for S&R": "ComfySwitchNode"},
        "widgets_values": [True],
    })
    new_links.append([741, 14, 0, 62, 1, "IMAGE"])
    new_links.append([742, 62, 0, 18, 0, "IMAGE"])

    # Add extra 7 lazy-switched LoadImage(302..308) -> ResizeImageMaskNode(322..328) -> ComfySwitchNode(312..318)
    # wired in identical order to BOTH node 7 (images.image2..8) and node 59 (images.image1..7)
    for idx in range(2, MAX_REF_IMAGES + 1):
        load_id = 300 + idx
        res_id = 320 + idx
        sw_id = 310 + idx
        l_lr = 750 + idx
        l_rs = 760 + idx
        l_to_7 = 700 + idx
        l_to_59 = 720 + idx
        y = 1700 + (idx - 2) * 240
        new_nodes.append({
            "id": load_id, "type": "LoadImage", "pos": [550, y], "size": [270, 190],
            "flags": {}, "order": 0, "mode": 0,
            "inputs": [{"name": "image", "type": "COMBO", "widget": {"name": "image"}, "link": None}],
            "outputs": [
                {"name": "IMAGE", "type": "IMAGE", "links": [l_lr]},
                {"name": "MASK", "type": "MASK", "links": None},
            ],
            "properties": {"Node name for S&R": "LoadImage"},
            "widgets_values": [RH_DUMMY_PNG, "image"],
        })
        new_nodes.append({
            "id": res_id, "type": "ResizeImageMaskNode", "pos": [880, y], "size": [260, 110],
            "flags": {}, "order": 1, "mode": 0,
            "inputs": [{"name": "input", "type": "IMAGE,MASK", "link": l_lr}],
            "outputs": [{"name": "resized", "type": "IMAGE", "links": [l_rs]}],
            "properties": {"Node name for S&R": "ResizeImageMaskNode"},
            "widgets_values": ["stretch to multiple", 32, "lanczos"],
        })
        new_nodes.append({
            "id": sw_id, "type": "ComfySwitchNode", "pos": [1200, y], "size": [220, 110],
            "flags": {}, "order": 2, "mode": 0,
            "inputs": [
                {"name": "switch", "type": "BOOLEAN", "widget": {"name": "switch"}, "link": None},
                {"name": "on_false", "type": "*", "link": None},
                {"name": "on_true", "type": "*", "link": l_rs},
            ],
            "outputs": [{"name": "output", "type": "*", "links": [l_to_7, l_to_59]}],
            "properties": {"Node name for S&R": "ComfySwitchNode"},
            "widgets_values": [False],
        })
        new_links.extend([
            [l_lr, load_id, 0, res_id, 0, "IMAGE"],
            [l_rs, res_id, 0, sw_id, 2, "IMAGE"],
            [l_to_7, sw_id, 0, 7, 4 + idx, "IMAGE"],
            [l_to_59, sw_id, 0, 59, 3 + idx, "IMAGE"],
        ])

    wf["nodes"] = new_nodes
    wf["links"] = new_links
    wf["last_node_id"] = max(n["id"] for n in new_nodes) + 1
    wf["last_link_id"] = max(lk[0] for lk in new_links) + 1
    return wf


def _build_asset_video_depth() -> dict:
    """RunningHub UI-format workflow for api_asset_video_depth.json.

    Standardized Node ID Contract (shared with app/comfy_runner.py):
      - 1 : VHS_LoadVideo (video)
      - 2 : DepthAnythingV2Preprocessor (depth_anything_v2_vitb.pth, resolution=512)
      - 3 : VHS_VideoCombine (filename_prefix, video/h264-mp4, 24fps)
    """
    nodes = [
        {
            "id": 1,
            "type": "VHS_LoadVideo",
            "pos": [100, 120],
            "size": [280, 260],
            "flags": {},
            "order": 0,
            "mode": 0,
            "inputs": [
                {"name": "meta_batch", "type": "VHS_BatchManager", "link": None},
                {"name": "vae", "type": "VAE", "link": None},
            ],
            "outputs": [
                {"name": "IMAGE", "type": "IMAGE", "links": [1]},
                {"name": "frame_count", "type": "INT", "links": None},
                {"name": "audio", "type": "AUDIO", "links": None},
                {"name": "video_info", "type": "VHS_VIDEOINFO", "links": None},
            ],
            "properties": {"Node name for S&R": "VHS_LoadVideo"},
            "widgets_values": {
                "video": RH_DUMMY_MP4,
                "force_rate": 24,
                "custom_width": 0,
                "custom_height": 0,
                "frame_load_cap": 0,
                "skip_first_frames": 0,
                "select_every_nth": 1,
                "format": "None",
            },
        },
        {
            "id": 2,
            "type": "DepthAnythingV2Preprocessor",
            "pos": [460, 140],
            "size": [320, 110],
            "flags": {},
            "order": 1,
            "mode": 0,
            "inputs": [
                {"name": "image", "type": "IMAGE", "link": 1},
            ],
            "outputs": [
                {"name": "IMAGE", "type": "IMAGE", "links": [2]},
            ],
            "properties": {"Node name for S&R": "DepthAnythingV2Preprocessor"},
            "widgets_values": ["depth_anything_v2_vitb.pth", 512],
        },
        {
            "id": 3,
            "type": "VHS_VideoCombine",
            "pos": [860, 100],
            "size": [320, 320],
            "flags": {},
            "order": 2,
            "mode": 0,
            "inputs": [
                {"name": "images", "type": "IMAGE", "link": 2},
                {"name": "audio", "type": "AUDIO", "link": None},
                {"name": "meta_batch", "type": "VHS_BatchManager", "link": None},
                {"name": "vae", "type": "VAE", "link": None},
            ],
            "outputs": [
                {"name": "Filenames", "type": "VHS_FILENAMES", "links": None},
            ],
            "properties": {"Node name for S&R": "VHS_VideoCombine"},
            "widgets_values": {
                "frame_rate": 24,
                "loop_count": 0,
                "filename_prefix": "MStudio/Depth_Video",
                "format": "video/h264-mp4",
                "pix_fmt": "yuv420p",
                "crf": 19,
                "save_metadata": True,
                "trim_to_audio": False,
                "pingpong": False,
                "save_output": True,
            },
        },
    ]
    links = [
        [1, 1, 0, 2, 0, "IMAGE"],
        [2, 2, 0, 3, 0, "IMAGE"],
    ]
    return {
        "last_node_id": 4,
        "last_link_id": 3,
        "nodes": nodes,
        "links": links,
        "groups": [],
        "config": {},
        "extra": {"ds": {"scale": 1.0, "offset": [0, 0]}},
        "version": 0.4,
    }


def main():
    src = json.loads(SRC_UI.read_text(encoding="utf-8-sig"))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    specs = [
        ("RH_H3_R2V_HD.json", dict(megapixels=0.5, steps=8, single_pass=False, voice_only=False)),
        ("RH_H3_R2V_Draft.json", dict(megapixels=0.2, steps=2, single_pass=True, voice_only=False)),
        ("RH_H3_Voice.json", dict(megapixels=0.1, steps=10, single_pass=True, voice_only=True)),
    ]
    for fname, kw in specs:
        built = _build_base(src, **kw)
        dst = OUT_DIR / fname
        dst.write_text(json.dumps(built, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"BUILT {fname}: {len(built['nodes'])} nodes, {len(built['links'])} links")

    if SRC_IDEO_T2I.exists():
        b_t2i = _build_ideogram46_t2i(json.loads(SRC_IDEO_T2I.read_text(encoding="utf-8-sig")))
        (OUT_DIR / "RH_Ideogram46_T2I.json").write_text(json.dumps(b_t2i, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"BUILT RH_Ideogram46_T2I.json: {len(b_t2i['nodes'])} nodes, {len(b_t2i['links'])} links")
    if SRC_IDEO_EDIT.exists():
        b_ed = _build_ideogram46_edit(json.loads(SRC_IDEO_EDIT.read_text(encoding="utf-8-sig")))
        (OUT_DIR / "RH_Ideogram46_Edit.json").write_text(json.dumps(b_ed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"BUILT RH_Ideogram46_Edit.json: {len(b_ed['nodes'])} nodes, {len(b_ed['links'])} links")

    b_depth = _build_asset_video_depth()
    (OUT_DIR / "RH_Asset_Video_Depth.json").write_text(json.dumps(b_depth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"BUILT RH_Asset_Video_Depth.json: {len(b_depth['nodes'])} nodes, {len(b_depth['links'])} links")


if __name__ == "__main__":
    main()
