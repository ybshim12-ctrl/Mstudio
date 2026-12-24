// Mstudio 0.1.3 - 작품 원작 입력, 서사·연출 분석, 컨텍스트 패킷 복사, 제작 보드.
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const bold = s => esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
const toast = m => { const t = $("#toast"); t.textContent = m; t.classList.add("show"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 2800); };
async function api(path, method = "GET", body) {
  const text = body === undefined ? undefined : JSON.stringify(body);
  const r = await fetch(path, { method, body: text, headers: { "Content-Type": "application/json", "X-Mstudio": "1" },
    keepalive: method === "PUT" && text.length < 15000 });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(d.error || "요청이 실패했어요."), { status: r.status });
  return d;
}

// ---------------------------------------------------------------- 문항 읽기: 글자는 바꾸지 않고 나누기만 한다
function parse(md) {
  const doc = { title: "", intro: [], sections: [] };
  let sec = null, item = null;
  for (const line of md.split(/\r?\n/)) {
    let m;
    if (!line.trim()) continue;
    if ((m = line.match(/^# (.+)$/))) doc.title = m[1];
    else if ((m = line.match(/^## (.+)$/))) { item = null; doc.sections.push(sec = { title: m[1], intro: [], items: [] }); }
    else if (sec && (m = line.match(/^(\d+)\. (.+)$/))) sec.items.push(item = { no: m[1], text: m[2], key: `${doc.sections.length}.${m[1]}` });
    else if (item) item.text += "\n" + line;
    else (sec || doc).intro.push(line);
  }
  return doc;
}

// ---------------------------------------------------------------- 저장
const dirty = new Map();                 // "작품id|문항" -> 아직 저장하지 않은 글
let flushing = null, timer = null, edits = 0;
const dkey = (wid, key) => `${wid}|${key}`;
function saveState(cls, text) { $("#saveBox").hidden = false; $("#saveDot").className = "dot " + cls; $("#saveText").textContent = text; }
function edited(wid, key, value) {
  dirty.set(dkey(wid, key), value); edits++;
  saveState("busy", "저장 중…");
  clearTimeout(timer); timer = setTimeout(flush, 500);
}
function flush() {
  clearTimeout(timer);
  return flushing ||= flushAll().finally(() => { flushing = null; if (dirty.size) timer = setTimeout(flush, 3000); });
}
async function flushAll() {
  while (dirty.size) {
    const [k, value] = dirty.entries().next().value, [wid, key] = k.split("|");
    try {
      await api(`/api/works/${wid}/answer`, "PUT", { key, value });
      if (dirty.get(k) === value) dirty.delete(k);
    } catch (e) {
      if (e.status === 404) { dirty.delete(k); toast("지워진 작품이라 저장하지 못했어요."); continue; }
      saveState("off", "저장 실패 · 다시 시도해요");
      return;
    }
  }
  if (!$("#saveBox").hidden) saveState("on", "저장됨");
}
window.addEventListener("beforeunload", e => { if (dirty.size) flush(); if (dirty.size || uploading) e.preventDefault(); });
window.addEventListener("pagehide", () => {
  for (const [k, value] of dirty) {
    const [wid, key] = k.split("|");
    api(`/api/works/${wid}/answer`, "PUT", { key, value }).catch(() => {});
  }
});

// ---------------------------------------------------------------- 규칙 마크다운 표시
const inlineMd = s => esc(s)
  .replace(/`([^`]+)`/g, "<code>$1</code>")
  .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
  .replace(/\*(.+?)\*/g, "<i>$1</i>");
function renderMd(md) {
  const lines = String(md || "").split(/\r?\n/), out = [];
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (!l.trim()) { i++; continue; }
    if (l.startsWith("```")) {
      const buf = []; i++;
      while (i < lines.length && !lines[i].startsWith("```")) buf.push(lines[i++]);
      i++;
      out.push(`<pre class="mdcode">${esc(buf.join("\n"))}</pre>`);
    } else if (/^---+$/.test(l.trim())) {
      out.push("<hr>"); i++;
    } else if (l.startsWith("# ")) {
      i++;
    } else if (l.startsWith("## ")) {
      out.push(`<h2>${inlineMd(l.slice(3))}</h2>`); i++;
    } else if (l.startsWith("### ")) {
      out.push(`<h3>${inlineMd(l.slice(4))}</h3>`); i++;
    } else if (l.startsWith("> ")) {
      const buf = [];
      while (i < lines.length && lines[i].startsWith("> ")) buf.push(lines[i++].slice(2));
      out.push(`<blockquote class="mdquote">${buf.map(inlineMd).join("<br>")}</blockquote>`);
    } else if (l.startsWith("|")) {
      const rows = [];
      while (i < lines.length && lines[i].startsWith("|")) rows.push(lines[i++]);
      const parseRow = r => r.replace(/^\||\|$/g, "").split("|").map(c => c.trim());
      if (rows.length >= 2) {
        const head = parseRow(rows[0]), body = rows.slice(2).map(parseRow);
        out.push(`<div class="mdtblwrap"><table class="mdtbl"><thead><tr>${head.map(c => `<th>${inlineMd(c)}</th>`).join("")}</tr></thead><tbody>${body.map(r => `<tr>${r.map(c => `<td>${inlineMd(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`);
      }
    } else if (/^\s*[-*] /.test(l)) {
      const items = [];
      while (i < lines.length && /^\s*[-*] /.test(lines[i])) {
        const sub = /^\s{2,}[-*] /.test(lines[i]);
        items.push(`<li class="${sub ? "sub" : ""}">${inlineMd(lines[i++].replace(/^\s*[-*] /, ""))}</li>`);
      }
      out.push(`<ul class="mdlist">${items.join("")}</ul>`);
    } else if (/^\d+\. /.test(l)) {
      const items = [];
      while (i < lines.length && /^\d+\. /.test(lines[i])) items.push(`<li>${inlineMd(lines[i++].replace(/^\d+\. /, ""))}</li>`);
      out.push(`<ol class="mdlist">${items.join("")}</ol>`);
    } else {
      out.push(`<p class="mdp">${inlineMd(l)}</p>`); i++;
    }
  }
  return out.join("");
}

// ---------------------------------------------------------------- 첫 화면
let doc = null, rulesText = null, promptGuideText = null, tipsText = null, wfList = [], resList = [], resProbes = {}, rhGuideOpen = {}, lastPaste = {}, jobsList = [], seenJobErrors = new Set(), genProvider = "comfyui", tab = 0, fillBoxOpen = false, refVideoBoxOpen = false, turn = 0, work = null, uploading = 0;
async function home(t) {
  const works = await api("/api/works");
  if (t !== turn) return;
  work = null;
  $("#main").innerHTML = `<div class="grid2">
    <div class="panel"><h2>작품</h2>${works.length ? `<div class="cards">${works.map(w => `<a class="pcard" href="#/w/${w.id}">
      <div class="row" style="justify-content:space-between"><b>${esc(w.name) || "(이름 없음)"}</b></div>
      <div class="row small muted" style="margin-top:6px;justify-content:space-between">
        <span>${esc(w.updated)}</span>
      </div></a>`).join("")}</div>` : `<p class="muted">아직 작품이 없어요.</p>`}</div>
    <div class="panel"><h2>새 작품</h2><form id="newForm"><input id="newName" placeholder="이름" aria-label="이름"><p><button>만들기</button></p></form></div></div>`;
  $("#newForm").onsubmit = async e => {
    e.preventDefault();
    const b = e.target.querySelector("button"); b.disabled = true;
    try { location.hash = "#/w/" + (await api("/api/works", "POST", { name: $("#newName").value })).id; }
    catch (err) { b.disabled = false; toast(err.message); }
  };
}

// ---------------------------------------------------------------- 작품 화면
async function workView(wid, t) {
  await flush();
  const w = await api(`/api/works/${wid}`);
  if (t !== turn) return;
  w.sources ||= []; w.answers ||= {};
  w.media ||= {}; w.assets ||= []; w.clips ||= []; w.finals ||= [];
  for (const [k, v] of dirty) {
    const [id, key] = k.split("|");
    if (id === wid) w.answers[key] = v;
  }
  work = w; tab = 0; fillBoxOpen = false; lastPaste = {};
  $("#main").innerHTML = `<div class="small"><a href="#/">← 작품</a></div>
    <div class="row head"><div><h1 id="wName"></h1><div class="muted small">${esc(doc.title)}</div></div>
      <div class="row"><button class="ghost small" id="renameBtn">이름 바꾸기</button><button class="ghost small" id="delBtn">삭제</button></div></div>
    <div class="tabs" id="tabs"></div><div id="tabBody"></div>`;
  $("#wName").textContent = w.name || "(이름 없음)";
  $("#renameBtn").onclick = async () => {
    const name = prompt("이름", w.name); if (name === null) return;
    try { await api(`/api/works/${wid}`, "PUT", { name }); w.name = name; $("#wName").textContent = name || "(이름 없음)"; } catch (e) { toast(e.message); }
  };
  $("#delBtn").onclick = async () => {
    if (!confirm("이 작품을 삭제할까요?")) return;
    try { await flush(); await api(`/api/works/${wid}`, "DELETE"); location.hash = "#/"; } catch (e) { toast(e.message); }
  };
  showTab(w);
}

function showTab(w) {                     // 0=원작, 1..N=분석, N+1=작동 규칙, N+2=에셋, N+3=클립, N+4=합본, N+5=제작 팁(부록)
  const n = doc.sections.length;
  const rulesIdx = n + 1, assetsIdx = n + 2, clipsIdx = n + 3, finalsIdx = n + 4, tipsIdx = n + 5;
  const btn = (title, i) => `<button class="tab ${i === tab ? "on" : ""}" data-i="${i}">${esc(title)}</button>`;
  $("#tabs").innerHTML = btn("작품 원작 입력", 0) + `<span class="tabsep"></span>`
    + doc.sections.map((s, i) => btn(s.title, i + 1)).join("")
    + `<span class="tabsep"></span>`
    + btn("작동 규칙", rulesIdx)
    + `<span class="tabsep"></span>`
    + btn(`에셋${w.assets?.length ? ` (${w.assets.length})` : ""}`, assetsIdx)
    + btn(`클립${w.clips?.length ? ` (${w.clips.length})` : ""}`, clipsIdx)
    + btn(`합본${w.finals?.length ? ` (${w.finals.length})` : ""}`, finalsIdx)
    + `<span class="tabsep"></span>`
    + btn("제작 팁 (부록)", tipsIdx);
  $("#tabs").querySelectorAll("button").forEach(b => b.onclick = async () => { await flush(); tab = +b.dataset.i; showTab(w); });
  if (tab === 0) { sourceTab(w); wire(w); }
  else if (tab >= 1 && tab <= n) { analysisTab(w, doc.sections[tab - 1]); wire(w); }
  else if (tab === rulesIdx) rulesTab();
  else if (tab === assetsIdx) assetsTab(w);
  else if (tab === clipsIdx) clipsTab(w);
  else if (tab === finalsIdx) finalsTab(w);
  else if (tab === tipsIdx) tipsTab();
}

async function tipsTab() {
  const n = doc.sections.length, tipsIdx = n + 5;
  $("#tabBody").innerHTML = `<div class="panel"><p class="muted small">불러오는 중…</p></div>`;
  try {
    if (tipsText === null) tipsText = (await api("/api/tips")).text;
    if (tab !== tipsIdx) return;
    $("#tabBody").innerHTML = `<div class="panel partbar">
        <div class="small muted">실패 시 사용자가 지시할 때만 선택 참고하는 부록 페이지입니다. (기본 작업 시 에이전트 미열람)</div>
        <button class="ghost small" id="copyTipsBtn">팁 원문 복사</button>
      </div>
      <div class="panel mdbody">${renderMd(tipsText || "")}</div>`;
    $("#copyTipsBtn").onclick = async () => {
      try { await navigator.clipboard.writeText(tipsText || ""); toast("제작 팁 원문을 복사했어요."); }
      catch { toast("복사에 실패했어요."); }
    };
  } catch (e) { toast(e.message); }
}

async function rulesTab() {
  const n = doc.sections.length, rulesIdx = n + 1;
  renderRulesBody();
  try {
    const [wfs, ress] = await Promise.all([api("/api/workflows"), api("/api/resources")]);
    if (tab !== rulesIdx) return;
    wfList = wfs; resList = ress;
    renderRulesBody();
    // 키가 저장된 RunningHub 서버는 자동으로 크레딧/연결 상태를 조회
    resList.filter(r => r.type === "runninghub" && r.has_api_key && !resProbes[r.id]).forEach(r => {
      api(`/api/resources/${encodeURIComponent(r.id)}/probe`).then(p => {
        resProbes[r.id] = p;
        if (tab === rulesIdx) renderRulesBody();
      }).catch(() => {});
    });
  } catch (e) { toast(e.message); }
}

function renderRhConsoleLink(label, extraStyle = "", alignRight = false) {
  return `<span class="rh-tip-wrap${alignRight ? " align-right" : ""}">
    <a class="small rh-console-link" href="https://www.runninghub.ai/call-api" target="_blank" rel="noopener"${extraStyle ? ` style="${extraStyle}"` : ""}>${esc(label)}</a>
    <span class="rh-tip-pop">
      <img src="/static/rh_api_guide.png" alt="RunningHub API 키 발급 버튼 위치">
      <span class="rh-tip-cap">열린 페이지 좌측 <b>[API 키 발급받기]</b> 또는 상단 <b>[콘솔]</b>을 클릭하세요</span>
    </span>
  </span>`;
}

function formatRhBalanceBadges(p) {
  if (!p || !p.ok) return "";
  const parts = [];
  if (p.remain_coins !== undefined && p.remain_coins !== null && String(p.remain_coins) !== "") {
    parts.push(`<span class="probe-badge probe-ok">코인 ${esc(p.remain_coins)}</span>`);
  }
  if (p.remain_point !== undefined && p.remain_point !== null && String(p.remain_point) !== "") {
    parts.push(`<span class="probe-badge probe-ok">포인트 ${esc(p.remain_point)}</span>`);
  }
  if (p.remain_money !== undefined && p.remain_money !== null && String(p.remain_money) !== "") {
    const cur = p.currency ? ` ${p.currency}` : "";
    parts.push(`<span class="probe-badge probe-ok">잔액 ${esc(p.remain_money)}${esc(cur)}</span>`);
  }
  if (p.current_tasks !== undefined && p.current_tasks !== null && String(p.current_tasks) !== "") {
    parts.push(`<span class="probe-badge">실행 중 ${esc(p.current_tasks)}건</span>`);
  }
  if (p.api_type) {
    const tLabel = String(p.api_type).toUpperCase() === "NORMAL" ? "Consumer(NORMAL)" : String(p.api_type);
    parts.push(`<span class="probe-badge">${esc(tLabel)}</span>`);
    if (String(p.api_type).toUpperCase() === "NORMAL" && Number(p.remain_money || 0) > 0) {
      parts.push(`<span class="probe-badge probe-warn" title="Consumer(NORMAL) 키는 유료 포인트 전용입니다. 충전된 달러 지갑을 사용하려면 Enterprise-Shared API 키로 교체하세요.">⚠ 달러 지갑은 Enterprise 키 필요</span>`);
    }
  }
  return parts.join("");
}

function renderRulesBody() {
  const wfRows = wfList.length ? `<table>${wfList.map(wf => `<tr data-wf="${esc(wf.name)}">
      <td><span class="wf-badge">${esc(wf.format)}</span> <code>${esc(wf.name)}</code></td>
      <td class="num small muted">노드 ${wf.nodes}</td>
      <td class="num small muted">${sizeKo(wf.size)}</td>
      <td class="num"><div class="row" style="flex-wrap:nowrap">
        <button class="ghost small wf-copy">JSON 복사</button>
        <a class="small" href="/api/workflows/${encodeURIComponent(wf.name)}?download=1" download>내려받기</a>
        <button class="ghost small wf-del">삭제</button>
      </div></td>
    </tr>`).join("")}</table>` : `<p class="muted small">등록된 워크플로우 JSON이 없어요.</p>`;

  const renderProbeStrip = r => {
    const p = resProbes[r.id];
    if (!p) return "";
    if (!p.ok) {
      return `<div class="probe-strip"><span class="probe-badge probe-bad">연결 실패</span><span class="small muted">${esc(p.error || "응답 없음")}</span></div>`;
    }
    const pills = (p.workflows || []).map(w => {
      const shortName = w.name.replace(/^api_/, "").replace(/\.json$/i, "");
      const miss = [...(w.missing_nodes || []).map(n => `노드:${n}`), ...(w.missing_models || []).map(m => `모델:${m}`)];
      const tip = w.supported ? `${w.name} 지원${w.workflow_id ? ` (ID: ${w.workflow_id})` : ""}` : `${w.name} 미지원 (${miss.join(", ")})`;
      return `<span class="probe-badge ${w.supported ? "probe-ok" : "probe-warn"}" title="${esc(tip)}">${esc(shortName)}</span>`;
    }).join("");
    if (p.type === "runninghub") {
      return `<div class="probe-strip"><span class="probe-badge probe-ok">연결됨</span>${formatRhBalanceBadges(p)}<span class="probe-badge probe-ok">매핑 ${p.supported_count}/${p.total_count}</span>${pills}</div>`;
    }
    return `<div class="probe-strip"><span class="probe-badge probe-ok">지원 ${p.supported_count}/${p.total_count}</span>${pills}</div>`;
  };

  const apiWfs = wfList.filter(w => w.format === "API");
  const resRows = resList.length ? resList.map(r => {
    const isRh = r.type === "runninghub";
    const needsSetup = isRh && !r.has_api_key;
    const guideOpen = needsSetup && !!rhGuideOpen[r.id];
    const wfIds = r.workflow_ids || {};
    const mappedCount = apiWfs.filter(w => String(wfIds[w.name] || "").trim()).length;
    if (needsSetup) {
      const onboardHtml = guideOpen ? `<div class="rh-onboard">
        <div class="rh-steps">
          <div class="rh-step">
            <span class="rh-step-num">1</span>
            <div class="rh-step-body">
              <div class="small"><b>RunningHub 가입 및 API 키 발급</b></div>
              <div class="small muted">초대 링크로 가입한 뒤 계정 설정에서 API 키를 발급받으세요.</div>
              <div style="margin-top:6px"><a class="rh-cta-link" href="https://www.runninghub.ai?inviteCode=ofw7sm16" target="_blank" rel="noopener">RunningHub 무료 가입하기 ↗</a></div>
            </div>
          </div>
          <div class="rh-step">
            <span class="rh-step-num">2</span>
            <div class="rh-step-body">
              <div class="row" style="gap:8px;align-items:center;flex-wrap:wrap">
                <div class="small"><b>API 키 입력 후 바로 사용</b></div>
                ${renderRhConsoleLink("API 콘솔에서 키 발급 ↗")}
              </div>
              <div class="small muted" style="margin-top:2px">추천: 유료 포인트 충전 후 <b>Consumer API 키</b> 입력 (무료 지급 포인트 불가 · 달러 지갑은 Enterprise-Shared 키)</div>
              <div class="row" style="gap:8px;margin-top:6px;flex-wrap:wrap">
                <input type="password" class="inline-input res-apikey" style="flex:1;min-width:220px;font-family:ui-monospace,monospace" autocomplete="off" placeholder="Consumer (유료 포인트 추천) 또는 Enterprise-Shared (달러 지갑) API Key">
                <button type="button" class="small rh-cta res-key-activate">API 키 저장하고 사용하기</button>
                <button type="button" class="ghost small res-rh-cancel">취소</button>
              </div>
            </div>
          </div>
        </div>
      </div>` : "";
      return `<div class="res-card rh-promo" data-rid="${esc(r.id)}" style="padding:10px 12px">
        <div class="row" style="gap:8px;flex-wrap:nowrap">
          <span class="wf-badge rh-badge">RunningHub</span>
          <input class="inline-input res-url" value="${esc(r.url)}" style="width:240px;flex:0 0 240px;font-family:ui-monospace,monospace" placeholder="https://www.runninghub.ai">
          <input class="inline-input res-traits" value="${esc(r.traits)}" style="flex:1;min-width:140px" placeholder="참고 한 줄 (선택)">
          <button type="button" class="small ${guideOpen ? "ghost" : "rh-cta"} res-rh-start">${guideOpen ? "닫기" : "사용하기"}</button>
          <button class="ghost small res-del">삭제</button>
        </div>
        ${onboardHtml}
        ${renderProbeStrip(r)}
      </div>`;
    }
    const rhExtra = isRh ? `<div class="row" style="gap:8px;margin-top:8px;flex-wrap:wrap">
        <span class="small muted" style="white-space:nowrap">API Key</span>
        <input type="password" class="inline-input res-apikey" style="flex:1;min-width:220px;font-family:ui-monospace,monospace" autocomplete="off" placeholder="${r.has_api_key ? `저장됨 (${esc(r.api_key_masked)}) — 변경 시 Consumer 또는 Enterprise-Shared 키 입력` : "Consumer (유료 포인트 추천) 또는 Enterprise-Shared API Key 입력"}">
        <button type="button" class="ghost small res-key-save">키 저장</button>
        ${r.has_api_key ? `<button type="button" class="ghost small res-key-clr">키 삭제</button>` : ""}
        ${renderRhConsoleLink("API 콘솔 ↗", "white-space:nowrap", true)}
      </div>
      <details class="rh-wf-map">
        <summary class="small muted">Workflow ID 매핑 (설정 ${mappedCount}/${apiWfs.length})</summary>
        <div class="rh-wf-grid">
          ${apiWfs.length ? apiWfs.map(w => `<label class="rh-wf-row"><code class="small">${esc(w.name)}</code><input class="inline-input res-wfid" data-wfname="${esc(w.name)}" value="${esc(wfIds[w.name] || "")}" placeholder="RunningHub Workflow ID"></label>`).join("") : `<div class="small muted">등록된 API 워크플로우가 없어요.</div>`}
        </div>
      </details>` : "";
    return `<div class="res-card ${r.enabled ? "" : "res-off"}" data-rid="${esc(r.id)}" style="padding:8px 10px">
      <div class="row" style="gap:8px;flex-wrap:nowrap">
        <label class="row small" style="gap:4px;cursor:pointer;white-space:nowrap"><input type="checkbox" class="res-on" ${r.enabled ? "checked" : ""} style="width:auto"><span>사용</span></label>
        <span class="wf-badge ${isRh ? "rh-badge" : ""}">${isRh ? "RunningHub" : "ComfyUI"}</span>
        <input class="inline-input res-url" value="${esc(r.url)}" style="width:240px;flex:0 0 240px;font-family:ui-monospace,monospace" placeholder="${isRh ? "https://www.runninghub.ai" : "http://127.0.0.1:8000"}">
        <input class="inline-input res-traits" value="${esc(r.traits)}" style="flex:1;min-width:140px" placeholder="참고 한 줄 (선택)">
        <button class="ghost small res-probe">확인</button>
        <button class="ghost small res-del">삭제</button>
      </div>
      ${rhExtra}
      ${renderProbeStrip(r)}
    </div>`;
  }).join("") : `<p class="muted small">등록된 ComfyUI 서버가 없어요.</p>`;

  $("#tabBody").innerHTML = `<div class="panel rulesbox">
      <div class="row head" style="margin-bottom:10px">
        <div><h2 style="margin:0">작동 규칙</h2><div class="muted small">config/영상생성_규칙.md</div></div>
        <button class="ghost small" id="copyRulesBtn">규칙 복사</button>
      </div>
      <div class="mdbody">${renderMd(rulesText)}</div>
    </div>
    <div class="panel" id="wfPanel">
      <div class="row head" style="margin-bottom:8px">
        <div><h2 style="margin:0">내장 ComfyUI 워크플로우</h2><div class="muted small">config/workflows/ (/api/workflows)</div></div>
        <label class="ghostbtn small">+ JSON 등록<input type="file" id="wfUpload" accept=".json,application/json" multiple></label>
      </div>
      ${wfRows}
    </div>
    <div class="panel" id="resPanel">
      <div class="row head" style="margin-bottom:10px">
        <div><h2 style="margin:0">ComfyUI 서버 목록</h2><div class="muted small">data/resources.json (/api/resources)</div></div>
        <div class="row"><button class="ghost small" id="probeAllBtn">서버 능력 확인</button><button class="ghost small" id="copyResBtn">목록 복사</button></div>
      </div>
      <form class="panel addbox" id="newResForm" style="margin-bottom:10px">
        <div class="row">
          <select id="newResType" style="width:auto">
            <option value="comfyui">로컬 ComfyUI</option>
            <option value="runninghub">RunningHub 클라우드</option>
          </select>
          <input id="newResUrl" placeholder="서버 주소 (http://...)" style="width:240px">
          <input id="newResApiKey" type="password" autocomplete="off" placeholder="RunningHub API Key" style="width:210px" hidden>
          <input id="newResTraits" placeholder="참고 한 줄 (선택)" style="flex:1;min-width:140px">
          <button class="small">+ 서버 추가</button>
        </div>
      </form>
      ${resRows}
    </div>`;

  $("#copyRulesBtn").onclick = async () => {
    try { await navigator.clipboard.writeText(rulesText || ""); toast("작동 규칙을 복사했어요."); }
    catch { toast("복사에 실패했어요."); }
  };

  $("#wfUpload").onchange = async e => {
    const files = [...e.target.files]; e.target.value = "";
    if (!files.length) return;
    for (const f of files) {
      try {
        const r = await fetch(`/api/workflows?name=${encodeURIComponent(f.name)}`, { method: "POST", body: f, headers: { "X-Mstudio": "1" } });
        const d = await r.json();
        if (!r.ok) throw new Error(d.error);
      } catch (err) { toast(`${f.name}: ${err.message}`); }
    }
    wfList = await api("/api/workflows");
    renderRulesBody();
    toast(`${files.length}개 워크플로우를 반영했어요.`);
  };

  $("#wfPanel").querySelectorAll("tr[data-wf]").forEach(tr => {
    const name = tr.dataset.wf;
    tr.querySelector(".wf-copy").onclick = async () => {
      try {
        const r = await fetch(`/api/workflows/${encodeURIComponent(name)}`);
        await navigator.clipboard.writeText(await r.text());
        toast(`${name} JSON을 복사했어요.`);
      } catch { toast("복사에 실패했어요."); }
    };
    tr.querySelector(".wf-del").onclick = async () => {
      if (!confirm(`${name}\n이 워크플로우를 삭제할까요?`)) return;
      try { await api(`/api/workflows/${encodeURIComponent(name)}`, "DELETE"); wfList = wfList.filter(x => x.name !== name); renderRulesBody(); }
      catch (err) { toast(err.message); }
    };
  });

  $("#probeAllBtn").onclick = async () => {
    const btn = $("#probeAllBtn");
    btn.disabled = true; btn.textContent = "확인 중…";
    try {
      const list = await api("/api/resources/probe?all=1");
      list.forEach(p => { resProbes[p.id] = p; });
      renderRulesBody();
      toast(`${list.length}개 서버 능력을 확인했어요.`);
    } catch (err) {
      btn.disabled = false; btn.textContent = "서버 능력 확인";
      toast(err.message);
    }
  };

  $("#copyResBtn").onclick = async () => {
    const lines = resList.map(r => `- [${r.enabled ? "사용" : "중지"}] ${r.url}${r.traits ? ` — ${r.traits}` : ""}`);
    try { await navigator.clipboard.writeText(lines.join("\n") || "(없음)"); toast("서버 목록을 복사했어요."); }
    catch { toast("복사에 실패했어요."); }
  };

  $("#newResType").onchange = e => {
    const isRh = e.target.value === "runninghub";
    const urlEl = $("#newResUrl"), keyEl = $("#newResApiKey");
    keyEl.hidden = !isRh;
    if (isRh && !urlEl.value.trim()) urlEl.value = "https://www.runninghub.ai";
    if (!isRh && urlEl.value.trim() === "https://www.runninghub.ai") urlEl.value = "";
    urlEl.placeholder = isRh ? "https://www.runninghub.ai" : "서버 주소 (http://...)";
  };

  $("#newResForm").onsubmit = async e => {
    e.preventDefault();
    const type = $("#newResType").value;
    const url = $("#newResUrl").value.trim() || (type === "runninghub" ? "https://www.runninghub.ai" : "");
    if (!url) return toast("서버 주소를 입력해 주세요.");
    const payload = {
      type,
      url,
      traits: $("#newResTraits").value.trim(),
    };
    if (type === "runninghub") {
      payload.api_key = $("#newResApiKey").value.trim();
    }
    try {
      const created = await api("/api/resources", "POST", payload);
      resList.push(created);
      renderRulesBody();
      toast("서버를 추가했어요.");
    } catch (err) { toast(err.message); }
  };

  $("#resPanel").querySelectorAll(".res-card").forEach(card => {
    const rid = card.dataset.rid, r = resList.find(x => x.id === rid);
    const patchRes = async patch => {
      try { const u = await api(`/api/resources/${encodeURIComponent(rid)}`, "PUT", patch); Object.assign(r, u); saveState("on", "저장됨"); }
      catch (err) { toast(err.message); }
    };
    const onEl = card.querySelector(".res-on");
    if (onEl) onEl.onchange = async e => { await patchRes({ enabled: e.target.checked }); card.classList.toggle("res-off", !r.enabled); };
    const uEl = card.querySelector(".res-url"), tEl = card.querySelector(".res-traits");
    uEl.onblur = () => { if (uEl.value.trim() !== r.url) patchRes({ url: uEl.value.trim() }); };
    tEl.onblur = () => { if (tEl.value.trim() !== r.traits) patchRes({ traits: tEl.value.trim() }); };
    const keyInput = card.querySelector(".res-apikey");
    card.querySelector(".res-rh-start")?.addEventListener("click", () => {
      rhGuideOpen[rid] = !rhGuideOpen[rid];
      renderRulesBody();
      if (rhGuideOpen[rid]) {
        const nextCard = $("#resPanel")?.querySelector(`.res-card[data-rid="${CSS.escape(rid)}"]`);
        nextCard?.querySelector(".res-apikey")?.focus();
      }
    });
    card.querySelector(".res-rh-cancel")?.addEventListener("click", () => {
      rhGuideOpen[rid] = false;
      renderRulesBody();
    });
    card.querySelector(".res-key-activate")?.addEventListener("click", async () => {
      const val = keyInput?.value.trim() || "";
      if (!val) {
        keyInput?.focus();
        return toast("먼저 1단계에서 가입 후 발급받은 API 키를 입력해 주세요.");
      }
      await patchRes({ api_key: val, enabled: true });
      rhGuideOpen[rid] = false;
      renderRulesBody();
      toast("RunningHub가 활성화되었어요. 연결 상태를 확인 중…");
      try {
        resProbes[rid] = await api(`/api/resources/${encodeURIComponent(rid)}/probe`);
        renderRulesBody();
      } catch (err) { toast(err.message); }
    });
    card.querySelector(".res-key-save")?.addEventListener("click", async () => {
      const val = keyInput.value.trim();
      if (!val) return toast("저장할 API 키를 입력해 주세요.");
      await patchRes({ api_key: val });
      renderRulesBody();
      toast("RunningHub API 키를 저장했어요. 크레딧 잔액을 확인 중…");
      try {
        resProbes[rid] = await api(`/api/resources/${encodeURIComponent(rid)}/probe`);
        renderRulesBody();
      } catch (err) { toast(err.message); }
    });
    card.querySelector(".res-key-clr")?.addEventListener("click", async () => {
      if (!confirm("저장된 RunningHub API 키를 삭제할까요?")) return;
      await patchRes({ api_key: "" });
      renderRulesBody();
      toast("RunningHub API 키를 삭제했어요.");
    });
    card.querySelectorAll(".res-wfid").forEach(inp => {
      inp.onblur = async () => {
        const wfname = inp.dataset.wfname;
        const val = inp.value.trim();
        const nextMap = { ...(r.workflow_ids || {}) };
        const prevVal = String(nextMap[wfname] || "");
        if (val === prevVal) return;
        if (val) nextMap[wfname] = val;
        else delete nextMap[wfname];
        await patchRes({ workflow_ids: nextMap });
        const summary = card.querySelector(".rh-wf-map summary");
        if (summary) {
          const total = card.querySelectorAll(".res-wfid").length;
          const cnt = [...card.querySelectorAll(".res-wfid")].filter(el => el.value.trim()).length;
          summary.textContent = `Workflow ID 매핑 (설정 ${cnt}/${total})`;
        }
      };
    });
    const probeBtn = card.querySelector(".res-probe");
    if (probeBtn) probeBtn.onclick = async e => {
      const btn = e.currentTarget;
      btn.disabled = true; btn.textContent = "확인 중…";
      try {
        resProbes[rid] = await api(`/api/resources/${encodeURIComponent(rid)}/probe`);
        renderRulesBody();
      } catch (err) {
        btn.disabled = false; btn.textContent = "확인";
        toast(err.message);
      }
    };
    card.querySelector(".res-del").onclick = async () => {
      if (!confirm(`"${r.url}" 서버를 삭제할까요?`)) return;
      try { await api(`/api/resources/${encodeURIComponent(rid)}`, "DELETE"); resList = resList.filter(x => x.id !== rid); renderRulesBody(); }
      catch (err) { toast(err.message); }
    };
  });
}

// ---------------------------------------------------------------- 외부 챗봇 4단계 / 고속 1+2·3+4 복사 & 통합 자동 채우기
function renderFillBox(title, hint, placeholder, fallbackKind = "") {
  if (!fillBoxOpen) return "";
  const modeHtml = ["assets", "clips", "finals"].includes(fallbackKind)
    ? `<select id="fillMode" style="width:auto">
        <option value="append">부분 수정 · 추가 (기존 항목 유지)</option>
        <option value="replace">전체 교체 (목록에 없는 기존 항목 삭제)</option>
      </select>`
    : "";
  return `<div class="panel" id="geminiFillBox">
      <div class="row head" style="margin-bottom:6px">
        <strong style="font-size:14px">${esc(title)}</strong>
        <span class="small muted">${esc(hint)}</span>
      </div>
      <textarea id="geminiPaste" placeholder="${esc(placeholder)}" style="min-height:140px" spellcheck="false">${esc(lastPaste[fallbackKind] || "")}</textarea>
      <div class="row" style="margin-top:8px;justify-content:space-between;flex-wrap:wrap">
        <div>${modeHtml}</div>
        <div class="row">
          <button class="ghost small" id="cancelGeminiFillBtn">닫기</button>
          <button class="small" id="applyGeminiFillBtn">보드에 반영하기</button>
        </div>
      </div>
    </div>`;
}

function buildWorkContext(w) {
  const lines = [`작품명: ${w.name || "(이름 없음)"}`];
  const srcFiles = (w.sources || []).map(s => s.name);
  if (srcFiles.length) lines.push(`원작 파일 목록(채팅에 함께 첨부): ${srcFiles.join(", ")}`);
  const srcText = String(w.answers?.source || "").trim();
  if (srcText) lines.push(`\n[원작 글]\n${srcText}`);
  return lines.join("\n");
}

function buildAnalysisQuestionsBlock() {
  const lines = [`[분석 문항]`];
  doc.sections.forEach(sec => {
    lines.push(`\n## ${sec.title}`);
    if (sec.intro.length) lines.push(sec.intro.join("\n"));
    sec.items.forEach(q => lines.push(`- [${q.key}] ${q.text}`));
  });
  return lines.join("\n");
}

function buildStep1Prompt(w) {
  const lines = [buildWorkContext(w), "", buildAnalysisQuestionsBlock()];
  lines.push(`\n[출력 형식 — 반드시 아래 헤더 형식을 지켜 작성해 주세요 (인사말·서문·결론 생략)]`);
  doc.sections.forEach(sec => {
    sec.items.forEach(q => lines.push(`### [${q.key}]\n(여기에 ${q.key} 답변 작성)`));
  });
  return lines.join("\n");
}

function buildFast12Prompt(w) {
  return [
    buildWorkContext(w),
    buildAnalysisQuestionsBlock(),
    buildAssetRulesBlock(),
    `[한번에 출력 형식 (분석+에셋) — 인사말 없이 아래 단일 JSON 블록만 출력]\n\`\`\`json\n{\n  "analysis": { "1.1": "...", "1.2": "...", ..., "2.8": "..." },\n  "assets": [\n    { "file_name": "char_name.png", "workflow": "api_asset_t2i_ideogram46.json", "refs": [], "prompt": "..." },\n    { "file_name": "char_name_variant.png", "workflow": "api_asset_edit_ideogram46.json", "refs": ["char_name.png"], "prompt": "..." },\n    { "file_name": "voice_name.flac", "workflow": "api_voice_h3_0.1mp_10step.json", "refs": ["char_name.png"], "prompt": "..." }\n  ]\n}\n\`\`\``,
  ].join("\n\n");
}

function buildAssetRulesBlock() {
  return [
    `[에셋 · 이미지 제작 규격 (Ideogram 4.6 · 2MP 1920×1088)]`,
    `- 공통: Magic Prompt가 자동 JSON 변환하므로 자연어 영문으로 작성 (<Picture N> supplies <Subject N>·<Subject N> 태그 미사용; 참조 이미지는 image 1, image 2로 지칭).`,
    `- 캐릭터 시트(2MP 16:9 T2I, api_asset_t2i_ideogram46.json): 아래 고정 레이아웃 문구에 인물·의상 묘사만 붙여 영문 작성:`,
    `  \`Left 50% full-height front face-and-shoulders close-up, center 25% headless full-body front view (neck-down outfit and proportions only), right 25% 180-degree full-body back view with full head and generous headroom above the crown, wearing the exact same outfit and collar across all three views, arranged horizontally on one seamless plain studio background, no borders or labels.\``,
    `- 반복 소품(2회 이상 등장)·배경: api_asset_t2i_ideogram46.json (자연어 영문 T2I).`,
    `- 외모·복장 상태 변경(api_asset_edit_ideogram46.json): 꼭 필요한 경우만 최소 생성. image 1의 얼굴·표정·헤어·3분할 구도를 유지하며 변경 대상만 자연어로 지시하고, 캐릭터 시트 편집 시 반드시 \`across all three views including the left close-up neckline\` 및 \`keep the center full-body front view strictly headless\` 를 명시.`,
    `- 대사 캐릭터 목소리 에셋(api_voice_h3_0.1mp_10step.json): 대사가 있는 캐릭터만 제작(캐릭터 시트를 <Picture 1>로 투입, 무손실 FLAC; 대사는 반드시 <d>[Korean] ...</d> 태그로 작성).`,
    `- workflow 파일명은 반드시 정확한 이름만 사용: api_asset_t2i_ideogram46.json, api_asset_edit_ideogram46.json, api_voice_h3_0.1mp_10step.json, api_asset_video_depth.json`,
  ].join("\n");
}

function buildRef2VRulesBlock() {
  return [
    `[MiniMax H3 Ref2V 프롬프트 문법]\n${(promptGuideText || "").trim()}`,
    `[필수 정확도 주의사항]`,
    `- 화자 번호 (SN)는 실제 <d>[Korean]...</d> 대사가 있는 인물에게만 부여한다 (소품·배경·무대사 인물에 (SN) 금지).`,
    `- 샷 전환 태그에는 <scenetrans>만 사용하고 <cutoff>는 클립 끝에서만 사용한다.`,
    `- 캐릭터·핵심 소품은 level: "full", 배경은 level: "weak"를 기본으로 지정한다.`,
    `- 대사가 없는 클립에는 오디오 에셋(<Audio N>)을 넣지 않는다.`,
    `- 별도 OST를 깔 클립은 non_diegetic_music: N/A를 유지한다.`,
    `- 각 클립은 seconds(길이, 초 단위 숫자)를 함께 지정한다 (일반 클립 5~15초 권장; 15초 초과 단일 컷은 롱테이크 전용).`,
    `- 레퍼런스 비디오 모션·구도 전이 시: 변환된 첫 프레임(<Picture 1>, fully_preserved) + Depth 비디오(<Video 1>, attribute_transfer) 조합을 사용한다.`,
  ].join("\n\n");
}

function buildStep2AssetsPrompt(w) {
  return [
    `작품명: ${w.name || "(이름 없음)"} — 위 대화의 원작과 확정된 분석을 바탕으로 2단계 에셋 목록과 생성 프롬프트를 작성하세요.`,
    buildAssetRulesBlock(),
    `[2단계 에셋 출력 형식 — 인사말 없이 아래 단일 JSON 블록만 출력]\n캐릭터 3분할 시트, 반복 소품, 필요한 외모·복장 변형(Ideogram 4.6 I2I), 배경 에셋, 대사 캐릭터 목소리 에셋(voice_*.flac)을 설계하세요.\n\`\`\`json\n{\n  "assets": [\n    { "file_name": "char_name.png", "workflow": "api_asset_t2i_ideogram46.json", "refs": [], "prompt": "..." },\n    { "file_name": "char_name_variant.png", "workflow": "api_asset_edit_ideogram46.json", "refs": ["char_name.png"], "prompt": "..." },\n    { "file_name": "voice_name.flac", "workflow": "api_voice_h3_0.1mp_10step.json", "refs": ["char_name.png"], "prompt": "..." }\n  ]\n}\n\`\`\``,
  ].join("\n\n");
}

function buildAssetNamesLine(w) {
  const names = (w.assets || []).map(a => a.file_name).filter(Boolean);
  if (!names.length) return "";
  return `[등록된 에셋 파일명 — refs는 반드시 아래 정확한 이름만 사용]\n${names.map(n => `- ${n}`).join("\n")}`;
}

function buildStep3ClipsPrompt(w) {
  return [
    `작품명: ${w.name || "(이름 없음)"} — 위 대화의 원작과 분석을 바탕으로 3단계 클립별 Ref2V 프롬프트를 작성하세요.`,
    buildAssetNamesLine(w),
    buildRef2VRulesBlock(),
    `[3단계 클립 출력 형식 — 인사말 없이 아래 단일 JSON 블록만 출력]\n각 클립의 refs는 반드시 등록된 에셋 file_name만 <Picture N>/<Audio N> 순서로 사용하세요.\n\`\`\`json\n{\n  "clips": [\n    { "seconds": 10, "refs": [{"label": "char_name.png", "level": "full"}, {"label": "voice_name.flac", "level": "full"}], "prompt": "subject_definitions:\\n..." }\n  ]\n}\n\`\`\``,
  ].filter(Boolean).join("\n\n");
}

function buildFast34Prompt(w) {
  return [
    `작품명: ${w.name || "(이름 없음)"} — 위 대화의 원작과 분석을 바탕으로 클립별 Ref2V 프롬프트와 합본·OST 계획을 한 번에 작성하세요.`,
    buildAssetNamesLine(w),
    buildRef2VRulesBlock(),
    `[OST · 믹싱 규칙]\n- 동일 구간 OST 2트랙 이상 동시 재생 금지(구간 분할·크로스페이드 적용).\n- 별도 OST를 깔 클립은 non_diegetic_music: N/A.\n- 필요 시 audio_note에 ACE Music V1 Flash용 OST 캡션·길이 계획을 함께 기재.`,
    `[고속 3+4 출력 형식 — 인사말 없이 아래 단일 JSON 블록만 출력]\n\`\`\`json\n{\n  "clips": [\n    { "seconds": 10, "refs": [{"label": "char_name.png", "level": "full"}, {"label": "voice_name.flac", "level": "full"}], "prompt": "subject_definitions:\\n..." }\n  ],\n  "finals": [\n    { "title": "합본 v1", "edit_note": "...", "audio_note": "..." }\n  ]\n}\n\`\`\``,
  ].filter(Boolean).join("\n\n");
}

function buildStep4FinalsPrompt(w) {
  const cnt = (w.clips || []).length;
  return [
    `작품명: ${w.name || "(이름 없음)"}${cnt ? ` (등록된 클립 총 ${cnt}개)` : ""} — 위 대화의 분석과 클립 구성을 바탕으로 4단계 합본 편집 및 OST·사운드 믹싱 계획을 작성하세요.`,
    `[OST · 믹싱 규칙]\n- 동일 구간 OST 2트랙 이상 동시 재생 금지(구간 분할·크로스페이드 적용).\n- 별도 OST를 깔 클립은 non_diegetic_music: N/A.\n- 필요 시 audio_note에 ACE Music V1 Flash용 OST 캡션·길이 계획을 함께 기재.`,
    `[4단계 합본·OST 출력 형식 — 인사말 없이 아래 단일 JSON 블록만 출력]\n\`\`\`json\n{\n  "finals": [\n    { "title": "합본 v1", "edit_note": "컷 연결, 색보정, 트랜지션, 페이드아웃 계획", "audio_note": "OST 트랙 계획, 대사 덕킹, 효과음/빗소리 연속성" }\n  ]\n}\n\`\`\``,
  ].join("\n\n");
}

function parseChatbotBundle(raw, fallbackKind = "") {
  const text = String(raw || "").trim();
  if (!text) return {};
  const validKeys = new Set(doc.sections.flatMap(sec => sec.items.map(q => q.key)));

  const normalizeAsset = a => {
    let wf = String(a?.workflow || "").trim();
    if (wf === "api_asset_t2i_6mp.json") wf = "api_asset_t2i_ideogram46.json";
    if (wf === "api_asset_i2i_6mp.json" || wf === "api_asset_edit_6mp.json") wf = "api_asset_edit_ideogram46.json";
    return {
      file_name: String(a?.file_name || a?.name || "").trim(),
      workflow: wf,
      refs: Array.isArray(a?.refs) ? a.refs.map(x => String(x || "").trim()).filter(Boolean) : [],
      prompt: String(a?.prompt || "").trim(),
    };
  };

  const jsonMatch = text.match(/```(?:json)?\s*([\s\S]*?)```/i);
  const jsonCand = jsonMatch
    ? jsonMatch[1].trim()
    : ((text.startsWith("{") && text.endsWith("}")) || (text.startsWith("[") && text.endsWith("]")) ? text : "");

  if (jsonCand) {
    try {
      const parsed = JSON.parse(jsonCand);
      if (Array.isArray(parsed) && fallbackKind) {
        return { [fallbackKind]: fallbackKind === "assets" ? parsed.map(normalizeAsset) : parsed };
      }
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        const bundle = {};
        if (parsed.analysis && typeof parsed.analysis === "object" && !Array.isArray(parsed.analysis)) {
          const ans = {};
          for (const [k, v] of Object.entries(parsed.analysis)) {
            const nk = String(k).trim().replace(/^\[|\]$/g, "");
            if (validKeys.has(nk) && v != null && String(v).trim()) ans[nk] = String(v).trim();
          }
          if (Object.keys(ans).length) bundle.analysis = ans;
        }
        if (Array.isArray(parsed.assets)) bundle.assets = parsed.assets.map(normalizeAsset).filter(a => a.file_name || a.prompt);
        if (Array.isArray(parsed.clips)) bundle.clips = parsed.clips.filter(c => c && typeof c === "object");
        if (Array.isArray(parsed.finals)) bundle.finals = parsed.finals.filter(f => f && typeof f === "object");
        if (Object.keys(bundle).length) return bundle;

        // 평면 {"1.1": "...", ...} JSON 호환
        const flatAns = {};
        for (const [k, v] of Object.entries(parsed)) {
          const nk = String(k).trim().replace(/^\[|\]$/g, "");
          if (validKeys.has(nk) && v != null && String(v).trim()) flatAns[nk] = String(v).trim();
        }
        if (Object.keys(flatAns).length) return { analysis: flatAns };
      }
    } catch {}
  }

  const ans = parseGeminiAnswers(text);
  return Object.keys(ans).length ? { analysis: ans } : {};
}

async function applyChatbotBundle(w, bundle, mode = "append") {
  const isReplace = mode === "replace";
  const summary = [];
  if (bundle.analysis) {
    const keys = Object.keys(bundle.analysis);
    const bag = (w.answers ||= {});
    const overwriteCnt = keys.filter(k => String(bag[k] || "").trim()).length;
    if (overwriteCnt && !confirm(`이미 작성된 분석 ${overwriteCnt}개 항목이 있어요. 덮어쓸까요?`)) return false;
    await flush();
    for (const k of keys) {
      await api(`/api/works/${w.id}/answer`, "PUT", { key: k, value: bundle.analysis[k] });
      bag[k] = bundle.analysis[k];
    }
    summary.push(`분석 ${keys.length}개`);
  }
  if (bundle.assets?.length) {
    w.assets ||= [];
    if (isReplace && w.assets.length) {
      const keepNames = new Set(bundle.assets.map(a => a.file_name).filter(Boolean));
      const dropList = w.assets.filter(x => !x.file_name || !keepNames.has(x.file_name));
      const fileCnt = dropList.filter(x => x.file_id).length;
      const msg = dropList.length
        ? `기존 에셋 목록을 새 결과로 교체할까요? (제거되는 항목 ${dropList.length}개${fileCnt ? `, 업로드 파일 ${fileCnt}개 포함` : ""})`
        : `동일 이름의 에셋 ${w.assets.length}개를 새 내용으로 갱신할까요?`;
      if (!confirm(msg)) return false;
      for (const old of dropList) {
        await api(`/api/works/${w.id}/assets/${old.id}`, "DELETE");
        w.assets = w.assets.filter(x => x.id !== old.id);
      }
    }
    let added = 0, updated = 0;
    for (const a of bundle.assets) {
      const existing = a.file_name ? w.assets.find(x => x.file_name === a.file_name) : null;
      if (existing) {
        const u = await api(`/api/works/${w.id}/assets/${existing.id}`, "PUT", {
          workflow: a.workflow,
          refs: a.refs,
          prompt: a.prompt,
        });
        Object.assign(existing, u);
        updated++;
      } else {
        const created = await api(`/api/works/${w.id}/assets`, "POST", a);
        w.assets.push(created);
        added++;
      }
    }
    summary.push(`에셋 ${added ? `${added}개 추가` : ""}${added && updated ? "·" : ""}${updated ? `${updated}개 갱신` : ""}`);
  }
  if (bundle.clips?.length) {
    w.clips ||= [];
    const hasIndexPatch = bundle.clips.every(c => Number.isInteger(Number(c.index)) && Number(c.index) >= 1);
    if (hasIndexPatch && w.clips.length) {
      let patched = 0;
      for (const c of bundle.clips) {
        const targetClip = w.clips[Number(c.index) - 1];
        if (!targetClip) continue;
        const patch = {};
        if (c.prompt !== undefined) patch.prompt = String(c.prompt || "");
        if (Array.isArray(c.refs)) patch.refs = c.refs;
        if (c.seconds !== undefined || c.duration !== undefined) patch.seconds = c.seconds ?? c.duration ?? null;
        if (c.seed !== undefined) patch.seed = c.seed;
        const u = await api(`/api/works/${w.id}/clips/${targetClip.id}`, "PUT", patch);
        Object.assign(targetClip, u);
        patched++;
      }
      summary.push(`클립 ${patched}개 부분 수정`);
    } else {
      if (isReplace && w.clips.length) {
        const mediaCnt = w.clips.filter(x => x.draft_id || x.main_id || x.preshot_id).length;
        if (!confirm(`기존 클립 ${w.clips.length}개${mediaCnt ? ` (업로드 영상/스틸 ${mediaCnt}개 포함)` : ""}를 새 결과(${bundle.clips.length}개)로 교체할까요?`)) return false;
        for (const old of [...w.clips]) {
          await api(`/api/works/${w.id}/clips/${old.id}`, "DELETE");
        }
        w.clips = [];
      }
      for (const c of bundle.clips) {
        const created = await api(`/api/works/${w.id}/clips`, "POST", {
          seconds: c.seconds ?? c.duration ?? null,
          seed: c.seed ?? null,
          prompt: String(c.prompt || ""),
          refs: Array.isArray(c.refs) ? c.refs : [],
        });
        w.clips.push(created);
      }
      summary.push(`클립 ${bundle.clips.length}개${isReplace ? " 교체" : " 추가"}`);
    }
  }
  if (bundle.finals?.length) {
    w.finals ||= [];
    if (isReplace && w.finals.length) {
      if (!confirm(`기존 합본 ${w.finals.length}개를 새 결과(${bundle.finals.length}개)로 교체할까요?`)) return false;
      for (const old of [...w.finals]) {
        await api(`/api/works/${w.id}/finals/${old.id}`, "DELETE");
      }
      w.finals = [];
    }
    for (const f of bundle.finals) {
      const created = await api(`/api/works/${w.id}/finals`, "POST", {
        title: String(f.title || "").trim(),
        edit_note: String(f.edit_note || ""),
        audio_note: String(f.audio_note || ""),
      });
      w.finals.push(created);
    }
    summary.push(`합본 ${bundle.finals.length}개${isReplace ? " 교체" : " 추가"}`);
  }
  return summary;
}

function bindFillBox(w, fallbackKind = "") {
  const toggleBtn = $("#toggleGeminiFillBtn");
  if (toggleBtn) toggleBtn.onclick = () => { fillBoxOpen = !fillBoxOpen; showTab(w); };
  if (!fillBoxOpen || !$("#geminiFillBox")) return;
  const pasteEl = $("#geminiPaste");
  if (pasteEl) pasteEl.oninput = () => { lastPaste[fallbackKind] = pasteEl.value; };
  $("#cancelGeminiFillBtn").onclick = () => { fillBoxOpen = false; showTab(w); };
  $("#applyGeminiFillBtn").onclick = async () => {
    lastPaste[fallbackKind] = pasteEl.value;
    const bundle = parseChatbotBundle(pasteEl.value, fallbackKind);
    if (!Object.keys(bundle).length) {
      return toast("인식된 항목이 없어요. ### [1.1] 또는 JSON 블록 형식인지 확인해 주세요.");
    }
    const mode = $("#fillMode")?.value || "append";
    const btn = $("#applyGeminiFillBtn");
    btn.disabled = true; btn.textContent = "저장 중…";
    try {
      const summary = await applyChatbotBundle(w, bundle, mode);
      if (summary === false) {
        btn.disabled = false; btn.textContent = "보드에 반영하기";
        return;
      }
      fillBoxOpen = false;
      showTab(w);
      toast(`${summary.join(", ")} 반영했어요!`);
    } catch (err) {
      btn.disabled = false; btn.textContent = "보드에 반영하기";
      toast(err.message);
    }
  };
}

// ---------------------------------------------------------------- 분석 탭 (1단계 / 고속 1+2 / 자동 채우기)
function analysisTab(w, s) {
  const topBar = `<div class="panel partbar">
      <div class="small muted">작품 분석 (1단계)</div>
      <div class="row">
        <button class="ghost small" id="copyStep1Btn" title="원작과 분석 문항을 복사해 외부 AI 챗봇에 붙여넣으세요">챗봇용 분석 질문 복사</button>
        <button class="ghost small fast-btn" id="copyFast12Btn" title="분석과 에셋 프롬프트를 한 번의 질문으로 받아올 때 사용">한번에 복사 (분석+에셋)</button>
        <button class="ghost small" id="toggleGeminiFillBtn">${fillBoxOpen ? "붙여넣기 닫기" : "챗봇 답변 붙여넣기"}</button>
        <button class="ghost small" id="copyPacketBtn" title="새 채팅창이나 다른 AI에게 원작과 분석 결과를 통째로 넘길 때 사용">원작+분석 전체 복사</button>
      </div>
    </div>`;

  const fillHtml = renderFillBox(
    "챗봇 답변 붙여넣기 → 자동 채우기",
    "### [1.1]…[2.8] 또는 {analysis, assets, clips, finals} JSON 자동 인식",
    "외부 챗봇의 답변 전체를 붙여넣은 뒤 [자동 분배 · 저장]을 누르세요.",
    "analysis"
  );

  $("#tabBody").innerHTML = topBar + fillHtml
    + (s.intro.length ? `<div class="panel"><p class="intro">${bold(s.intro.join("\n"))}</p></div>` : "")
    + s.items.map(q => `<div class="panel"><label class="q" for="q${q.key}">${esc(q.no)}. ${bold(q.text)}</label>
      <textarea id="q${q.key}" data-key="${q.key}" spellcheck="false"></textarea></div>`).join("");

  bindAnalysisControls(w);
}

function parseGeminiAnswers(raw) {
  const validKeys = new Set(doc.sections.flatMap(sec => sec.items.map(q => q.key)));
  const out = {};
  const text = String(raw || "").trim();
  if (!text) return out;

  // 1) JSON 블록 우선 시도
  const jsonMatch = text.match(/```(?:json)?\s*([\s\S]*?)```/i);
  const jsonCand = jsonMatch ? jsonMatch[1].trim() : (text.startsWith("{") && text.endsWith("}") ? text : "");
  if (jsonCand) {
    try {
      const obj = JSON.parse(jsonCand);
      if (obj && typeof obj === "object" && !Array.isArray(obj)) {
        for (const [k, v] of Object.entries(obj)) {
          const nk = String(k).trim().replace(/^\[|\]$/g, "");
          if (validKeys.has(nk) && v != null && String(v).trim()) out[nk] = String(v).trim();
        }
        if (Object.keys(out).length) return out;
      }
    } catch {}
  }

  // 2) 마크다운 헤더 / 볼드 라벨 파싱 (예: ### [1.1], ## 1.1 제목, **[1.1]** 등)
  const headerRe = /^(?:#{1,6}\s*|\*{2}\s*)?\[?(\d+\.\d+)\]?(?:\*{2})?(?:[\s:.\-–—].*)?$/;
  let curKey = null;
  let buf = [];
  const flushBuf = () => {
    if (curKey && validKeys.has(curKey)) {
      const val = buf.join("\n").trim();
      if (val) out[curKey] = val;
    }
  };
  for (const line of text.replace(/\r\n/g, "\n").split("\n")) {
    const m = line.trim().match(headerRe);
    if (m && validKeys.has(m[1])) {
      flushBuf();
      curKey = m[1];
      buf = [];
    } else if (curKey) {
      buf.push(line);
    }
  }
  flushBuf();
  return out;
}

function bindAnalysisControls(w) {
  $("#copyStep1Btn").onclick = async () => {
    try {
      await flush();
      await navigator.clipboard.writeText(buildStep1Prompt(w));
      toast("챗봇용 분석 질문(1.1~2.8)을 복사했어요.");
    } catch { toast("복사에 실패했어요."); }
  };
  $("#copyFast12Btn").onclick = async () => {
    try {
      await flush();
      await navigator.clipboard.writeText(buildFast12Prompt(w));
      toast("분석+에셋 한번에 지시 프롬프트를 복사했어요.");
    } catch { toast("복사에 실패했어요."); }
  };
  bindFillBox(w, "analysis");
  $("#copyPacketBtn").onclick = async () => {
    try {
      await flush();
      const d = await api(`/api/works/${w.id}/packet?format=md`);
      await navigator.clipboard.writeText(d.markdown || "");
      toast("원작과 분석 내용 전체를 복사했어요.");
    } catch (e) { toast(e.message || "복사에 실패했어요."); }
  };
}

function wire(w) {                        // 빈칸에 저장된 글을 채우고, 쓰는 대로 저장한다
  const bag = (w.answers ||= {});
  $("#tabBody").querySelectorAll("textarea[data-key]").forEach(el => {
    const grow = () => { if (el.scrollHeight > el.clientHeight) el.style.height = el.scrollHeight + 4 + "px"; };
    el.value = bag[el.dataset.key] ?? "";
    el.grow = grow;
    grow();
    el.oninput = () => { bag[el.dataset.key] = el.value; edited(w.id, el.dataset.key, el.value); grow(); };
    el.onblur = () => { if (dirty.size) flush(); };
  });
}

// ---------------------------------------------------------------- 작품 원작 입력
const srcUrl = (wid, id) => `/api/works/${wid}/sources/${id}`;
const sizeKo = n => n < 1024 * 1024 ? `${Math.ceil(n / 1024)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;
function sourceTab(w) {
  $("#tabBody").innerHTML = `<div class="panel"><h2>원작 파일</h2><div class="row">
      <label class="ghostbtn">파일 올리기<input type="file" multiple></label>
      <label class="ghostbtn">폴더 통째로 올리기<input type="file" webkitdirectory multiple></label>
      <span class="small muted" id="upState"></span></div></div>
    <div class="srcgrid"><div class="panel" id="srcList"></div><div class="panel srcview" id="srcView"><p class="muted small">왼쪽에서 파일을 고르면 여기에 보여요.</p></div></div>
    <div class="panel"><h2><label for="srcText">원작 글</label></h2><textarea id="srcText" data-key="source" spellcheck="false"></textarea></div>`;
  $("#tabBody").querySelectorAll("input[type=file]").forEach(el => el.onchange = () => { const files = [...el.files]; el.value = ""; upload(w.id, files); });
  sourceList();
}
function sourceList(openId) {
  const box = $("#srcList"), w = work; if (!box || !w) return;
  box.innerHTML = w.sources.length ? `<table>${w.sources.map(s => `<tr data-id="${s.id}" class="${s.id === openId ? "on" : ""}">
      <td><a href="#" class="open">${esc(s.name)}</a></td><td class="num muted small">${sizeKo(s.size)}</td>
      <td class="num"><button class="ghost small del">삭제</button></td></tr>`).join("")}</table>` : `<p class="muted">아직 올린 원작 파일이 없어요.</p>`;
  box.querySelectorAll("tr").forEach(tr => {
    const s = w.sources.find(x => x.id === tr.dataset.id);
    tr.querySelector(".open").onclick = e => { e.preventDefault(); box.querySelectorAll("tr").forEach(x => x.classList.toggle("on", x === tr)); viewSource(w.id, s); };
    tr.querySelector(".del").onclick = async () => {
      if (!confirm(`${s.name}\n이 파일을 삭제할까요?`)) return;
      try { await api(srcUrl(w.id, s.id), "DELETE"); } catch (e) { return toast(e.message); }
      w.sources = w.sources.filter(x => x !== s);
      if (work !== w || !$("#srcView")) return;
      const open = $("#srcView").dataset.id;
      if (open === s.id) { delete $("#srcView").dataset.id; $("#srcView").innerHTML = `<p class="muted small">왼쪽에서 파일을 고르면 여기에 보여요.</p>`; }
      sourceList($("#srcView").dataset.id);
    };
  });
}
function decode(buf) {
  const b = new Uint8Array(buf);
  if (b[0] === 0xFF && b[1] === 0xFE) return new TextDecoder("utf-16le").decode(buf);
  if (b[0] === 0xFE && b[1] === 0xFF) return new TextDecoder("utf-16be").decode(buf);
  try { return new TextDecoder("utf-8", { fatal: true }).decode(buf); } catch { return new TextDecoder("euc-kr").decode(buf); }
}
async function viewSource(wid, s) {
  const box = $("#srcView"), url = srcUrl(wid, s.id), head = `<h2>${esc(s.name)}</h2><p class="small"><a href="${url}" target="_blank" rel="noopener">새 탭에서 열기</a></p>`;
  box.dataset.id = s.id;
  if (/\.(png|jpe?g|jfif|webp|gif|bmp|avif)$/i.test(s.name)) box.innerHTML = head + `<img src="${url}" alt="">`;
  else if (/\.pdf$/i.test(s.name)) box.innerHTML = head + `<iframe src="${url}" title="원작 PDF"></iframe>`;
  else if (/\.(txt|md)$/i.test(s.name)) {
    box.innerHTML = head + `<p class="muted small">불러오는 중…</p>`;
    let text;
    try { const r = await fetch(url); if (!r.ok) throw new Error("파일을 읽지 못했어요."); text = decode(await r.arrayBuffer()); } catch (e) { text = e.message; }
    if (box.dataset.id === s.id) box.innerHTML = head + `<pre>${esc(text)}</pre>`;
  } else box.innerHTML = `<h2>${esc(s.name)}</h2><p class="muted small">여기에서 바로 볼 수 없는 형식이에요. 파일은 그대로 저장돼 있어요.</p><p class="small"><a href="${url}" download>내려받기</a></p>`;
}
async function upload(wid, files) {
  if (!files.length) return;
  const nameOf = f => f.webkitRelativePath || f.name;
  files.sort((a, b) => nameOf(a).localeCompare(nameOf(b), "ko", { numeric: true }));
  const failed = [];
  uploading++;
  for (let i = 0; i < files.length; i++) {
    if ($("#upState") && work?.id === wid) $("#upState").textContent = `올리는 중… ${i + 1} / ${files.length}`;
    try {
      const r = await fetch(`/api/works/${wid}/sources?name=${encodeURIComponent(nameOf(files[i]))}`, { method: "POST", body: files[i], headers: { "X-Mstudio": "1" } });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error);
      if (work?.id === wid && !work.sources.some(s => s.id === d.id)) { work.sources.push(d); sourceList($("#srcView")?.dataset.id); }
    } catch { failed.push(nameOf(files[i])); }
  }
  uploading--;
  if ($("#upState") && work?.id === wid) $("#upState").textContent = failed.length ? `올리지 못한 파일: ${failed.join(", ")}` : "";
  toast(failed.length ? `${files.length - failed.length}개 올렸고, ${failed.length}개는 올리지 못했어요.` : `${files.length}개 올렸어요.`);
}

// ---------------------------------------------------------------- 영상 각색 · 에셋 · 클립 · 합본 (Passive 기록 보드)
const mediaUrl = (wid, id) => `/api/works/${wid}/media/${id}`;
const isImgName = n => /\.(png|jpe?g|jfif|webp|gif|bmp|avif)$/i.test(n || "");
const isVidName = n => /\.(mp4|m4v|webm|mov)$/i.test(n || "");
const isAudName = n => /\.(mp3|wav|ogg|m4a|flac|aac)$/i.test(n || "");

async function uploadMedia(wid, file) {
  uploading++;
  saveState("busy", "올리는 중…");
  try {
    const r = await fetch(`/api/works/${wid}/media?name=${encodeURIComponent(file.name)}`, {
      method: "POST", body: file, headers: { "X-Mstudio": "1" },
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "파일 올리기에 실패했어요.");
    if (work?.id === wid) (work.media ||= {})[d.id] = d;
    saveState("on", "저장됨");
    return d;
  } finally {
    uploading--;
  }
}

function openLightbox(src, title = "") {
  document.querySelector(".lightbox")?.remove();
  const ov = document.createElement("div");
  ov.className = "lightbox";
  ov.innerHTML = `<img src="${esc(src)}" alt="${esc(title)}">
    <div class="lightbox-bar">
      <span>${esc(title)}</span>
      <a href="${esc(src)}" target="_blank" rel="noopener">새 탭에서 열기</a>
      <button type="button" class="lightbox-close">닫기 (Esc)</button>
    </div>`;
  const close = () => { ov.remove(); document.removeEventListener("keydown", onKey); };
  const onKey = e => { if (e.key === "Escape") close(); };
  ov.onclick = e => { if (e.target === ov || e.target.tagName === "IMG" || e.target.classList.contains("lightbox-close")) close(); };
  document.addEventListener("keydown", onKey);
  document.body.appendChild(ov);
}

function previewHtml(wid, fid, fname, imgCls = "") {
  if (!fid) return `<div class="media-empty">등록된 파일 없음</div>`;
  const url = mediaUrl(wid, fid);
  if (isImgName(fname)) return `<img class="${imgCls}" src="${url}" alt="${esc(fname)}">`;
  if (isVidName(fname)) return `<video class="${imgCls}" controls preload="metadata" src="${url}"></video>`;
  if (isAudName(fname)) return `<audio controls preload="metadata" src="${url}"></audio>`;
  return `<div class="media-empty"><a href="${url}" target="_blank" rel="noopener">${esc(fname || "파일 열기")}</a></div>`;
}

function buildAssetsReviewPrompt(w) {
  const list = (w.assets || []).map((a, i) => `${String(i + 1).padStart(2, "0")}. ${a.file_name || "(이름 없음)"}${a.workflow ? ` (${a.workflow})` : ""}`).join("\n");
  return [
    `작품명: ${w.name || "(이름 없음)"} — 첨부한 검수 시트(이미지/오디오/영상)를 보고 에셋 품질을 검수해 주세요.`,
    list ? `[에셋 목록]\n${list}` : "",
    `[검수 기준]\n1. 캐릭터 시트: 3분할 구도(정면 클로즈업 50% / 목 아래 전신 25% / 뒤돌아본 전신 25%), 외형·의상 일관성, 배경 깔끔함.\n2. 변형 시트·소품·배경: 원작 설정 및 시각 톤 일치 여부, 변형 대상만 자연스럽게 바뀌었는지.\n3. 오디오/영상 에셋: 목소리 톤·발음 자연스러움, 프리비즈 동선.\n4. 수정이 필요한 항목만 간단한 피드백 후 아래 JSON으로 출력해 주세요 (기존 file_name 그대로 유지):\n\`\`\`json\n{"assets": [{"file_name": "수정할_파일명.png", "workflow": "...", "refs": [...], "prompt": "수정된 프롬프트"}]}\n\`\`\``,
  ].filter(Boolean).join("\n\n");
}

function buildClipsReviewPrompt(w, kind) {
  const kindKo = kind === "preshot" ? "대표 스틸 시트" : kind === "main" ? "최종 본영상 합본" : "Draft 합본";
  const list = (w.clips || []).map((c, i) => {
    const refs = (c.refs || []).map(r => r.label).filter(Boolean).join(", ");
    const sec = c.seconds ? ` (${c.seconds}초)` : "";
    return `#${String(i + 1).padStart(2, "0")}${sec}${refs ? ` [${refs}]` : ""}`;
  }).join("\n");
  return [
    `작품명: ${w.name || "(이름 없음)"} — 첨부한 클립 검수 파일(${kindKo})을 보고 컷별 품질을 검수해 주세요.`,
    list ? `[클립 목록]\n${list}` : "",
    `[검수 기준]\n1. 캐릭터 얼굴·복장·소품 일관성 및 배경 연속성.\n2. 구도·카메라 움직임·표정 자연스러움(어색한 손/물리/잘림 여부).\n3. (영상인 경우) 대사 립싱크·음성 톤·환경음 자연스러움.\n4. 재촬영·수정이 필요한 클립만 간단한 피드백 후 1부터 시작하는 index를 붙여 아래 JSON으로 출력해 주세요:\n\`\`\`json\n{"clips": [{"index": 3, "seconds": 10, "refs": [...], "prompt": "수정된 프롬프트"}]}\n\`\`\``,
  ].filter(Boolean).join("\n\n");
}

function renderProviderSelect() {
  let rhInfo = "";
  if (genProvider === "runninghub") {
    const rh = resList.find(r => r.type === "runninghub" && r.enabled && r.has_api_key)
      || resList.find(r => r.type === "runninghub" && r.has_api_key);
    const p = rh ? resProbes[rh.id] : null;
    if (p?.ok) rhInfo = formatRhBalanceBadges(p);
    else if (p && !p.ok) rhInfo = `<span class="probe-badge probe-bad" title="${esc(p.error || "")}">연결 오류</span>`;
  }
  return `<select class="gen-provider-pick ${genProvider === "runninghub" ? "rh-mode" : ""}" title="생성 실행 서버 구분 (로컬 ComfyUI와 유료 RunningHub는 완전히 분리되어 실행됩니다)">
    <option value="comfyui" ${genProvider === "comfyui" ? "selected" : ""}>로컬 ComfyUI</option>
    <option value="runninghub" ${genProvider === "runninghub" ? "selected" : ""}>RunningHub (크레딧)</option>
  </select>${rhInfo}`;
}

function bindProviderSelect(w) {
  $("#tabBody").querySelectorAll(".gen-provider-pick").forEach(sel => {
    sel.onchange = async () => {
      genProvider = sel.value;
      showTab(w);
      if (genProvider === "runninghub") {
        try {
          if (!resList.length) resList = await api("/api/resources");
          const rh = resList.find(r => r.type === "runninghub" && r.enabled && r.has_api_key)
            || resList.find(r => r.type === "runninghub" && r.has_api_key);
          if (rh) {
            resProbes[rh.id] = await api(`/api/resources/${encodeURIComponent(rh.id)}/probe`);
            if (cur?.id === w.id) showTab(w);
          }
        } catch {}
      }
    };
  });
}

function activeJobFor(target, itemId) {
  return jobsList.find(j => j.target === target && j.item_id === itemId && (j.status === "queued" || j.status === "running")) || null;
}

async function openReviewsFolder() {
  try { await api("/api/reviews/open", "POST", {}); }
  catch (err) { toast(err.message); }
}

function renderVerNav(hist, curId) {
  const vers = Array.isArray(hist) ? hist.filter(h => h && h.file_id) : [];
  if (vers.length < 2) return "";
  const idx = vers.findIndex(h => h.file_id === curId);
  const pos = idx >= 0 ? idx : vers.length - 1;
  const atTip = vers[pos]?.at ? ` (${vers[pos].at})` : "";
  return `<div class="ver-nav" title="이전/다음 버전 넘겨보기 — 선택한 버전이 바로 활성 파일로 적용됩니다${esc(atTip)}">
    <button type="button" class="ghost small ver-prev" ${pos <= 0 ? "disabled" : ""}>◀</button>
    <span class="ver-label">v${pos + 1}/${vers.length}</span>
    <button type="button" class="ghost small ver-next" ${pos >= vers.length - 1 ? "disabled" : ""}>▶</button>
  </div>`;
}

function renderRefVideoBox(w) {
  if (!refVideoBoxOpen) return "";
  const vidOpts = [];
  (w.assets || []).forEach(a => {
    if (a.file_id && isVidName(a.file_name)) vidOpts.push({ val: `asset:${a.id}`, label: `[에셋] ${a.file_name}` });
  });
  (w.sources || []).forEach(s => {
    if (isVidName(s.name)) vidOpts.push({ val: `source:${s.id}`, label: `[원작] ${s.name}` });
  });
  const imgAssets = (w.assets || []).filter(a => a.file_name && isImgName(a.file_name) && !a.file_name.endsWith("_frame0.png"));
  const imgChecks = imgAssets.length
    ? `<div class="row" style="gap:8px;flex-wrap:wrap;margin-top:4px">${imgAssets.map(a => `<label class="row small" style="gap:4px;cursor:pointer"><input type="checkbox" class="rv-ref-img" value="${esc(a.file_name)}" style="width:auto"><span>${esc(a.file_name)}</span></label>`).join("")}</div>`
    : `<div class="small muted">추가 참조할 이미지 에셋이 없으면 비워 두셔도 됩니다.</div>`;
  return `<div class="panel" id="refVideoBox">
    <div class="row head" style="margin-bottom:8px">
      <strong style="font-size:14px">레퍼런스 비디오 → Depth + 첫 프레임 I2I 변환</strong>
      <span class="small muted">첫 프레임 추출(ffmpeg) + Depth 비디오 + I2I 에셋 + H3 클립 초안 자동 구성</span>
    </div>
    <div class="row" style="gap:8px;flex-wrap:wrap;margin-bottom:8px">
      <select id="rvVideoPick" style="flex:1;min-width:220px">
        <option value="">레퍼런스 비디오 선택…</option>
        ${vidOpts.map(v => `<option value="${esc(v.val)}">${esc(v.label)}</option>`).join("")}
      </select>
      <label class="ghostbtn small">+ 새 비디오 바로 올리기<input type="file" id="rvUploadVid" accept="video/*"></label>
    </div>
    <div style="margin-bottom:8px">
      <div class="small"><b>추가 참조 에셋 (선택 · 캐릭터 교체 시 캐릭터 시트 체크 → &lt;Picture 2&gt;)</b></div>
      ${imgChecks}
    </div>
    <div style="margin-bottom:8px">
      <div class="small" style="margin-bottom:4px"><b>첫 프레임 I2I 변경 프롬프트</b> <span class="muted">(비워 두면 기본 구도 유지 템플릿 사용)</span></div>
      <textarea id="rvPrompt" class="prompt-box" style="min-height:68px" placeholder="예: <Picture 1> supplies <Subject 1>. <Picture 2> supplies <Subject 2>. Replace the person in <Subject 1> with <Subject 2>, keeping exact pose, camera framing, and bright Korean drama lighting." spellcheck="false"></textarea>
    </div>
    <div class="row" style="justify-content:space-between;flex-wrap:wrap;gap:8px">
      <div class="row" style="gap:12px;flex-wrap:wrap">
        <label class="row small" style="gap:4px;cursor:pointer"><input type="checkbox" id="rvMakeDepth" checked style="width:auto"><span>Depth 비디오 생성</span></label>
        <label class="row small" style="gap:4px;cursor:pointer"><input type="checkbox" id="rvMakeI2i" checked style="width:auto"><span>첫 프레임 I2I 생성</span></label>
        <label class="row small" style="gap:4px;cursor:pointer"><input type="checkbox" id="rvKeepAudio" style="width:auto"><span>원본 오디오 유지</span></label>
        <label class="row small" style="gap:4px;cursor:pointer"><input type="checkbox" id="rvCreateClip" checked style="width:auto"><span>새 클립 초안 자동 생성</span></label>
      </div>
      <div class="row" style="gap:6px">
        <button type="button" class="ghost small" id="rvCancelBtn">닫기</button>
        <button type="button" class="ghost small" id="rvPrepOnlyBtn">에셋·클립 준비만</button>
        <button type="button" class="small" id="rvPrepRunBtn">준비 + 바로 생성</button>
      </div>
    </div>
  </div>`;
}

function bindRefVideoBox(w) {
  $("#toggleRefVideoBtn")?.addEventListener("click", () => { refVideoBoxOpen = !refVideoBoxOpen; assetsTab(w); });
  if (!refVideoBoxOpen || !$("#refVideoBox")) return;
  $("#rvCancelBtn").onclick = () => { refVideoBoxOpen = false; assetsTab(w); };
  $("#rvUploadVid").onchange = async e => {
    const f = e.target.files[0]; e.target.value = ""; if (!f) return;
    try {
      const m = await uploadMedia(w.id, f);
      const created = await api(`/api/works/${w.id}/assets`, "POST", { file_id: m.id, file_name: m.name });
      w.assets.push(created);
      assetsTab(w);
      const sel = $("#rvVideoPick");
      if (sel) sel.value = `asset:${created.id}`;
      toast(`"${m.name}" 업로드 완료! 아래에서 변환을 실행하세요.`);
    } catch (err) { toast(err.message); }
  };
  const runPrep = async autoGen => {
    const val = $("#rvVideoPick")?.value || "";
    if (!val) return toast("먼저 레퍼런스 비디오를 선택하거나 올려 주세요.");
    const [source_kind, source_id] = val.split(":");
    const ref_assets = [...$("#refVideoBox").querySelectorAll(".rv-ref-img:checked")].map(el => el.value);
    const make_depth = !!$("#rvMakeDepth")?.checked;
    const make_i2i = !!$("#rvMakeI2i")?.checked;
    const keep_audio = !!$("#rvKeepAudio")?.checked;
    const create_clip = !!$("#rvCreateClip")?.checked;
    const i2i_prompt = $("#rvPrompt")?.value || "";
    if (autoGen && genProvider === "runninghub" && !confirm("RunningHub 크레딧을 사용해 Depth/I2I 에셋을 바로 생성할까요?")) return;
    const btn = autoGen ? $("#rvPrepRunBtn") : $("#rvPrepOnlyBtn");
    btn.disabled = true; btn.textContent = "처리 중…";
    try {
      const res = await api(`/api/works/${w.id}/ref-video-prep`, "POST", {
        source_kind, source_id, ref_assets, i2i_prompt,
        make_depth, make_i2i, keep_audio, create_clip,
        auto_generate: autoGen, provider: genProvider,
      });
      const fresh = await api(`/api/works/${w.id}`);
      Object.assign(w, fresh);
      jobsList = await api(`/api/jobs?work_id=${w.id}`);
      refVideoBoxOpen = false;
      showTab(w);
      const parts = ["첫 프레임 추출"];
      if (res.depth_asset) parts.push("Depth 에셋");
      if (res.i2i_asset) parts.push("I2I 에셋");
      if (res.clip) parts.push("클립 초안");
      if (res.jobs?.length) parts.push(`생성 큐 ${res.jobs.length}건 시작`);
      toast(`${parts.join(" · ")} 완료!`);
    } catch (err) {
      btn.disabled = false;
      btn.textContent = autoGen ? "준비 + 바로 생성" : "에셋·클립 준비만";
      toast(err.message);
    }
  };
  $("#rvPrepOnlyBtn").onclick = () => runPrep(false);
  $("#rvPrepRunBtn").onclick = () => runPrep(true);
}

function assetsTab(w) {
  const all = w.assets ||= [];
  const missingGenCnt = all.filter(a => !a.file_id && (String(a.prompt || "").trim() || (a.workflow === "api_asset_video_depth.json" && a.refs?.length))).length;
  const cardsHtml = all.length ? `<div class="asset-grid">${all.map(a => {
    const metaParts = [];
    if (a.workflow) metaParts.push(`<span class="wf-badge">${esc(a.workflow.replace(/^api_/, "").replace(/\.json$/i, ""))}</span>`);
    if (a.keep_audio) metaParts.push(`<span class="probe-badge probe-ok">오디오 유지</span>`);
    if (a.refs?.length) metaParts.push(`<span class="small muted">refs: ${esc(a.refs.join(", "))}</span>`);
    const job = activeJobFor("asset", a.id);
    const genLabel = job ? (job.status === "running" ? "생성 중…" : "대기 중…") : (a.file_id ? "재생성" : "생성");
    return `<div class="asset-card" data-aid="${a.id}">
      <div class="row head" style="margin-bottom:6px">
        <span class="small" style="font-weight:600;overflow-wrap:anywhere">${esc(a.file_name || "파일 미등록")}</span>
        <div class="row">
          ${renderVerNav(a.history, a.file_id)}
          <button type="button" class="small ${a.file_id ? "ghost" : ""} a-gen" ${job ? "disabled" : ""} title="선택한 생성 서버에서 새 시드로 생성합니다">${genLabel}</button>
          <label class="ghostbtn small" style="padding:2px 8px;font-size:11.5px">${a.file_id ? "교체" : "올리기"}<input type="file" class="a-file"></label>
          ${a.file_id ? `<a class="small" href="${mediaUrl(w.id, a.file_id)}" target="_blank" rel="noopener">새 탭</a>` : ""}
          <button class="ghost small a-del">삭제</button>
        </div>
      </div>
      ${previewHtml(w.id, a.file_id, a.file_name, "asset-thumb")}
      ${metaParts.length ? `<div class="row asset-meta">${metaParts.join("")}</div>` : ""}
      <div style="margin-top:6px">
        <div class="row head" style="margin-bottom:3px">
          <span class="small muted">생성 프롬프트</span>
          <button type="button" class="ghost small a-copy-prompt" style="padding:1px 8px;font-size:11.5px">복사</button>
        </div>
        <textarea class="prompt-box asset-prompt a-prompt" placeholder="에셋 생성 프롬프트 (비워 두어도 됩니다)" spellcheck="false">${esc(a.prompt || "")}</textarea>
      </div>
    </div>`;
  }).join("")}</div>` : `<div class="panel"><p class="muted">등록된 에셋이 없어요.</p></div>`;

  const fillHtml = renderFillBox(
    "에셋 결과 붙여넣기 → 자동 채우기",
    "{assets: [...]} 또는 고속 통합 JSON 자동 인식",
    "챗봇이 출력한 에셋 JSON 블록을 붙여넣은 뒤 [자동 분배 · 저장]을 누르세요.",
    "assets"
  );

  $("#tabBody").innerHTML = `<div class="panel partbar">
      <div class="row">
        <label class="ghostbtn small">+ 에셋 파일 올리기<input type="file" id="newAssetFiles" multiple></label>
        <button type="button" class="ghost small" id="toggleRefVideoBtn" title="레퍼런스 비디오에서 첫 프레임 추출 + Depth 비디오 + I2I 이미지 에셋 + H3 클립 초안을 한 번에 구성합니다">${refVideoBoxOpen ? "비디오 변환 닫기" : "+ 레퍼런스 비디오 변환"}</button>
        <span class="small muted" id="newAssetState"></span>
      </div>
      <div class="row">
        ${renderProviderSelect()}
        <button class="small ${missingGenCnt ? "" : "ghost"}" id="genMissingAssetsBtn" ${missingGenCnt ? "" : "disabled"} title="${missingGenCnt ? `파일이 아직 없는 에셋 ${missingGenCnt}개를 선택한 서버 큐에 일괄 등록합니다` : "미생성 에셋이 없어요"}">미생성 일괄 생성 (${missingGenCnt})</button>
        <button class="ghost small" id="copyStep2Btn" title="같은 채팅창에 이어서 붙여넣어 에셋 목록과 프롬프트를 받아옵니다">챗봇용 에셋 지시 복사</button>
        <button class="ghost small" id="toggleGeminiFillBtn">${fillBoxOpen ? "붙여넣기 닫기" : "챗봇 결과 붙여넣기"}</button>
        <button class="ghost small" id="exportAssetsReviewBtn" title="이미지 시트 PNG와 오디오/영상 에셋 MP4를 data/reviews 폴더에 저장합니다">검수 파일 저장</button>
        <button class="ghost small" id="copyAssetsReviewBtn" title="웹 챗봇에 검수 파일과 함께 붙여넣을 검수 질문을 복사합니다">검수 질문 복사</button>
        <button class="ghost small" id="openReviewDirBtn" title="data/reviews 폴더를 탐색기에서 엽니다">검수 폴더</button>
      </div>
    </div>
    ${renderRefVideoBox(w)}
    ${fillHtml}
    ${cardsHtml}`;

  $("#copyStep2Btn").onclick = async () => {
    try {
      await flush();
      await navigator.clipboard.writeText(buildStep2AssetsPrompt(w));
      toast("챗봇용 에셋 지시 프롬프트를 복사했어요.");
    } catch { toast("복사에 실패했어요."); }
  };
  $("#exportAssetsReviewBtn").onclick = async () => {
    const btn = $("#exportAssetsReviewBtn");
    btn.disabled = true; btn.textContent = "저장 중…";
    try {
      const res = await api(`/api/works/${w.id}/review-export`, "POST", { target: "assets" });
      if (!res.files?.length) toast("저장할 업로드된 에셋 파일이 없어요.");
      else toast(`data/reviews에 ${res.files.length}개 파일 저장 완료 (${res.files.join(", ")})`);
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; btn.textContent = "검수 파일 저장"; }
  };
  $("#copyAssetsReviewBtn").onclick = async () => {
    try {
      await navigator.clipboard.writeText(buildAssetsReviewPrompt(w));
      toast("에셋 검수 질문을 복사했어요.");
    } catch { toast("복사에 실패했어요."); }
  };
  $("#openReviewDirBtn").onclick = openReviewsFolder;
  bindProviderSelect(w);
  bindRefVideoBox(w);
  $("#genMissingAssetsBtn")?.addEventListener("click", async () => {
    if (genProvider === "runninghub" && !confirm(`RunningHub 크레딧을 사용해 미생성 에셋 ${missingGenCnt}개를 일괄 생성할까요?`)) return;
    try {
      const res = await api(`/api/works/${w.id}/generate`, "POST", { target: "assets_missing", provider: genProvider });
      jobsList = await api(`/api/jobs?work_id=${w.id}`);
      assetsTab(w);
      toast(`${(res.jobs || []).length}개 에셋 생성을 ${genProvider === "runninghub" ? "RunningHub" : "로컬 ComfyUI"} 큐에 등록했어요.`);
    } catch (err) { toast(err.message); }
  });
  bindFillBox(w, "assets");

  $("#newAssetFiles").onchange = async e => {
    const files = [...e.target.files]; e.target.value = "";
    if (!files.length) return;
    for (let i = 0; i < files.length; i++) {
      if ($("#newAssetState")) $("#newAssetState").textContent = `올리는 중… ${i + 1} / ${files.length}`;
      try {
        const m = await uploadMedia(w.id, files[i]);
        const created = await api(`/api/works/${w.id}/assets`, "POST", { file_id: m.id, file_name: m.name });
        w.assets.push(created);
      } catch (err) { toast(`${files[i].name}: ${err.message}`); }
    }
    showTab(w);
    toast(`${files.length}개 에셋을 등록했어요.`);
  };

  $("#tabBody").querySelectorAll(".asset-card").forEach(card => {
    const aid = card.dataset.aid, a = w.assets.find(x => x.id === aid);
    const patchAsset = async patch => {
      try {
        const u = await api(`/api/works/${w.id}/assets/${aid}`, "PUT", patch);
        Object.assign(a, u);
        saveState("on", "저장됨");
      } catch (err) { toast(err.message); }
    };
    card.querySelector(".a-gen").onclick = async () => {
      try {
        await api(`/api/works/${w.id}/generate`, "POST", { target: "asset", id: aid, provider: genProvider });
        jobsList = await api(`/api/jobs?work_id=${w.id}`);
        assetsTab(w);
        toast(`"${a.file_name || "에셋"}" 생성을 ${genProvider === "runninghub" ? "RunningHub" : "로컬 ComfyUI"}에서 시작했어요.`);
      } catch (err) { toast(err.message); }
    };
    const promptEl = card.querySelector(".a-prompt");
    promptEl.onblur = () => { if (promptEl.value !== (a.prompt || "")) patchAsset({ prompt: promptEl.value }); };
    card.querySelector(".a-copy-prompt").onclick = async () => {
      try { await navigator.clipboard.writeText(promptEl.value || ""); toast("에셋 프롬프트를 복사했어요."); }
      catch { toast("복사에 실패했어요."); }
    };
    const aVers = Array.isArray(a.history) ? a.history.filter(h => h && h.file_id) : [];
    const switchAssetVer = async delta => {
      const curIdx = aVers.findIndex(h => h.file_id === a.file_id);
      const nextIdx = (curIdx >= 0 ? curIdx : aVers.length - 1) + delta;
      if (nextIdx < 0 || nextIdx >= aVers.length) return;
      await patchAsset({ file_id: aVers[nextIdx].file_id });
      assetsTab(w);
      toast(`${a.file_name || "에셋"} v${nextIdx + 1}/${aVers.length} 버전을 선택했어요.`);
    };
    card.querySelector(".ver-prev")?.addEventListener("click", () => switchAssetVer(-1));
    card.querySelector(".ver-next")?.addEventListener("click", () => switchAssetVer(1));
    card.querySelectorAll("img").forEach(img => {
      img.onclick = () => openLightbox(img.src, img.alt || a.file_name || "");
    });
    card.querySelector(".a-del").onclick = async () => {
      if (!confirm(`"${a.file_name || "에셋"}"을 삭제할까요?`)) return;
      try { await api(`/api/works/${w.id}/assets/${aid}`, "DELETE"); w.assets = w.assets.filter(x => x.id !== aid); showTab(w); }
      catch (err) { toast(err.message); }
    };
    card.querySelector(".a-file").onchange = async e => {
      const f = e.target.files[0]; e.target.value = ""; if (!f) return;
      try {
        const m = await uploadMedia(w.id, f);
        const patch = { file_id: m.id };
        if (!a.file_name) patch.file_name = m.name;
        await patchAsset(patch);
        assetsTab(w);
      } catch (err) { toast(err.message); }
    };
  });
}

function resolveRefPreview(w, ref) {
  if (ref.kind === "source") {
    const s = (w.sources || []).find(x => x.id === ref.ref_id);
    const fname = s?.name || ref.label;
    return { url: s ? srcUrl(w.id, s.id) : "", name: fname, isImg: isImgName(fname), isAud: isAudName(fname), isVid: isVidName(fname) };
  }
  const a = (w.assets || []).find(x => x.id === ref.ref_id);
  const fid = a?.file_id || ref.file_id, fname = a?.file_name || ref.label;
  return { url: fid ? mediaUrl(w.id, fid) : "", name: fname, isImg: isImgName(fname), isAud: isAudName(fname), isVid: isVidName(fname) };
}

function clipsTab(w) {
  const clips = w.clips ||= [];
  const refChoices = [];
  (w.assets || []).forEach(a => {
    const fn = a.file_name;
    if (fn) refChoices.push({ key: `asset:${a.id}`, label: fn, kind: "asset", ref_id: a.id, file_id: a.file_id || "", baseLabel: fn });
  });
  (w.sources || []).forEach(s => {
    if (isImgName(s.name) || isAudName(s.name) || isVidName(s.name)) refChoices.push({ key: `source:${s.id}`, label: s.name, kind: "source", ref_id: s.id, file_id: s.id, baseLabel: s.name });
  });
  const refOptHtml = `<option value="">레퍼런스 파일 선택…</option>`
    + refChoices.map(rc => `<option value="${esc(rc.key)}">${esc(rc.label)}</option>`).join("");

  const cardsHtml = clips.length ? clips.map((c, idx) => {
    const slots = [
      ["draft", "1. Draft (구도·움직임 확인 · 0.2MP)"],
      ["main", "2. 최종 본영상 (0.5MP HD)"],
      ["preshot", "대표 스틸 (상세 구성 확인)"],
    ].map(([slot, title]) => {
      const fid = c[`${slot}_id`], fname = c[`${slot}_name`];
      const shist = c.history?.[slot] || [];
      const job = activeJobFor(`clip_${slot}`, c.id);
      const genLabel = job ? (job.status === "running" ? "생성 중…" : "대기 중…") : (fid ? "재생성" : "생성");
      return `<div class="media-slot" data-slot="${slot}">
        <div class="media-slot-head">
          <span>${esc(title)}</span>
          <div class="row">
            ${renderVerNav(shist, fid)}
            <button type="button" class="small ${fid ? "ghost" : ""} c-slot-gen" ${job ? "disabled" : ""} style="padding:2px 8px;font-size:11.5px">${genLabel}</button>
            <label class="ghostbtn small" style="padding:2px 8px;font-size:11.5px">${fid ? "교체" : "올리기"}<input type="file" class="c-slot-file"></label>
            ${fid ? `<a class="small" href="${mediaUrl(w.id, fid)}" target="_blank" rel="noopener">새 탭</a><button class="ghost small c-slot-clr">×</button>` : ""}
          </div>
        </div>
        ${previewHtml(w.id, fid, fname)}
        ${fname ? `<div class="small muted" style="overflow-wrap:anywhere">${esc(fname)}</div>` : ""}
      </div>`;
    }).join("");

    const refs = c.refs || [];
    let picIdx = 0, audIdx = 0, vidIdx = 0;
    const refChips = refs.length ? `<div class="ref-strip">${refs.map((r, ri) => {
      const pv = resolveRefPreview(w, r);
      const tag = pv.isAud ? `&lt;Audio ${++audIdx}&gt;` : pv.isVid ? `&lt;Video ${++vidIdx}&gt;` : `&lt;Picture ${++picIdx}&gt;`;
      const lvl = r.level === "full" || r.level === "weak" ? r.level : "";
      return `<div class="ref-chip" data-ri="${ri}">
        ${pv.url && pv.isImg ? `<img src="${pv.url}" alt="">` : ""}
        <div style="flex:1;min-width:0">
          <div class="row" style="gap:5px"><span class="pic-badge">${tag}</span><button type="button" class="lvl-badge lvl-${lvl || "none"} ref-lvl" title="참조 수준 전환 (미지정 → full → weak)">${lvl || "참조"}</button><span class="small" style="font-weight:600;overflow-wrap:anywhere">${esc(pv.name)}</span></div>
        </div>
        <div class="row" style="flex-direction:column;gap:2px">
          <button class="ghost small ref-up" ${ri === 0 ? "disabled" : ""} style="padding:1px 5px">◀</button>
          <button class="ghost small ref-del" style="padding:1px 5px">×</button>
        </div>
      </div>`;
    }).join("")}</div>` : `<div class="small muted" style="margin:4px 0">등록된 레퍼런스가 없어요.</div>`;

    const warnHtml = (c.warnings && c.warnings.length)
      ? `<div class="clip-warns">${c.warnings.map(msg => `<div class="clip-warn">⚠ ${esc(msg)}</div>`).join("")}</div>`
      : "";

    return `<div class="clip-card" data-cid="${c.id}">
      <div class="row head" style="margin-bottom:8px">
        <div class="row">
          <span class="cat-badge">#${idx + 1}</span>
          <label class="row small muted" style="gap:4px"><span>길이</span><input type="number" class="inline-input c-sec" min="1" max="120" step="0.5" value="${c.seconds ?? ""}" placeholder="초" style="width:64px"><span>초</span></label>
          <label class="row small muted" style="gap:4px" title="Draft 생성 시 자동 기록되며 최종 본영상에서 동일 시드를 재사용합니다"><span>시드</span><input type="number" class="inline-input c-seed" min="1" step="1" value="${c.seed ?? ""}" placeholder="자동" style="width:110px;font-family:ui-monospace,monospace"></label>
        </div>
        <button class="ghost small c-del">삭제</button>
      </div>
      ${warnHtml}
      <div class="clip-media-3">${slots}</div>
      <div style="margin-top:8px">
        <div class="small"><b>ComfyUI 투입 레퍼런스 (&lt;Picture N&gt; · &lt;Video N&gt; · &lt;Audio N&gt; 순서)</b></div>
        ${refChips}
        <form class="row ref-add-form" style="margin-top:6px">
          <select class="ref-pick" style="max-width:340px">${refOptHtml}</select>
          <select class="ref-lvl-pick" style="width:auto"><option value="">수준</option><option value="full">full</option><option value="weak">weak</option></select>
          <button class="ghost small">+ 추가</button>
        </form>
      </div>
      <div style="margin-top:10px">
        <div class="row head" style="margin-bottom:4px">
          <span class="small"><b>ComfyUI 투입 프롬프트</b></span>
          <button class="ghost small c-copy-prompt">프롬프트 복사</button>
        </div>
        <textarea class="prompt-box c-prompt" placeholder="ComfyUI 생성에 투입된 프롬프트 원문" spellcheck="false">${esc(c.prompt)}</textarea>
      </div>
    </div>`;
  }).join("") : `<div class="panel"><p class="muted">아직 등록된 클립이 없어요.</p></div>`;

  const fillHtml = renderFillBox(
    "클립 결과 붙여넣기 → 자동 채우기",
    "{clips: [...]} 또는 {clips, finals} 통합 JSON 자동 인식",
    "챗봇이 출력한 클립/합본 JSON 블록을 붙여넣은 뒤 [자동 분배 · 저장]을 누르세요.",
    "clips"
  );

  $("#tabBody").innerHTML = `<div class="panel partbar">
      <div class="row">
        <button class="small" id="newClipBtn">+ 클립 추가</button>
        ${renderProviderSelect()}
      </div>
      <div class="row">
        <button class="ghost small" id="copyStep3Btn" title="같은 채팅창에 이어서 붙여넣어 클립별 영상 프롬프트를 받아옵니다">챗봇용 클립 지시 복사</button>
        <button class="ghost small fast-btn" id="copyFast34Btn" title="클립 프롬프트와 합본·OST 계획을 한 번의 질문으로 받아올 때 사용">한번에 복사 (클립+합본)</button>
        <button class="ghost small" id="toggleGeminiFillBtn">${fillBoxOpen ? "붙여넣기 닫기" : "챗봇 결과 붙여넣기"}</button>
        <select id="clipReviewKind" style="width:auto;padding:3px 8px;font-size:12.5px">
          <option value="draft">Draft 합본</option>
          <option value="main">본영상 합본</option>
          <option value="preshot">대표 스틸 시트</option>
        </select>
        <button class="ghost small" id="exportClipsReviewBtn" title="선택한 종류의 검수 파일을 data/reviews 폴더에 저장합니다">검수 파일 저장</button>
        <button class="ghost small" id="copyClipsReviewBtn" title="웹 챗봇에 검수 파일과 함께 붙여넣을 검수 질문을 복사합니다">검수 질문 복사</button>
        <button class="ghost small" id="openReviewDirBtn" title="data/reviews 폴더를 탐색기에서 엽니다">검수 폴더</button>
      </div>
    </div>
    ${fillHtml}
    ${cardsHtml}`;

  $("#copyStep3Btn").onclick = async () => {
    try {
      await flush();
      await navigator.clipboard.writeText(buildStep3ClipsPrompt(w));
      toast("챗봇용 클립 지시 프롬프트를 복사했어요.");
    } catch { toast("복사에 실패했어요."); }
  };
  $("#copyFast34Btn").onclick = async () => {
    try {
      await flush();
      await navigator.clipboard.writeText(buildFast34Prompt(w));
      toast("클립+합본 한번에 지시 프롬프트를 복사했어요.");
    } catch { toast("복사에 실패했어요."); }
  };
  $("#exportClipsReviewBtn").onclick = async () => {
    const kind = $("#clipReviewKind").value;
    const btn = $("#exportClipsReviewBtn");
    btn.disabled = true; btn.textContent = "저장 중…";
    try {
      const res = await api(`/api/works/${w.id}/review-export`, "POST", { target: kind });
      if (!res.files?.length) toast("저장할 해당 클립 파일이 없어요.");
      else toast(`data/reviews에 ${res.files.length}개 파일 저장 완료 (${res.files.join(", ")})`);
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; btn.textContent = "검수 파일 저장"; }
  };
  $("#copyClipsReviewBtn").onclick = async () => {
    try {
      await navigator.clipboard.writeText(buildClipsReviewPrompt(w, $("#clipReviewKind").value));
      toast("클립 검수 질문을 복사했어요.");
    } catch { toast("복사에 실패했어요."); }
  };
  $("#openReviewDirBtn").onclick = openReviewsFolder;
  bindProviderSelect(w);
  bindRefVideoBox(w);
  bindFillBox(w, "clips");

  $("#newClipBtn").onclick = async () => {
    try {
      const created = await api(`/api/works/${w.id}/clips`, "POST", {});
      w.clips.push(created);
      showTab(w);
    } catch (err) { toast(err.message); }
  };

  $("#tabBody").querySelectorAll(".clip-card").forEach((card, idx) => {
    const cid = card.dataset.cid, c = w.clips.find(x => x.id === cid);
    const patchClip = async patch => {
      try { const u = await api(`/api/works/${w.id}/clips/${cid}`, "PUT", patch); Object.assign(c, u); saveState("on", "저장됨"); }
      catch (err) { toast(err.message); }
    };
    const secEl = card.querySelector(".c-sec");
    if (secEl) secEl.onblur = () => {
      const raw = secEl.value.trim();
      const next = raw === "" ? null : Number(raw);
      if (next !== (c.seconds ?? null)) patchClip({ seconds: next });
    };
    const seedEl = card.querySelector(".c-seed");
    if (seedEl) seedEl.onblur = () => {
      const raw = seedEl.value.trim();
      const next = raw === "" ? null : parseInt(raw, 10);
      if (next !== (c.seed ?? null)) patchClip({ seed: Number.isFinite(next) ? next : null });
    };
    const promptEl = card.querySelector(".c-prompt");
    promptEl.onblur = () => { if (promptEl.value !== c.prompt) patchClip({ prompt: promptEl.value }); };
    card.querySelector(".c-copy-prompt").onclick = async () => {
      try { await navigator.clipboard.writeText(promptEl.value || ""); toast("클립 프롬프트를 복사했어요."); }
      catch { toast("복사에 실패했어요."); }
    };
    card.querySelector(".c-del").onclick = async () => {
      if (!confirm(`#${idx + 1} 클립을 삭제할까요?`)) return;
      try { await api(`/api/works/${w.id}/clips/${cid}`, "DELETE"); w.clips = w.clips.filter(x => x.id !== cid); showTab(w); }
      catch (err) { toast(err.message); }
    };
    card.querySelectorAll(".media-slot").forEach(slotEl => {
      const slot = slotEl.dataset.slot;
      const sVers = Array.isArray(c.history?.[slot]) ? c.history[slot].filter(h => h && h.file_id) : [];
      const switchSlotVer = async delta => {
        const curId = c[`${slot}_id`];
        const curIdx = sVers.findIndex(h => h.file_id === curId);
        const nextIdx = (curIdx >= 0 ? curIdx : sVers.length - 1) + delta;
        if (nextIdx < 0 || nextIdx >= sVers.length) return;
        const target = sVers[nextIdx];
        await patchClip({ [`${slot}_id`]: target.file_id, [`${slot}_name`]: target.file_name || c[`${slot}_name`] });
        clipsTab(w);
        toast(`#${idx + 1} ${slot} v${nextIdx + 1}/${sVers.length} 버전을 선택했어요.`);
      };
      slotEl.querySelector(".ver-prev")?.addEventListener("click", () => switchSlotVer(-1));
      slotEl.querySelector(".ver-next")?.addEventListener("click", () => switchSlotVer(1));
      slotEl.querySelector(".c-slot-gen")?.addEventListener("click", async () => {
        try {
          await api(`/api/works/${w.id}/generate`, "POST", { target: `clip_${slot}`, id: cid, provider: genProvider });
          jobsList = await api(`/api/jobs?work_id=${w.id}`);
          clipsTab(w);
          toast(`#${idx + 1} ${slot} 생성을 ${genProvider === "runninghub" ? "RunningHub" : "로컬 ComfyUI"}에서 시작했어요.`);
        } catch (err) { toast(err.message); }
      });
      slotEl.querySelector(".c-slot-file").onchange = async e => {
        const f = e.target.files[0]; e.target.value = ""; if (!f) return;
        try { const m = await uploadMedia(w.id, f); await patchClip({ [`${slot}_id`]: m.id, [`${slot}_name`]: m.name }); clipsTab(w); }
        catch (err) { toast(err.message); }
      };
      slotEl.querySelector(".c-slot-clr")?.addEventListener("click", async () => {
        await patchClip({ [`${slot}_id`]: "", [`${slot}_name`]: "" }); clipsTab(w);
      });
    });
    card.querySelectorAll(".ref-chip").forEach(chip => {
      const ri = +chip.dataset.ri;
      chip.querySelector(".ref-lvl").onclick = async () => {
        const cur = c.refs[ri].level || "";
        c.refs[ri].level = cur === "" ? "full" : cur === "full" ? "weak" : "";
        await patchClip({ refs: c.refs }); clipsTab(w);
      };
      chip.querySelector(".ref-up").onclick = async () => {
        if (ri <= 0) return;
        [c.refs[ri - 1], c.refs[ri]] = [c.refs[ri], c.refs[ri - 1]];
        await patchClip({ refs: c.refs }); clipsTab(w);
      };
      chip.querySelector(".ref-del").onclick = async () => {
        c.refs.splice(ri, 1);
        await patchClip({ refs: c.refs }); clipsTab(w);
      };
    });
    card.querySelector(".ref-add-form").onsubmit = async e => {
      e.preventDefault();
      const key = e.target.querySelector(".ref-pick").value;
      const level = e.target.querySelector(".ref-lvl-pick").value;
      const picked = refChoices.find(x => x.key === key);
      if (!picked) return toast("레퍼런스를 선택해 주세요.");
      c.refs.push({ kind: picked.kind, ref_id: picked.ref_id, file_id: picked.file_id, label: picked.baseLabel, level });
      await patchClip({ refs: c.refs });
      clipsTab(w);
    };
  });
}

function finalsTab(w) {
  const finals = w.finals ||= [];
  const cardsHtml = finals.length ? finals.map((f, idx) => `<div class="final-card" data-fid="${f.id}">
    <div class="row head" style="margin-bottom:8px">
      <div class="row" style="flex:1;min-width:200px">
        <span class="cat-badge">v${idx + 1}</span>
        <input class="inline-input f-title" value="${esc(f.title)}" style="flex:1;font-weight:600" placeholder="합본 제목/버전">
      </div>
      <div class="row">
        <label class="ghostbtn small">${f.file_id ? "영상 교체" : "영상 올리기"}<input type="file" class="f-file" accept="video/*,audio/*"></label>
        ${f.file_id ? `<a class="small" href="${mediaUrl(w.id, f.file_id)}" target="_blank" rel="noopener">새 탭</a>` : ""}
        <button class="ghost small f-del">삭제</button>
      </div>
    </div>
    ${f.file_id ? (isVidName(f.file_name) ? `<video class="final-video" controls preload="metadata" src="${mediaUrl(w.id, f.file_id)}"></video>` : previewHtml(w.id, f.file_id, f.file_name, "final-video")) : `<div class="media-empty">등록된 합본 영상이 없어요.</div>`}
    ${f.file_name ? `<div class="small muted" style="margin-bottom:8px">${esc(f.file_name)}</div>` : ""}
    <div class="metagrid">
      <div class="field"><label>편집 · 타이포 · 색보정 메모</label><textarea class="f-edit" placeholder="컷 연결, 타이틀 카드, 세이프존, 색보정·트랜지션 기록…" style="min-height:80px" spellcheck="false">${esc(f.edit_note)}</textarea></div>
      <div class="field"><label>BGM · 사운드 · 자막 메모</label><textarea class="f-audio" placeholder="OST 덕킹, 효과음 레이어, 외부/내장 음성 믹싱, 자막 포인트…" style="min-height:80px" spellcheck="false">${esc(f.audio_note)}</textarea></div>
    </div>
  </div>`).join("") : `<div class="panel"><p class="muted">아직 등록된 합본 영상이 없어요. 편집 완료본을 버전별로 기록해 두세요.</p></div>`;

  const fillHtml = renderFillBox(
    "합본·OST 결과 붙여넣기 → 자동 채우기",
    "{finals: [...]} JSON 자동 인식",
    "챗봇이 출력한 합본·OST 계획 JSON 블록을 붙여넣은 뒤 [자동 분배 · 저장]을 누르세요.",
    "finals"
  );

  $("#tabBody").innerHTML = `<div class="panel partbar">
      <span class="small muted">합본 · OST 계획 (4단계)</span>
      <div class="row">
        <button class="ghost small" id="copyStep4Btn" title="같은 채팅창에 이어서 붙여넣어 편집·OST 믹싱 계획을 받아옵니다">챗봇용 합본·OST 지시 복사</button>
        <button class="ghost small" id="toggleGeminiFillBtn">${fillBoxOpen ? "붙여넣기 닫기" : "챗봇 결과 붙여넣기"}</button>
      </div>
    </div>
    ${fillHtml}
    <form class="panel addbox" id="newFinalForm">
      <div class="row">
        <input id="newFinalTitle" placeholder="새 합본 제목/버전" style="flex:1;min-width:220px">
        <label class="ghostbtn small">영상 첨부(선택)<input type="file" id="newFinalFile" accept="video/*,audio/*"></label>
        <span class="small muted" id="newFinalFileName"></span>
        <button class="small">+ 합본 추가</button>
      </div>
    </form>
    ${cardsHtml}`;

  $("#copyStep4Btn").onclick = async () => {
    try {
      await flush();
      await navigator.clipboard.writeText(buildStep4FinalsPrompt(w));
      toast("챗봇용 합본·OST 지시 프롬프트를 복사했어요.");
    } catch { toast("복사에 실패했어요."); }
  };
  bindFillBox(w, "finals");

  $("#newFinalFile").onchange = e => { $("#newFinalFileName").textContent = e.target.files[0]?.name || ""; };
  $("#newFinalForm").onsubmit = async e => {
    e.preventDefault();
    const f = $("#newFinalFile").files[0];
    const title = $("#newFinalTitle").value.trim() || (f ? f.name : `합본 v${finals.length + 1}`);
    try {
      let file_id = "", file_name = "";
      if (f) { const m = await uploadMedia(w.id, f); file_id = m.id; file_name = m.name; }
      const created = await api(`/api/works/${w.id}/finals`, "POST", { title, file_id, file_name });
      w.finals.push(created);
      showTab(w);
      toast("합본을 등록했어요.");
    } catch (err) { toast(err.message); }
  };

  $("#tabBody").querySelectorAll(".final-card").forEach(card => {
    const fid = card.dataset.fid, f = w.finals.find(x => x.id === fid);
    const patchFinal = async patch => {
      try { const u = await api(`/api/works/${w.id}/finals/${fid}`, "PUT", patch); Object.assign(f, u); saveState("on", "저장됨"); }
      catch (err) { toast(err.message); }
    };
    const titleEl = card.querySelector(".f-title"), editEl = card.querySelector(".f-edit"), audEl = card.querySelector(".f-audio");
    titleEl.onblur = () => { if (titleEl.value.trim() !== f.title) patchFinal({ title: titleEl.value.trim() || f.title }); };
    editEl.onblur = () => { if (editEl.value !== f.edit_note) patchFinal({ edit_note: editEl.value }); };
    audEl.onblur = () => { if (audEl.value !== f.audio_note) patchFinal({ audio_note: audEl.value }); };
    card.querySelector(".f-file").onchange = async e => {
      const file = e.target.files[0]; e.target.value = ""; if (!file) return;
      try { const m = await uploadMedia(w.id, file); await patchFinal({ file_id: m.id, file_name: m.name }); finalsTab(w); }
      catch (err) { toast(err.message); }
    };
    card.querySelector(".f-del").onclick = async () => {
      if (!confirm(`"${f.title}" 합본을 삭제할까요?`)) return;
      try { await api(`/api/works/${w.id}/finals/${fid}`, "DELETE"); w.finals = w.finals.filter(x => x.id !== fid); showTab(w); }
      catch (err) { toast(err.message); }
    };
  });
}

// ---------------------------------------------------------------- 종료, 화면 이동
$("#quitBtn").onclick = async () => {
  if (uploading) return toast("원작 파일을 올리는 중이에요. 끝난 뒤에 종료하세요.");
  await flush();
  if (dirty.size && !confirm("아직 저장하지 못한 글이 있어요. 그래도 종료할까요?")) return;
  try { await api("/api/quit", "POST", {}); } catch (e) { return toast(e.message); }
  dirty.clear(); clearTimeout(timer);
  quitDone = true; turn++;
  $("#saveBox").hidden = true; power(false);
  $("#main").innerHTML = `<div class="panel">Mstudio 를 종료했어요. 이 창을 닫아도 돼요.</div>`;
};

// ---------------------------------------------------------------- 켜짐·꺼짐 표시, 뒤에서(에이전트가) 바꾼 내용 반영
let quitDone = false, build = null, pid = null;
function power(on) {
  $("#powerDot").className = "dot " + (on ? "on" : "off"); $("#powerText").textContent = on ? "켜짐" : "꺼짐";
  document.title = on ? "Mstudio 0.1.3" : "Mstudio 0.1.3 (꺼짐)"; $("#quitBtn").hidden = !on;
}
async function watch() {
  try {
    const s = await api("/api/status");
    const idle = !dirty.size && !flushing && !uploading;
    if (build === null) { build = s.build; pid = s.pid; }
    else if (idle && (build !== s.build || quitDone && pid !== s.pid)) return location.reload();
    if (!quitDone) { power(true); if (idle && work) await sync(work).catch(e => { if (e.status === 404 && location.hash.includes(work?.id)) { toast("삭제된 작품이에요."); location.hash = "#/"; } }); }
  } catch { power(false); }
  setTimeout(watch, 3000);
}
async function sync(w) {
  const activeTag = document.activeElement?.tagName;
  if (activeTag === "INPUT" || activeTag === "SELECT") return;
  const mediaPlaying = [...document.querySelectorAll("#tabBody video, #tabBody audio")].some(m => !m.paused);
  const before = edits, [d, nextJobs] = await Promise.all([api(`/api/works/${w.id}`), api(`/api/jobs?work_id=${w.id}`).catch(() => jobsList)]);
  const jobsChanged = JSON.stringify(nextJobs) !== JSON.stringify(jobsList);
  for (const j of nextJobs) {
    if (j.status === "error" && j.error && !seenJobErrors.has(j.id)) {
      seenJobErrors.add(j.id);
      toast(`생성 실패 (${j.label || j.target}): ${j.error}`);
    }
  }
  jobsList = nextJobs;
  d.sources ||= []; d.answers ||= {};
  d.media ||= {}; d.assets ||= []; d.clips ||= []; d.finals ||= [];
  if (work !== w || before !== edits || dirty.size || flushing || uploading) return;
  const ansChanged = d.updated !== w.updated || JSON.stringify(d.answers) !== JSON.stringify(w.answers);
  const prodChanged = JSON.stringify([d.assets, d.clips, d.finals])
    !== JSON.stringify([w.assets, w.clips, w.finals]);
  if (!ansChanged && !prodChanged && !jobsChanged && d.name === w.name && d.sources.map(s => s.id).join() === w.sources.map(s => s.id).join()) return;

  w.updated = d.updated; w.answers = d.answers;
  w.media = d.media; w.assets = d.assets; w.clips = d.clips; w.finals = d.finals;
  if (d.name !== w.name) { w.name = d.name; $("#wName").textContent = w.name || "(이름 없음)"; }
  const n = doc.sections.length;
  if ((prodChanged || jobsChanged) && tab >= n + 2 && tab <= n + 4 && !fillBoxOpen && activeTag !== "TEXTAREA" && !mediaPlaying) { showTab(w); return; }

  const bag = w.answers;
  document.querySelectorAll("#tabBody textarea[data-key]").forEach(el => {
    const v = bag[el.dataset.key] ?? "";
    if (el.value === v) return;
    const at = el.selectionStart; el.value = v;
    if (el === document.activeElement) el.setSelectionRange(Math.min(at, v.length), Math.min(at, v.length));
    el.grow();
  });
  const ids = l => l.map(s => s.id).join();
  if (ids(d.sources) !== ids(w.sources)) { w.sources = d.sources; sourceList($("#srcView")?.dataset.id); }
}
async function route() {
  if (quitDone) return;
  const t = ++turn, m = location.hash.match(/^#\/w\/([0-9a-f]{32})$/);
  try {
    doc ||= parse((await api("/api/questions")).text);
    if (rulesText === null) rulesText = (await api("/api/rules")).text;
    if (promptGuideText === null) promptGuideText = (await api("/api/prompt-guide")).text;
    await (m ? workView(m[1], t) : home(t));
    if (t === turn) window.scrollTo(0, 0);
  } catch (e) {
    if (t === turn) $("#main").innerHTML = `<div class="panel">${esc(e.message)} <a href="#/">← 작품</a></div>`;
  }
}
window.addEventListener("hashchange", route);
route();
watch();
