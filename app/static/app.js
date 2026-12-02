const form = document.getElementById("generate-form");
const fileInput = document.getElementById("image");
const dropZone = document.getElementById("drop-zone");
const sourcePreview = document.getElementById("source-preview");
const sourceImage = document.getElementById("source-image");
const sourceName = document.getElementById("source-name");
const preset = document.getElementById("preset");
const temperature = document.getElementById("temperature");
const temperatureValue = document.getElementById("temperature-value");
const submitButton = document.getElementById("submit-button");
const jobPanel = document.getElementById("job-panel");
const jobStage = document.getElementById("job-stage");
const jobMetrics = document.getElementById("job-metrics");
const statusMessage = document.getElementById("status-message");
const formError = document.getElementById("form-error");
const results = document.getElementById("results");
const emptyResults = document.getElementById("empty-results");
const resultTemplate = document.getElementById("result-template");
const historyList = document.getElementById("history-list");
const emptyHistory = document.getElementById("empty-history");
const historyTemplate = document.getElementById("history-template");
const cancelActiveButton = document.getElementById("cancel-active-job");
const cancelDialog = document.getElementById("cancel-dialog");
const cancelDialogDescription = document.getElementById("cancel-dialog-description");
let pendingCancelJobId = null;
const historyJobs = new Map();
const watchingJobs = new Set();
const comparisonClearedKey = "unlimited-svg-comparison-cleared-at";
const comparisonExcludedKey = "unlimited-svg-comparison-excluded";
let comparisonExcluded;
try {
  comparisonExcluded = new Set(JSON.parse(localStorage.getItem(comparisonExcludedKey) || "[]"));
} catch (_) {
  comparisonExcluded = new Set();
}
let comparisonClearedAt = Number(localStorage.getItem(comparisonClearedKey)) || 0;
let displayedActiveJobId = null;
let formSubmitting = false;
let settingsSaveTimer = null;
const dateTimeFormatter = new Intl.DateTimeFormat("zh-CN", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});
let selectedFile = null;
let previewUrl = null;

const presetValues = {
  fast: { resolution: "1024", tokens: 4000 },
  balanced: { resolution: "2048", tokens: 12000 },
  quality: { resolution: "2048", tokens: 30000 },
};

function currentSettings() {
  return {
    dtype: document.querySelector('input[name="dtype"]:checked').value,
    resolution: Number(document.querySelector('input[name="resolution"]:checked').value),
    max_new_tokens: Number(document.getElementById("max-new-tokens").value),
    temperature: Number(temperature.value),
  };
}

function applySettings(settings) {
  document.querySelector(`input[name="dtype"][value="${settings.dtype}"]`).checked = true;
  document.querySelector(`input[name="resolution"][value="${settings.resolution}"]`).checked = true;
  document.getElementById("max-new-tokens").value = settings.max_new_tokens;
  temperature.value = settings.temperature;
  temperatureValue.value = Number(settings.temperature).toFixed(2);
  const matchingPreset = Object.entries(presetValues).find(([, values]) => (
    Number(values.resolution) === settings.resolution && values.tokens === settings.max_new_tokens
  ));
  preset.value = matchingPreset && settings.temperature === 0 ? matchingPreset[0] : "custom";
}

async function loadSettings() {
  try {
    const response = await fetch("/api/settings", { cache: "no-store" });
    applySettings(await responseJson(response));
  } catch (error) {
    showError(`无法读取已保存参数：${error.message}`);
  }
}

async function saveSettings() {
  clearTimeout(settingsSaveTimer);
  try {
    const response = await fetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(currentSettings()),
      keepalive: true,
    });
    await responseJson(response);
  } catch (error) {
    showError(`参数保存失败：${error.message}`);
  }
}

function queueSettingsSave() {
  clearTimeout(settingsSaveTimer);
  settingsSaveTimer = setTimeout(saveSettings, 300);
}

const stageLabels = {
  queued: "排队中，等待 GPU",
  loading: "正在加载或切换模型",
  encoding: "正在编码图片",
  generating: "正在生成 SVG",
  complete: "生成完成",
  cancelling: "正在取消任务",
  cancelled: "任务已取消",
  failed: "任务失败",
};
const statusLabels = {
  queued: "排队中",
  running: "执行中",
  succeeded: "已完成",
  cancelled: "已取消",
  failed: "失败",
};

