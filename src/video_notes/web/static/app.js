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

const form = document.getElementById("job-form");
const urlInput = document.getElementById("url");
const submitBtn = document.getElementById("submit");
const progressBox = document.getElementById("progress");
const barFill = document.getElementById("bar-fill");
const stageLabel = document.getElementById("stage-label");
const pctLabel = document.getElementById("pct");
const messageEl = document.getElementById("message");
const errorEl = document.getElementById("error");

let timer = null;

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const url = urlInput.value.trim();
  if (!url) return;
  stopPolling();
  errorEl.classList.add("hidden");
  progressBox.classList.remove("hidden");
  barFill.style.width = "2%";
  stageLabel.textContent = "提交任务…";
  pctLabel.textContent = "0%";
  messageEl.textContent = "";
  submitBtn.disabled = true;

  try {
    const resp = await fetch("/api/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url,
        force: document.getElementById("force").checked,
        no_ocr: document.getElementById("no-ocr").checked,
      }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.detail || "提交失败");
    }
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
      update(job);
      if (job.status === "done") {
        stopPolling();
        submitBtn.disabled = false;
        if (job.note_id) {
          setTimeout(() => {
            window.location.href = `/notes/${job.note_id}`;
          }, 700);
        }
        return;
      }
      if (job.status === "failed") {
        stopPolling();
        submitBtn.disabled = false;
        showError(`${job.error_code || "失败"}：${job.message || ""}${job.hint ? "\n💡 " + job.hint : ""}`);
        return;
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

function update(job) {
  const pct = Math.round((job.progress || 0) * 100);
  barFill.style.width = `${Math.max(2, pct)}%`;
  pctLabel.textContent = `${pct}%`;
  stageLabel.textContent = STAGE_NAMES[job.stage] || job.stage || "处理中";
  messageEl.textContent = job.message || "";
}

function showError(text) {
  errorEl.classList.remove("hidden");
  errorEl.textContent = text;
}

function stopPolling() {
  if (timer) {
    clearInterval(timer);
    timer = null;
  }
}
