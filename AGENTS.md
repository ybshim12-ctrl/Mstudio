# Mstudio 0.1.3 — Agent Specification

## Hard Rules
- Run headless in the background. Never run `Mstudio.cmd` or open the user's browser.
- If UI inspection is required, use the agent's own headless browser on `http://127.0.0.1:8823`.
- Read existing work data (`GET /api/works/<id>`) before overwriting user-written **text** (answers, asset/clip prompts, finals notes); reuse pre-filled prompts as-is unless the user asks to revise them. Conversely, **never hold newly generated or regenerated media files pending approval** — immediately upload to `/media` and update (`PUT`) the corresponding asset/clip slot so the user can visually inspect them on the MStudio canvas.
- Never read `GET /api/tips` during normal runs; read it only when the user explicitly instructs you to troubleshoot a failure.

## Server CLI (Base URL: `http://127.0.0.1:8823`)
```
python app\agent.py start | stop | restart | status
```
- Returns single-line JSON. After code edits, run `restart` (`old_code: true` indicates stale process).

## Production Read Order
1. `GET /api/rules` — execution spec (workflows, resolution, mandatory formats)
2. `GET /api/prompt-guide` — Ideogram 4.6 Image / MiniMax H3 Ref2V formal prompt grammar
3. `GET /api/works/<id>/packet?format=md` & `GET /api/works/<id>` — source text, analysis, and any pre-filled `assets`/`clips`/`finals` prompts
4. `GET /api/workflows?format=api` & `GET /api/resources` — executable API workflows and enabled ComfyUI servers

## HTTP API (All non-`GET` requests require header `X-Mstudio: 1`)

### Config & ComfyUI
- `GET /llms.txt` | `GET /agents.md` — this specification in Markdown
- `GET /api/questions` | `GET /api/rules` | `GET /api/prompt-guide` | `GET /api/tips` *(troubleshooting only)*
- `GET /api/workflows(?format=api|ui)` | `GET/DELETE /api/workflows/<name>` | `POST /api/workflows?name=<name>` *(raw body)*
  - For heterogeneous ComfyUI nodes, adapt via `app/comfy_adapt.py` `adapt_workflow(server_url, wf)`. For multi-reference image edit / 대표 스틸, wire extra images via `comfy_adapt.attach_edit_images(wf, image_names)`. For video refs (`<Video N>`), wire `VHS_LoadVideo` via `comfy_adapt.attach_r2v_videos(wf, video_entries)`.
- `GET/POST /api/resources` | `PUT/DELETE /api/resources/<rid>` — `{type?: "comfyui"|"runninghub", url, traits, enabled, api_key?, workflow_ids?}` *(stored in `data/resources.json`; `api_key` masked in responses)*
- `GET /api/resources/probe(?all=1)` | `GET /api/resources/<rid>/probe` — check ComfyUI `/object_info` compatibility or RunningHub account/mapping status
- **RunningHub Bridge:**
  - `GET /api/runninghub/config` — invite URL & default base URL
  - `POST /api/runninghub/upload` — JSON `{rid?, work_id, media_id|source_id, file_type?}` or raw body `?rid=&name=&file_type=` → `{fileName, fileType}`
  - `POST /api/runninghub/run` — `{rid?, workflow?, workflow_id?, node_info_list?, wait?: true, poll_interval?, timeout?, register?: {work_id, target: "asset"|"clip_draft"|"clip_main"|"clip_preshot"|"final", clip_id?, prompt?, refs?, title?, edit_note?, audio_note?}}`
  - `POST /api/runninghub/status` — `{rid?, task_id}` → `{status, outputs, ...}`

### Works & Answers
- `GET /api/works` | `POST /api/works` `{name}` | `GET/PUT/DELETE /api/works/<id>` `{name}`
- `PUT /api/works/<id>/answer` `{key, value}` (`key: "source"` = source text)
- `GET /api/works/<id>/packet?format=json|md`

### Files & Production Boards
- **Sources:** `GET /api/works/<id>/sources` | `POST /api/works/<id>/sources?name=<name>` *(raw body)* | `GET/DELETE /api/works/<id>/sources/<fid>`
- **Media:** `GET /api/works/<id>/media` | `POST /api/works/<id>/media?name=<name>` *(raw body → returns `id`)* | `GET` *(Range supported)* / `DELETE /api/works/<id>/media/<mid>`
  - Upload binary to `/media` first, then link its `id` in `assets`, `clips`, or `finals`. Before passing references to ComfyUI workflows, upload files to the target ComfyUI server via `POST <server>/upload/image`.
- **Assets:** `GET/POST/PUT/DELETE /api/works/<id>/assets(/<aid>)` — `{file_id, file_name, workflow?, refs?, prompt?, keep_audio?}`
- **Ref-Video Prep:** `POST /api/works/<id>/ref-video-prep` — `{source_kind: "asset"|"source", source_id, ref_assets?, i2i_prompt?, make_depth?: true, make_i2i?: true, keep_audio?: false, create_clip?: true, auto_generate?: false, provider?: "comfyui"|"runninghub"}` *(extracts frame 0 via ffmpeg, registers `*_depth.mp4` + `*_styled.png` assets and optional pre-wired H3 clip draft)*
- **Clips:** `GET/POST/PUT/DELETE /api/works/<id>/clips(/<cid>)` — `{draft_id, draft_name, main_id, main_name, preshot_id, preshot_name, seconds?, seed?, prompt, refs}`
  - Confirm with user before clip generation whether to run Draft, 대표 스틸 (`preshot_*`), or both; do not feed preshot into video keyframes unless user instructs. `refs` accepts filename string array `["a.png", ...]` (auto-resolved against assets/sources) or objects (`{label, level?: "full"|"weak", ...}`) in `<Picture N>` / `<Audio N>` order.
- **Finals:** `GET/POST/PUT/DELETE /api/works/<id>/finals(/<fid>)` — `{title, file_id, file_name, edit_note, audio_note}`
- **Review Export:** `POST /api/works/<id>/review-export` `{target: "assets"|"preshot"|"draft"|"main"}` (writes labeled PNG sheets / MP4 parts into `data/reviews/`) | `POST /api/reviews/open`
- **Built-in Runner:** `POST /api/works/<id>/generate` `{target: "asset"|"assets_missing"|"clip_draft"|"clip_main"|"clip_preshot", id?, seed?, provider?: "comfyui"|"runninghub"}` *(default `"comfyui"`; strictly isolated — never fails over between local ComfyUI and paid RunningHub)* | `GET /api/jobs(?work_id=<id>)` | `POST /api/jobs/<jid>/cancel`