function formatBytes(bytes) {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "—";
  if (seconds < 60) return `${seconds.toFixed(1)} 秒`;
  const totalSeconds = Math.round(seconds);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const remainder = totalSeconds % 60;
  if (hours) return `${hours} 小时 ${minutes} 分 ${remainder} 秒`;
  return `${minutes} 分 ${remainder} 秒`;
}

function formatTimestamp(seconds) {
  if (!Number.isFinite(seconds)) return "—";
  return dateTimeFormatter.format(new Date(seconds * 1000));
}

function showError(message) {
  formError.textContent = message;
  formError.hidden = false;
}

function clearError() {
  formError.textContent = "";
  formError.hidden = true;
}

function setImage(file) {
  clearError();
  if (!file) return;
  if (file.type && !file.type.startsWith("image/")) {
    showError("请选择图片文件。支持 PNG、JPEG、WebP 和 GIF。");
    return;
  }
  if (file.size > 20 * 1024 * 1024) {
    showError("图片不能超过 20MB。");
    return;
  }
  selectedFile = file;
  try {
    const transfer = new DataTransfer();
    transfer.items.add(file);
    fileInput.files = transfer.files;
  } catch (_) {
    fileInput.removeAttribute("required");
  }
  fileInput.setCustomValidity("");
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = URL.createObjectURL(file);
  sourceImage.src = previewUrl;
  sourceName.textContent = `${file.name || "剪贴板图片"} · ${formatBytes(file.size)}`;
  sourcePreview.hidden = false;
  statusMessage.textContent = "图片已就绪，可以开始生成。";
}

fileInput.addEventListener("change", () => setImage(fileInput.files[0]));

document.addEventListener("paste", (event) => {
  const items = Array.from(event.clipboardData?.items || []);
  const imageItem = items.find((item) => item.type.startsWith("image/"));
  const file = imageItem?.getAsFile() || Array.from(event.clipboardData?.files || []).find((item) => item.type.startsWith("image/"));
  if (!file) return;
  event.preventDefault();
  const extension = file.type.split("/")[1] || "png";
  setImage(new File([file], `pasted-${Date.now()}.${extension}`, { type: file.type }));
});

for (const eventName of ["dragenter", "dragover"]) {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.add("dragover");
  });
}
for (const eventName of ["dragleave", "drop"]) {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.remove("dragover");
  });
}
dropZone.addEventListener("drop", (event) => {
  const file = Array.from(event.dataTransfer.files).find((item) => item.type.startsWith("image/"));
  if (!file) showError("拖放的内容中没有可识别的图片。");
  else setImage(file);
});

preset.addEventListener("change", () => {
  const values = presetValues[preset.value];
  if (values) {
    document.querySelector(`input[name="resolution"][value="${values.resolution}"]`).checked = true;
    document.getElementById("max-new-tokens").value = values.tokens;
  }
  saveSettings();
});
form.addEventListener("input", (event) => {
  if (["dtype", "resolution", "max_new_tokens", "temperature"].includes(event.target.name)) {
    preset.value = "custom";
    queueSettingsSave();
  }
  if (event.target === fileInput) fileInput.setCustomValidity("");
});
form.addEventListener("change", (event) => {
  if (["dtype", "resolution", "max_new_tokens", "temperature"].includes(event.target.name)) {
    saveSettings();
  }
});
temperature.addEventListener("input", () => {
  temperatureValue.value = Number(temperature.value).toFixed(2);
});

async function responseJson(response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((item) => item.msg).join("；")
      : data.detail;
    throw new Error(detail || `请求失败（HTTP ${response.status}）`);
  }
  return data;
}

function requestCancellation(jobId) {
  const job = historyJobs.get(jobId);
  if (!job || !["queued", "running"].includes(job.status) || job.cancel_requested) return;
  pendingCancelJobId = jobId;
  const behavior = job.status === "queued" ? "排队任务会立即取消。" : "生成会在当前计算步骤结束后停止。";
  cancelDialogDescription.textContent = `任务 #${job.id.slice(0, 8)}（${job.filename}）。${behavior} 输入图片和历史记录会保留。`;
  cancelDialog.returnValue = "";
  cancelDialog.showModal();
}

async function cancelJobNow(jobId) {
  const previous = historyJobs.get(jobId);
  if (!previous || !["queued", "running"].includes(previous.status)) return;
  updateHistory({
    ...previous,
    cancel_requested: true,
    stage: previous.status === "running" ? "cancelling" : previous.stage,
  });
  try {
    const response = await fetch(`/api/jobs/${jobId}/cancel`, { method: "POST" });
    const job = await responseJson(response);
    updateHistory(job);
    statusMessage.textContent = job.status === "cancelled"
      ? `任务 #${jobId.slice(0, 8)} 已取消。`
      : `任务 #${jobId.slice(0, 8)} 正在取消。`;
  } catch (error) {
    updateHistory(previous);
    showError(`取消任务失败：${error.message}`);
  }
}

