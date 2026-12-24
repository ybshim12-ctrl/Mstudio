# -*- coding: utf-8 -*-
"""Review pack generator for MStudio.

Exports visual/audio/video review files into a single flat folder (data/reviews/):
  - Image assets & clip preshots -> 4x3 labeled contact sheet PNGs (12 tiles/page)
  - Video assets & clip draft/main -> labeled concatenated MP4s (20 clips/part)
  - Audio assets (voices) -> dark-card labeled MP4s (20 audios/part)
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif", ".bmp", ".avif"}
VIDEO_EXTS = {".mp4", ".m4v", ".webm", ".mov"}
AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac"}


def _load_font(size: int):
    candidates = [
        r"C:\Windows\Fonts\malgunbd.ttf",
        r"C:\Windows\Fonts\malgun.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
    ]
    for fp in candidates:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _find_ffmpeg() -> str:
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    raise RuntimeError("ffmpeg를 찾을 수 없어요. PATH에 ffmpeg가 설치되어 있어야 영상/오디오 검수 파일을 만들 수 있어요.")


def _has_audio_stream(ffmpeg_bin: str, media_path: Path) -> bool:
    ffprobe = str(Path(ffmpeg_bin).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe"))
    if not os.path.exists(ffprobe):
        ffprobe = shutil.which("ffprobe") or ""
    if not ffprobe:
        return True
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(media_path)],
            capture_output=True, text=True, timeout=15,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        return bool(r.stdout.strip())
    except Exception:
        return True


def _run_ffmpeg(args: list[str], timeout: int = 300):
    r = subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=0x08000000 if os.name == "nt" else 0,
    )
    if r.returncode != 0:
        err = (r.stderr or r.stdout or "").strip()[-400:]
        raise RuntimeError(f"ffmpeg 실패: {err}")


def _clean_prefix(out_dir: Path, pattern: str):
    if not out_dir.exists():
        return
    for p in out_dir.glob(pattern):
        try:
            p.unlink()
        except OSError:
            pass


def make_image_sheets(
    items: list[dict],
    out_dir: Path,
    prefix: str,
    cols: int = 4,
    rows: int = 3,
    tile_w: int = 640,
    tile_h: int = 360,
) -> list[Path]:
    """Create 4x3 labeled contact sheet PNGs (up to 12 tiles per page)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    _clean_prefix(out_dir, f"{prefix}_*.png")
    if not items:
        return []

    per_page = cols * rows
    pad = 12
    bar_h = 34
    font = _load_font(18)
    saved: list[Path] = []

    for page_idx in range(0, len(items), per_page):
        chunk = items[page_idx:page_idx + per_page]
        use_cols = min(cols, len(chunk))
        use_rows = math.ceil(len(chunk) / use_cols)
        canvas_w = pad + use_cols * (tile_w + pad)
        canvas_h = pad + use_rows * (tile_h + bar_h + pad)
        canvas = Image.new("RGB", (canvas_w, canvas_h), (20, 23, 28))
        draw = ImageDraw.Draw(canvas)

        for i, item in enumerate(chunk):
            r, c = divmod(i, use_cols)
            x0 = pad + c * (tile_w + pad)
            y0 = pad + r * (tile_h + bar_h + pad)

            # Header label bar
            draw.rectangle([x0, y0, x0 + tile_w, y0 + bar_h], fill=(34, 39, 49))
            label = str(item.get("label") or "")
            if len(label) > 48:
                label = label[:45] + "…"
            draw.text((x0 + 10, y0 + 6), label, fill=(240, 244, 248), font=font)

            # Image tile box
            img_y0 = y0 + bar_h
            draw.rectangle([x0, img_y0, x0 + tile_w, img_y0 + tile_h], fill=(12, 14, 18), outline=(52, 58, 70))
            try:
                with Image.open(item["path"]) as im:
                    rgb = im.convert("RGB")
                    fitted = ImageOps.contain(rgb, (tile_w - 4, tile_h - 4), Image.Resampling.LANCZOS)
                    px = x0 + (tile_w - fitted.width) // 2
                    py = img_y0 + (tile_h - fitted.height) // 2
                    canvas.paste(fitted, (px, py))
            except Exception:
                draw.text((x0 + 16, img_y0 + 16), "(이미지 로드 실패)", fill=(248, 113, 113), font=font)

        page_no = page_idx // per_page + 1
        dst = out_dir / f"{prefix}_{page_no:02d}.png"
        canvas.save(dst, format="PNG", optimize=True)
        saved.append(dst)
    return saved


