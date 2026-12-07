const STAGE_NAMES = {
  queued: "排队中",
  resolving: "解析链接",
  downloading: "下载视频",
  transcribing: "语音转写",
  keyframes: "抽取关键帧",
  ocr: "识别画面文字",
  summarizing: "提炼知识点",
  rendering: "生成笔记",
  done: "完成",
  failed: "失败",
};

const form = document.getElementById("plan-form");
const urlInput = document.getElementById("url");
const goalInput = document.getElementById("goal");
const submitBtn = document.getElementById("submit");
const progressBox = document.getElementById("progress");
const barFill = document.getElementById("bar-fill");
const stageLabel = document.getElementById("stage-label");
const pctLabel = document.getElementById("pct");
const messageEl = document.getElementById("message");
const errorEl = document.getElementById("error");
const noteSection = document.getElementById("note-section");
const noteSummary = document.getElementById("note-summary");
const planSection = document.getElementById("plan-section");
const planBody = document.getElementById("plan-body");

let timer = null;

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const url = urlInput.value.trim();
  if (!url) return;
  stopPolling();
  reset();
  progressBox.classList.remove("hidden");
  setProgress(2, "提交任务…", "");
  submitBtn.disabled = true;

  try {
    const resp = await fetch("/api/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "提交失败");
    poll(data.job_id);
  } catch (err) {
    showError(err.message);
    submitBtn.disabled = false;
  }
});

function poll(jobId) {
  const tick = async () => {
    try {
      const resp = await fetch(`/api/jobs/${jobId}`);
      const job = await resp.json();
      if (!resp.ok) throw new Error(job.detail || "查询失败");
      setProgress(Math.round((job.progress || 0) * 100), STAGE_NAMES[job.stage] || job.stage, job.message || "");
      if (job.status === "done") {
        stopPolling();
        if (job.note_id) return buildPlan(job.note_id);
        throw new Error("任务完成但没有笔记 ID");
      }
      if (job.status === "failed") {
        stopPolling();
        submitBtn.disabled = false;
        throw new Error(`${job.error_code || "失败"}：${job.message || ""}${job.hint ? "\n💡 " + job.hint : ""}`);
      }
    } catch (err) {
      stopPolling();
      submitBtn.disabled = false;
      showError(err.message);
    }
  };
  timer = setInterval(tick, 1500);
  tick();
}

async function buildPlan(noteId) {
  try {
    setProgress(100, "读取笔记…", "");
    const resp = await fetch(`/api/notes/${noteId}/json`);
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "读取笔记失败");
    renderNote(data.doc, data.meta);
    noteSection.classList.add("visible");

    setProgress(100, "生成学习计划…（约 30~60 秒）", "正在让学习助手规划项目树");
    const goal = goalInput.value.trim();
    const planResp = await fetch(`/api/notes/${noteId}/plan`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ goal }),
    });
    const planData = await planResp.json();
    if (!planResp.ok) throw new Error(planData.detail || "生成计划失败");
    renderPlan(planData.plan, noteId);
    progressBox.classList.add("hidden");
    submitBtn.disabled = false;
  } catch (err) {
    submitBtn.disabled = false;
    showError(err.message);
  }
}

function renderNote(doc, meta) {
  const title = doc?.title || meta?.title || "（未命名）";
  const oneLiner = doc?.one_liner || "";
  const outline = doc?.outline || [];
  const glossary = doc?.glossary || [];
  const actionItems = doc?.action_items || [];
  const quiz = doc?.quiz || [];

  let html = `<h3>${esc(title)}</h3>`;
  if (oneLiner) html += `<div class="one-liner">${esc(oneLiner)}</div>`;

  if (outline.length) {
    html += `<div class="outline-item"><span class="heading">📑 大纲</span><ul>`;
    for (const sec of outline) {
      const h = sec.heading || "";
      html += `<li>${esc(h)}`;
      const pts = sec.points || [];
      if (pts.length) html += `<ul>${pts.slice(0, 4).map((p) => `<li>${esc(p)}</li>`).join("")}</ul>`;
      html += `</li>`;
    }
    html += `</ul></div>`;
  }
  if (actionItems.length) {
    html += `<div class="chips">${actionItems.map((x) => `<span class="chip">✅ ${esc(x)}</span>`).join("")}</div>`;
  }
  if (glossary.length) {
    html += `<div class="chips">${glossary.slice(0, 8).map((g) => `<span class="chip">${esc(g.term)}：${esc(g.meaning)}</span>`).join("")}</div>`;
  }
  noteSummary.innerHTML = html;
}