cancelDialog.addEventListener("close", async () => {
  const confirmed = cancelDialog.returnValue === "confirm";
  const jobId = pendingCancelJobId;
  pendingCancelJobId = null;
  cancelDialog.returnValue = "";
  if (confirmed && jobId) await cancelJobNow(jobId);
});

cancelActiveButton.addEventListener("click", () => {
  if (displayedActiveJobId) requestCancellation(displayedActiveJobId);
});

async function retryJob(jobId, item) {
  const button = historyField(item, "retry");
  const originalLabel = button.getAttribute("aria-label") || "重试";
  if (button.getAttribute("aria-disabled") === "true") return;
  button.setAttribute("aria-disabled", "true");
  button.setAttribute("aria-label", "重试中…");
  button.textContent = "重试中…";
  try {
    const response = await fetch(`/api/jobs/${jobId}/retry`, { method: "POST" });
    const job = await responseJson(response);
    updateHistory(job);
    statusMessage.textContent = `已沿用原图和原参数创建任务 #${job.id.slice(0, 8)}。`;
    watchJob(job.id, false);
  } catch (error) {
    showError(`重试任务失败：${error.message}`);
  } finally {
    button.removeAttribute("aria-disabled");
    button.textContent = "重试";
    button.setAttribute("aria-label", originalLabel);
    const original = historyJobs.get(jobId);
    if (original && item.classList.contains("history-item")) updateHistoryCard(item, original);
  }
}

function updateJob(job) {
  jobStage.textContent = stageLabels[job.stage] || "正在处理";
  const tokenText = job.tokens ? ` · ${job.tokens.toLocaleString()} tokens` : "";
  jobMetrics.textContent = `${Math.round(job.elapsed || 0)} 秒${tokenText}`;
}

function syncActiveJobPanel() {
  const active = Array.from(historyJobs.values())
    .filter((job) => job.status === "queued" || job.status === "running")
    .sort((a, b) => b.created_at - a.created_at);
  const current = active.find((job) => job.id === displayedActiveJobId) || active[0];
  if (current) {
    displayedActiveJobId = current.id;
    jobPanel.hidden = false;
    updateJob(current);
  } else {
    displayedActiveJobId = null;
    if (!formSubmitting) jobPanel.hidden = true;
  }
  cancelActiveButton.hidden = !current;
  cancelActiveButton.disabled = !current || Boolean(current.cancel_requested);
  cancelActiveButton.textContent = current?.cancel_requested ? "正在取消…" : "取消当前任务";
  submitButton.disabled = formSubmitting;
  submitButton.textContent = formSubmitting ? "正在提交…" : "生成 SVG";
}

function historyField(item, name) {
  return item.querySelector(`[data-field="${name}"]`);
}

function createHistoryCard(job) {
  const item = historyTemplate.content.firstElementChild.cloneNode(true);
  item.id = `history-${job.id}`;
  item.dataset.jobId = job.id;
  const extra = item.querySelector(".history-extra");
  extra.id = `history-extra-${job.id}`;
  const toggle = historyField(item, "toggle");
  toggle.setAttribute("aria-controls", extra.id);
  toggle.addEventListener("click", () => {
    const card = item.querySelector(".history-card");
    card.dataset.collapsed = card.dataset.collapsed === "true" ? "false" : "true";
    updateHistoryCard(item, historyJobs.get(job.id));
  });
  const input = historyField(item, "input");
  input.src = `/api/jobs/${job.id}/input`;
  input.alt = `任务 ${job.id.slice(0, 8)} 的输入图片`;
  historyField(item, "input-download").href = `/api/jobs/${job.id}/input/download`;
  historyField(item, "cancel").addEventListener("click", () => requestCancellation(job.id));
  historyField(item, "retry").addEventListener("click", () => retryJob(job.id, item));
  return item;
}