def _make_badge_png(label: str, dst: Path):
    """Render a crisp semi-transparent RGBA corner badge for video overlay."""
    font = _load_font(22)
    text = str(label or "")
    if len(text) > 44:
        text = text[:41] + "…"
    dummy = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    d0 = ImageDraw.Draw(dummy)
    bbox = d0.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 14, 8
    im = Image.new("RGBA", (tw + pad_x * 2, th + pad_y * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, im.width - 1, im.height - 1], radius=8, fill=(15, 23, 42, 205), outline=(245, 158, 11, 230), width=2)
    d.text((pad_x, pad_y - bbox[1]), text, fill=(255, 255, 255, 255), font=font)
    im.save(dst, format="PNG")


def _make_audio_card_png(label: str, dst: Path, width: int = 640, height: int = 360):
    """Render a clean dark card PNG with centered audio filename label."""
    im = Image.new("RGB", (width, height), (18, 22, 29))
    d = ImageDraw.Draw(im)
    font_sm = _load_font(18)
    font_lg = _load_font(28)
    d.text((24, 24), "AUDIO REVIEW", fill=(245, 158, 11), font=font_sm)
    text = str(label or "")
    if len(text) > 40:
        text = text[:37] + "…"
    bbox = d.textbbox((0, 0), text, font=font_lg)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    d.text(((width - tw) // 2, (height - th) // 2), text, fill=(245, 247, 250), font=font_lg)
    im.save(dst, format="PNG")


def make_video_parts(
    items: list[dict],
    out_dir: Path,
    prefix: str,
    max_per_part: int = 20,
    width: int = 960,
    height: int = 540,
) -> list[Path]:
    """Concatenate videos into labeled 960x540 MP4 parts (up to 20 per part)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    _clean_prefix(out_dir, f"{prefix}_*.mp4")
    if not items:
        return []
    ff = _find_ffmpeg()
    saved: list[Path] = []

    with tempfile.TemporaryDirectory(prefix="mstudio_rev_vid_") as td:
        tdir = Path(td)
        for start in range(0, len(items), max_per_part):
            chunk = items[start:start + max_per_part]
            end = start + len(chunk)
            seg_paths: list[Path] = []
            for idx, item in enumerate(chunk):
                badge = tdir / f"badge_{start + idx}.png"
                seg = tdir / f"seg_{start + idx}.mp4"
                _make_badge_png(item["label"], badge)
                has_aud = _has_audio_stream(ff, item["path"])
                vf = (
                    f"[0:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,fps=24,format=yuv420p[base];"
                    f"[base][1:v]overlay=14:14[vout]"
                )
                if has_aud:
                    cmd = [
                        ff, "-y", "-i", str(item["path"]), "-i", str(badge),
                        "-filter_complex", vf,
                        "-map", "[vout]", "-map", "0:a:0",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                        "-movflags", "+faststart", str(seg),
                    ]
                else:
                    cmd = [
                        ff, "-y", "-i", str(item["path"]), "-i", str(badge),
                        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                        "-filter_complex", vf,
                        "-map", "[vout]", "-map", "2:a:0", "-shortest",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                        "-movflags", "+faststart", str(seg),
                    ]
                _run_ffmpeg(cmd)
                seg_paths.append(seg)

            dst = out_dir / f"{prefix}_{start + 1:02d}-{end:02d}.mp4"
            if len(seg_paths) == 1:
                shutil.copy2(seg_paths[0], dst)
            else:
                list_file = tdir / f"concat_{start}.txt"
                list_file.write_text(
                    "\n".join(f"file '{str(p).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for p in seg_paths),
                    encoding="utf-8",
                )
                _run_ffmpeg([
                    ff, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
                    "-c", "copy", "-movflags", "+faststart", str(dst),
                ])
            saved.append(dst)
    return saved


def make_audio_video_parts(
    items: list[dict],
    out_dir: Path,
    prefix: str,
    max_per_part: int = 20,
    width: int = 640,
    height: int = 360,
) -> list[Path]:
    """Convert audio assets into labeled dark-card MP4 parts (up to 20 per part)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    _clean_prefix(out_dir, f"{prefix}_*.mp4")
    if not items:
        return []
    ff = _find_ffmpeg()
    saved: list[Path] = []

    with tempfile.TemporaryDirectory(prefix="mstudio_rev_aud_") as td:
        tdir = Path(td)
        for start in range(0, len(items), max_per_part):
            chunk = items[start:start + max_per_part]
            end = start + len(chunk)
            seg_paths: list[Path] = []
            for idx, item in enumerate(chunk):
                card = tdir / f"card_{start + idx}.png"
                seg = tdir / f"aseg_{start + idx}.mp4"
                _make_audio_card_png(item["label"], card, width=width, height=height)
                _run_ffmpeg([
                    ff, "-y", "-loop", "1", "-framerate", "2", "-i", str(card),
                    "-i", str(item["path"]),
                    "-c:v", "libx264", "-tune", "stillimage", "-preset", "veryfast", "-crf", "28",
                    "-r", "24", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                    "-shortest", "-movflags", "+faststart", str(seg),
                ])
                seg_paths.append(seg)

            dst = out_dir / f"{prefix}_{start + 1:02d}-{end:02d}.mp4"
            if len(seg_paths) == 1:
                shutil.copy2(seg_paths[0], dst)
            else:
                list_file = tdir / f"aconcat_{start}.txt"
                list_file.write_text(
                    "\n".join(f"file '{str(p).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for p in seg_paths),
                    encoding="utf-8",
                )
                _run_ffmpeg([
                    ff, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
                    "-c", "copy", "-movflags", "+faststart", str(dst),
                ])
            saved.append(dst)
    return saved


def export_assets_review(work: dict, media_dir: Path, out_dir: Path) -> dict:
    wid = work["id"]
    imgs, vids, auds = [], [], []
    for idx, a in enumerate(work.get("assets", []), start=1):
        fid = str(a.get("file_id") or "").strip()
        fname = str(a.get("file_name") or "").strip()
        if not fid:
            continue
        p = media_dir / wid / fid
        if not p.exists():
            continue
        ext = os.path.splitext(fname)[1].lower()
        label = f"{idx:02d}. {fname or fid[:8]}"
        if ext in IMAGE_EXTS:
            imgs.append({"path": p, "label": label})
        elif ext in VIDEO_EXTS:
            vids.append({"path": p, "label": label})
        elif ext in AUDIO_EXTS:
            auds.append({"path": p, "label": label})

    files: list[Path] = []
    files.extend(make_image_sheets(imgs, out_dir, "assets_sheet"))
    files.extend(make_video_parts(vids, out_dir, "assets_videos"))
    files.extend(make_audio_video_parts(auds, out_dir, "assets_voices"))
    return {
        "ok": True,
        "folder": str(out_dir),
        "files": [f.name for f in files],
        "counts": {"images": len(imgs), "videos": len(vids), "audios": len(auds)},
    }


def export_clips_review(work: dict, media_dir: Path, out_dir: Path, kind: str = "draft") -> dict:
    if kind not in ("preshot", "draft", "main"):
        raise ValueError("target은 preshot, draft, main 중 하나여야 해요.")
    wid = work["id"]
    items = []
    for idx, c in enumerate(work.get("clips", []), start=1):
        fid = str(c.get(f"{kind}_id") or "").strip()
        fname = str(c.get(f"{kind}_name") or "").strip()
        if not fid:
            continue
        p = media_dir / wid / fid
        if not p.exists():
            continue
        sec = c.get("seconds")
        sec_txt = f" ({sec}s)" if sec else ""
        items.append({"path": p, "label": f"#{idx:02d}{sec_txt} {fname}".strip()})

    if kind == "preshot":
        files = make_image_sheets(items, out_dir, "clips_preshot_sheet")
    else:
        files = make_video_parts(items, out_dir, f"clips_{kind}")
    return {
        "ok": True,
        "folder": str(out_dir),
        "files": [f.name for f in files],
        "count": len(items),
        "kind": kind,
    }