function renderPlan(plan, noteId) {
  planSection.classList.add("visible");
  if (!plan || plan.isComplete === false) {
    const q = plan?.question || "需要补充一点信息才能规划";
    planBody.innerHTML = `
      <div class="qa-box">
        <div class="q">🤔 ${esc(q)}</div>
        <p class="muted">请把补充信息填在上方「学习目标」里，再点一次「生成学习计划」。</p>
      </div>`;
    return;
  }

  const meta = plan.planMeta || {};
  const cond = meta.conditions || {};
  let html = `<div class="plan-root">${esc(plan.rootTitle || "学习计划")}</div>`;

  html += `<div class="plan-meta">`;
  if (meta.summary) html += `<div>📌 ${esc(meta.summary)}</div>`;
  html += `<div>🗓 ${meta.startDate || "?"} → ${meta.targetDate || "?"} · 每日 ${meta.dailyStudyMinutes || "?"} 分钟 · 每周 ${(meta.activeWeekdays || []).length} 天</div>`;
  if (cond.goalEvidence) html += `<div>🎯 达成标准：${esc(cond.goalEvidence)}</div>`;
  html += `</div>`;

  const tree = plan.planTree || [];
  html += `<ul class="plan-tree">${tree.map((n) => renderNode(n)).join("")}</ul>`;
  planBody.innerHTML = html;
}

function renderNode(node) {
  const title = node.title || "";
  const kind = title.startsWith("核心20") ? "core" : title.startsWith("扩展") ? "extension" : "";
  const prio = node.priority || "";
  const prioCls = prio === "high" ? "prio-high" : prio === "medium" ? "prio-medium" : "prio-low";
  let html = `<li class="plan-node">`;
  html += `<div class="node-title ${kind}">${esc(title)}`;
  if (prio) html += `<span class="prio ${prioCls}">${esc(prio)}</span>`;
  html += `</div>`;
  if (node.startDate || node.dueDate) {
    html += `<div class="node-meta">🗓 ${node.startDate || "?"} → ${node.dueDate || "?"}</div>`;
  }
  if (node.outcome) html += `<div class="node-outcome">✅ ${esc(node.outcome)}</div>`;
  const tasks = node.tasks || [];
  if (tasks.length) {
    html += `<div class="node-tasks">${tasks.map((t) => `· ${esc(t.text || "")}`).join("<br>")}</div>`;
  }
  const children = node.children || [];
  if (children.length) {
    html += `<ul>${children.map((c) => renderNode(c)).join("")}</ul>`;
  }
  html += `</li>`;
  return html;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function setProgress(pct, stage, msg) {
  barFill.style.width = `${Math.max(2, pct)}%`;
  pctLabel.textContent = `${pct}%`;
  stageLabel.textContent = stage;
  messageEl.textContent = msg;
}

function showError(text) {
  errorEl.classList.remove("hidden");
  errorEl.textContent = text;
}

function reset() {
  errorEl.classList.add("hidden");
  noteSection.classList.remove("visible");
  planSection.classList.remove("visible");
  noteSummary.innerHTML = "";
  planBody.innerHTML = "";
}

function stopPolling() {
  if (timer) {
    clearInterval(timer);
    timer = null;
  }
}