function updateHistoryCard(item, job) {
  const result = job.result;
  const params = job.params || {};
  const field = (name) => historyField(item, name);
  const card = item.querySelector(".history-card");
  const compactable = job.status === "failed" || job.status === "cancelled";
  if (compactable && card.dataset.compactable !== "true") card.dataset.collapsed = "true";
  if (!compactable) card.dataset.collapsed = "false";
  card.dataset.compactable = String(compactable);
  const collapsed = compactable && card.dataset.collapsed === "true";
  field("toggle").hidden = !compactable;
  field("toggle").textContent = collapsed ? "展开" : "收起";
  field("toggle").setAttribute("aria-expanded", String(!collapsed));
  const shortId = job.id.slice(0, 8);
  const filename = job.filename || "未命名图片";
  field("toggle").setAttribute(
    "aria-label",
    `${collapsed ? "展开" : "收起"}任务详情：${filename}，任务 ${shortId}`,
  );
  field("id").textContent = `任务 #${shortId}${job.retry_of ? ` · 重试自 #${job.retry_of.slice(0, 8)}` : ""}`;
  field("filename").textContent = filename;
  field("status").textContent = job.cancel_requested && job.status === "running"
    ? "取消中"
    : statusLabels[job.status] || job.status;
  field("status").dataset.status = job.status;

  const executedAt = job.started_at || job.created_at;
  const time = field("executed-at");
  time.textContent = formatTimestamp(executedAt);
  time.title = job.started_at ? "实际开始执行时间" : "任务提交时间";
  if (Number.isFinite(executedAt)) time.dateTime = new Date(executedAt * 1000).toISOString();
  else time.removeAttribute("datetime");

  const durationText = job.status === "queued" ? "—" : formatDuration(Number(job.duration ?? job.elapsed));
  field("duration").textContent = durationText;
  field("compact-duration").textContent = durationText;
  field("params").textContent = params.dtype
    ? `${params.dtype.toUpperCase()} · ${params.resolution}px · 温度 ${params.temperature} · 上限 ${Number(params.max_new_tokens).toLocaleString()} tokens`
    : "参数不可用";
  const tokens = result?.tokens ?? job.tokens ?? 0;
  field("tokens").textContent = tokens ? tokens.toLocaleString() : "—";
  field("speed").textContent = Number.isFinite(result?.tokens_per_second)
    ? `${result.tokens_per_second.toFixed(2)} tok/s`
    : "—";
  field("memory").textContent = Number.isFinite(result?.peak_reserved_gib)
    ? `${result.peak_reserved_gib.toFixed(2)} GiB`
    : "—";

  if (job.status === "running") {
    const tokenProgress = job.tokens ? ` · 已生成 ${job.tokens.toLocaleString()} tokens` : "";
    field("stage").textContent = `${stageLabels[job.stage] || "正在处理"}${tokenProgress}`;
  } else if (job.status === "succeeded") {
    field("stage").textContent = job.finished_at ? `完成于 ${formatTimestamp(job.finished_at)}` : "生成完成";
  } else {
    field("stage").textContent = stageLabels[job.stage] || statusLabels[job.status] || "";
  }
  field("error").textContent = job.error || "";
  field("error").hidden = !job.error;

  const ready = job.status === "succeeded" && Boolean(result);
  const output = field("output");
  const placeholder = field("output-placeholder");
  output.hidden = !ready;
  placeholder.hidden = ready;
  if (ready) {
    if (!item.dataset.outputReady) {
      output.src = `/api/jobs/${job.id}/preview`;
      output.alt = `任务 ${shortId} 生成的 SVG`;
      item.dataset.outputReady = "true";
    }
    field("svg-download").href = `/api/jobs/${job.id}/download`;
    field("svg-view").href = `/api/jobs/${job.id}/preview`;
  } else {
    placeholder.textContent = job.status === "failed"
      ? "未生成 SVG"
      : job.status === "cancelled"
        ? "已取消，未生成完整 SVG"
        : job.status === "running"
          ? "正在生成，请稍候"
          : "等待执行";
  }
  field("svg-download").hidden = !ready;
  field("svg-view").hidden = !ready;
  field("retry").hidden = !["succeeded", "failed", "cancelled"].includes(job.status);
  field("retry").setAttribute("aria-label", `重试任务：${filename}，任务 ${shortId}`);
  const cancel = field("cancel");
  const active = job.status === "queued" || job.status === "running";
  cancel.hidden = !active;
  cancel.disabled = Boolean(job.cancel_requested);
  cancel.textContent = job.cancel_requested ? "正在取消…" : "取消任务";
  cancel.setAttribute(
    "aria-label",
    `${job.cancel_requested ? "正在取消…" : "取消任务"}：${filename}，任务 ${shortId}`,
  );
  field("input-download").setAttribute("aria-label", `下载图片：${filename}，任务 ${shortId}`);
  field("svg-download").setAttribute("aria-label", `下载 SVG：${filename}，任务 ${shortId}`);
  field("svg-view").setAttribute("aria-label", `单独查看 SVG：${filename}，任务 ${shortId}`);
}

function updateHistorySummary() {
  const values = Array.from(historyJobs.values());
  const counts = {
    total: values.length,
    succeeded: values.filter((job) => job.status === "succeeded").length,
    active: values.filter((job) => job.status === "queued" || job.status === "running").length,
    failed: values.filter((job) => job.status === "failed").length,
    cancelled: values.filter((job) => job.status === "cancelled").length,
    tokens: values.reduce((total, job) => total + (job.result?.tokens || 0), 0),
  };
  for (const [name, value] of Object.entries(counts)) {
    document.querySelector(`[data-summary="${name}"]`).textContent = value.toLocaleString();
  }
  emptyHistory.hidden = values.length > 0;
  syncActiveJobPanel();
}

function renderHistory() {
  const ordered = Array.from(historyJobs.values()).sort((a, b) => b.created_at - a.created_at);
  const items = ordered.map((job) => {
    const item = document.getElementById(`history-${job.id}`) || createHistoryCard(job);
    updateHistoryCard(item, job);
    return item;
  });
  const current = Array.from(historyList.children);
  const orderChanged = current.length !== items.length || items.some((item, index) => current[index] !== item);
  if (orderChanged) {
    for (const item of items) historyList.append(item);
  }
}

function updateHistory(job) {
  historyJobs.set(job.id, job);
  renderHistory();
  updateHistorySummary();
}

function reconcileHistory(items) {
  const visibleIds = new Set(items.map((job) => job.id));
  for (const jobId of historyJobs.keys()) {
    if (visibleIds.has(jobId)) continue;
    document.getElementById(`history-${jobId}`)?.remove();
    historyJobs.delete(jobId);
  }
  for (const job of items) historyJobs.set(job.id, job);
  renderHistory();
  updateHistorySummary();
}

function removeFromComparison(jobId) {
  const card = document.getElementById(`result-${jobId}`);
  const nextFocus = card?.nextElementSibling?.querySelector("button, a")
    || card?.previousElementSibling?.querySelector("button, a")
    || document.getElementById("clear-results");
  comparisonExcluded.add(jobId);
  localStorage.setItem(comparisonExcludedKey, JSON.stringify([...comparisonExcluded]));
  card?.remove();
  emptyResults.hidden = results.children.length > 0;
  nextFocus.focus({ preventScroll: true });
  statusMessage.textContent = `结果 #${jobId.slice(0, 8)} 已移出对比；历史任务和文件仍保留。`;
}

function addResult(job) {
  if (comparisonExcluded.has(job.id)) return;
  if (job.created_at <= comparisonClearedAt) return;
  if (!job.result || document.getElementById(`result-${job.id}`)) return;
  const card = resultTemplate.content.firstElementChild.cloneNode(true);
  card.id = `result-${job.id}`;
  const result = job.result;
  const title = `${result.dtype.toUpperCase()} · ${result.resolution}px · T ${result.temperature}`;
  const field = (name) => card.querySelector(`[data-field="${name}"]`);
  field("title").textContent = title;
  field("id").textContent = `#${job.id.slice(0, 8)}`;
  field("svg").src = `/api/jobs/${job.id}/preview`;
  field("svg").alt = `生成的 SVG：${title}`;
  field("params").textContent = `${job.filename} · 上限 ${result.max_new_tokens.toLocaleString()} tokens`;
  field("tokens").textContent = `${result.tokens.toLocaleString()} tokens`;
  field("seconds").textContent = `${result.seconds.toFixed(1)} 秒`;
  field("speed").textContent = `${result.tokens_per_second.toFixed(1)} tok/s`;
  field("memory").textContent = `${result.peak_reserved_gib.toFixed(2)} GiB`;
  field("download").href = `/api/jobs/${job.id}/download`;
  field("download").setAttribute("aria-label", `下载 SVG：${title}，任务 ${job.id.slice(0, 8)}`);
  field("view-svg").href = `/api/jobs/${job.id}/preview`;
  field("view-svg").setAttribute("aria-label", `单独查看 SVG：${title}，任务 #${job.id.slice(0, 8)}`);
  field("retry").setAttribute("aria-label", `重试任务：${title}，任务 #${job.id.slice(0, 8)}`);
  field("retry").addEventListener("click", () => retryJob(job.id, card));
  field("source").href = `/api/jobs/${job.id}/input`;
  field("source").setAttribute("aria-label", `查看原图：${job.filename}`);
  field("remove").setAttribute("aria-label", `移出对比：${title}，任务 #${job.id.slice(0, 8)}`);
  field("remove").addEventListener("click", () => removeFromComparison(job.id));
  results.prepend(card);
  emptyResults.hidden = true;
}

async function watchJob(jobId, announce = true) {
  if (watchingJobs.has(jobId)) return;
  watchingJobs.add(jobId);
  try {
    while (true) {
      const response = await fetch(`/api/jobs/${jobId}`, { cache: "no-store" });
      const job = await responseJson(response);
      updateHistory(job);
      if (job.status === "succeeded") {
        addResult(job);
        if (announce) {
          statusMessage.textContent = `生成完成，共 ${job.result.tokens.toLocaleString()} tokens。结果已加入对比。`;
        }
        return;
      }
      if (job.status === "cancelled") {
        if (announce) statusMessage.textContent = `任务 #${job.id.slice(0, 8)} 已取消。`;
        return;
      }
      if (job.status === "failed") {
        if (announce) throw new Error(job.error || "生成失败");
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
  } catch (error) {
    if (announce) throw error;
  } finally {
    watchingJobs.delete(jobId);
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();
  if (!form.checkValidity()) {
    form.reportValidity();
    return;
  }
  const file = selectedFile || fileInput.files[0];
  if (!file) {
    fileInput.setCustomValidity("请选择或粘贴一张图片。");
    form.reportValidity();
    return;
  }
  await saveSettings();
  formSubmitting = true;
  submitButton.disabled = true;
  submitButton.textContent = "正在提交…";
  jobPanel.hidden = false;
  jobStage.textContent = "正在上传图片";
  jobMetrics.textContent = "";
  statusMessage.textContent = "";
  try {
    const data = new FormData(form);
    data.set("image", file, file.name || "pasted.png");
    const response = await fetch("/api/jobs", { method: "POST", body: data });
    const job = await responseJson(response);
    updateHistory(job);
    statusMessage.textContent = `任务 #${job.id.slice(0, 8)} 已加入队列，可以继续提交新图片。`;
    watchJob(job.id).catch((error) => {
      showError(error.message);
      statusMessage.textContent = `任务 #${job.id.slice(0, 8)} 未完成。`;
    });
  } catch (error) {
    showError(error.message);
    statusMessage.textContent = "本次生成未完成。";
  } finally {
    formSubmitting = false;
    syncActiveJobPanel();
  }
});

document.getElementById("clear-results").addEventListener("click", () => {
  const newestTask = Math.max(0, ...Array.from(historyJobs.values(), (job) => job.created_at));
  comparisonClearedAt = Math.max(Date.now() / 1000, newestTask);
  localStorage.setItem(comparisonClearedKey, String(comparisonClearedAt));
  comparisonExcluded.clear();
  localStorage.removeItem(comparisonExcludedKey);
  results.replaceChildren();
  emptyResults.hidden = false;
  statusMessage.textContent = "对比列表已清空，刷新后也不会恢复；历史任务和文件仍保留。";
});

async function loadHealth() {
  try {
    const response = await fetch("/api/health", { cache: "no-store" });
    const health = await responseJson(response);
    const loaded = health.loaded_dtype ? ` · ${health.loaded_dtype.toUpperCase()} 已加载` : "";
    document.getElementById("gpu-status").textContent = `${health.gpu} · 可用 ${health.free_gib}/${health.total_gib} GiB${loaded}`;
  } catch (error) {
    document.getElementById("gpu-status").textContent = `服务状态不可用：${error.message}`;
  }
}

async function loadHistory(announce = false) {
  try {
    const response = await fetch("/api/jobs", { cache: "no-store" });
    const history = await responseJson(response);
    reconcileHistory(history);
    const chronological = [...history].sort((a, b) => a.created_at - b.created_at);
    for (const job of chronological) {
      if (job.status === "succeeded") addResult(job);
    }
    for (const job of history) {
      if (job.status === "queued" || job.status === "running") watchJob(job.id, false);
    }
    if (announce) statusMessage.textContent = `历史已刷新，共 ${history.length} 个任务。`;
  } catch (error) {
    showError(`无法读取历史结果：${error.message}`);
  }
}

document.getElementById("refresh-history").addEventListener("click", () => loadHistory(true));

loadSettings();
loadHealth();
loadHistory();
setInterval(() => {
  if (!document.hidden) loadHistory(false);
}, 5000);
