const elements = {
  alerts: document.getElementById("alerts-list"),
  cameraChip: document.getElementById("camera-chip"),
  cameraRetry: document.getElementById("camera-retry"),
  cameraSource: document.getElementById("camera-source"),
  clock: document.getElementById("clock"),
  conversationCount: document.getElementById("conversation-count"),
  conversationForm: document.getElementById("conversation-form"),
  conversationHistory: document.getElementById("conversation-history"),
  conversationInput: document.getElementById("conversation-input"),
  conversationState: document.getElementById("conversation-state"),
  date: document.getElementById("date"),
  expression: document.getElementById("expression-value"),
  faceActivity: document.getElementById("face-activity"),
  faceCount: document.getElementById("face-count"),
  faceDetail: document.getElementById("face-detail"),
  facePresence: document.getElementById("face-presence"),
  gesture: document.getElementById("gesture-value"),
  greeting: document.getElementById("greeting"),
  interactionLabel: document.getElementById("interaction-label"),
  liveTranscript: document.getElementById("live-transcript"),
  mascotSpeech: document.getElementById("mascot-speech"),
  mascotStage: document.getElementById("mascot-stage"),
  micChip: document.getElementById("mic-chip"),
  micToggle: document.getElementById("mic-toggle"),
  marketGrid: document.getElementById("market-grid"),
  marketsStatus: document.getElementById("markets-status"),
  marketsUpdatedAt: document.getElementById("markets-updated-at"),
  newsStatus: document.getElementById("news-status"),
  newsTrack: document.getElementById("news-track"),
  pendingAction: document.getElementById("pending-action"),
  pendingActionText: document.getElementById("pending-action-text"),
  pendingCancel: document.getElementById("pending-cancel"),
  pendingConfirm: document.getElementById("pending-confirm"),
  privacyDescription: document.getElementById("privacy-description"),
  privacyToggle: document.getElementById("privacy-toggle"),
  quickTaskForm: document.getElementById("quick-task-form"),
  quickTaskInput: document.getElementById("quick-task-input"),
  speakerToggle: document.getElementById("speaker-toggle"),
  statusError: document.getElementById("status-error"),
  taskCounter: document.getElementById("task-counter"),
  taskList: document.getElementById("task-list"),
  weatherGrid: document.getElementById("weather-grid"),
  weatherModuleStatus: document.getElementById("weather-module-status"),
  weatherStatus: document.getElementById("weather-status"),
  weatherUpdatedAt: document.getElementById("weather-updated-at")
};

const FRAME_INTERVAL_MS = 700;
const MAX_FRAME_WIDTH = 520;
const MARKET_REFRESH_MS = 60_000;
const NEWS_REFRESH_MS = 4 * 60_000;
const SENSOR_TONES = ["is-online", "is-pending", "is-off", "is-error"];
const WEATHER_REFRESH_MS = 10 * 60_000;
const INTERACTION_STATES = {
  idle: { label: "待機中", eyebrow: "BEAR IS IDLE" },
  aware: { label: "注意到你", eyebrow: "BEAR NOTICED YOU" },
  greeting: { label: "開心打招呼", eyebrow: "BEAR IS GREETING" },
  acknowledging: { label: "收到互動", eyebrow: "BEAR ACKNOWLEDGES" },
  listening: { label: "正在聆聽", eyebrow: "BEAR IS LISTENING" },
  thinking: { label: "正在思考", eyebrow: "BEAR IS THINKING" },
  speaking: { label: "熊熊回覆中", eyebrow: "BEAR IS SPEAKING" },
  paused: { label: "感測已暫停", eyebrow: "SENSORS PAUSED" }
};

let cameraStream = null;
let cameraStarting = false;
let currentCameraStatus = null;
let currentInteractionState = "idle";
let frameTimer = null;
let lastPushedInteractionState = null;
let microphoneStream = null;
let microphoneAudioContext = null;
let microphoneAnalyser = null;
let microphoneAnimationFrame = null;
let microphoneSourceNode = null;
let pendingAction = null;
let sensorsPaused = false;
let speakingEnabled = false;
let speakingResetTimer = null;
let speechRecognition = null;

function setText(element, value) {
  if (element) {
    element.textContent = value;
  }
}

function setSensorTone(element, tone, text) {
  if (!element) {
    return;
  }
  element.classList.remove(...SENSOR_TONES);
  element.classList.add(tone);
  const label = element.querySelector("span:last-child");
  if (label) {
    label.textContent = text;
  }
}

function clearError() {
  elements.statusError.hidden = true;
  elements.statusError.textContent = "";
}

function showError(message) {
  elements.statusError.hidden = false;
  elements.statusError.textContent = message;
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    cache: "no-store",
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {})
    }
  });
  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await response.json() : null;
  if (!response.ok) {
    const detail = typeof data?.detail === "string" ? data.detail : `請求失敗（${response.status}）`;
    throw new Error(detail);
  }
  return data;
}

function updateClock() {
  const now = new Date();
  const hour = now.getHours();
  const greeting = hour < 12 ? "早安，今天想和熊熊做什麼？" : hour < 18 ? "午安，熊熊陪你整理今天。" : "晚安，熊熊陪你回顧今天。";
  elements.clock.textContent = new Intl.DateTimeFormat("zh-TW", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false
  }).format(now);
  elements.date.textContent = new Intl.DateTimeFormat("zh-TW", {
    weekday: "long",
    year: "numeric",
    month: "long",
    day: "numeric"
  }).format(now);
  elements.greeting.textContent = greeting;
}

function friendlyExpression(value) {
  return { smile: "微笑", neutral: "平靜" }[value] || "--";
}

function friendlyGesture(value) {
  return { nod: "點頭", shake: "搖頭" }[value] || "--";
}

function cameraMessage(status) {
  if (status.camera) {
    return "相機連線中";
  }
  if (status.camera_state === "waiting_for_permission") {
    return "等待相機授權";
  }
  if (status.camera_state === "requesting" || status.camera_state === "ready") {
    return "相機連線中";
  }
  if (status.camera_state === "stopped") {
    return "相機已關閉";
  }
  return "相機未連線";
}

function derivePresenceState(status) {
  if (!status?.face_detected) {
    return "idle";
  }
  if (status.gesture) {
    return "acknowledging";
  }
  if (status.expression === "smile") {
    return "greeting";
  }
  return "aware";
}

function applyInteractionVisuals(state) {
  const resolved = INTERACTION_STATES[state] ? state : "idle";
  const copy = INTERACTION_STATES[resolved];
  currentInteractionState = resolved;
  elements.mascotStage.dataset.state = resolved;
  setText(elements.interactionLabel, copy.eyebrow);
  setText(elements.conversationState, copy.label);
}

async function setInteractionState(state, { synchronise = true } = {}) {
  const resolved = INTERACTION_STATES[state] ? state : "idle";
  applyInteractionVisuals(resolved);
  if (!synchronise || lastPushedInteractionState === resolved) {
    return;
  }

  lastPushedInteractionState = resolved;
  try {
    const status = await requestJson("/api/interaction/state", {
      method: "POST",
      body: JSON.stringify({ state: resolved })
    });
    currentCameraStatus = status;
  } catch (error) {
    // The visual dashboard can still work when a server has camera capture disabled.
    console.debug("Unable to synchronise interaction state:", error.message);
  }
}

function renderAlerts(status) {
  const entries = [];
  if (sensorsPaused) {
    entries.push({ tone: "is-pending", icon: "Ⅱ", text: "感測已暫停；相機與麥克風不會被使用。" });
  } else if (status?.camera) {
    entries.push({ tone: "is-info", icon: "✓", text: "相機正在本機處理即時畫面，沒有保存影像。" });
  } else if (status?.error) {
    entries.push({ tone: "is-error", icon: "!", text: status.error });
  } else {
    entries.push({ tone: "is-pending", icon: "◌", text: "請允許本頁使用相機，開啟即時互動。" });
  }

  if (status?.face_detected) {
    const signal = status.gesture ? friendlyGesture(status.gesture) : friendlyExpression(status.expression);
    entries.push({ tone: "is-info", icon: "●", text: `偵測到 ${status.face_count} 人；目前訊號：${signal}。` });
  } else {
    entries.push({ tone: "is-info", icon: "i", text: "支援微笑、點頭與搖頭；不做身分或情緒判定。" });
  }

  elements.alerts.replaceChildren(...entries.map((entry) => {
    const item = document.createElement("li");
    item.className = `alert-item ${entry.tone}`;
    const icon = document.createElement("span");
    icon.className = "alert-icon";
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = entry.icon;
    const text = document.createElement("span");
    text.textContent = entry.text;
    item.append(icon, text);
    return item;
  }));
}

function renderStatus(status) {
  currentCameraStatus = status;
  const online = Boolean(status?.camera);
  const pending = status?.camera_state === "waiting_for_permission" || status?.camera_state === "requesting" || status?.camera_state === "ready";
  const tone = online ? "is-online" : (pending ? "is-pending" : (status?.error ? "is-error" : "is-off"));
  setSensorTone(elements.cameraChip, tone, cameraMessage(status || {}));

  elements.cameraRetry.hidden = sensorsPaused || online || status?.camera_state === "requesting";
  elements.facePresence.classList.remove(...SENSOR_TONES);
  if (online && status.face_detected) {
    elements.facePresence.classList.add("is-online");
    setText(elements.facePresence, "正在互動");
  } else if (online) {
    elements.facePresence.classList.add("is-pending");
    setText(elements.facePresence, "等待鏡前人");
  } else {
    elements.facePresence.classList.add(tone);
    setText(elements.facePresence, pending ? "等待相機" : "感測暫停");
  }

  setText(elements.faceCount, online ? String(status.face_count || 0) : "--");
  setText(elements.expression, online ? friendlyExpression(status.expression) : "--");
  setText(elements.gesture, online ? friendlyGesture(status.gesture) : "--");
  elements.faceActivity.style.opacity = online ? "1" : "0.2";
  setText(
    elements.faceDetail,
    online && status.face_detected
      ? `偵測到即時互動訊號：${status.gesture ? friendlyGesture(status.gesture) : friendlyExpression(status.expression)}。`
      : "支援微笑、點頭與搖頭的互動訊號，不做身分或情緒判定。"
  );

  if (!sensorsPaused && !microphoneStream && !["thinking", "speaking"].includes(currentInteractionState)) {
    applyInteractionVisuals(status?.interaction_state || derivePresenceState(status));
  }
  if (status?.error && !sensorsPaused) {
    showError(status.error);
  } else if (!status?.error) {
    clearError();
  }
  renderAlerts(status);
}

function renderTasks(tasks) {
  const safeTasks = Array.isArray(tasks) ? tasks : [];
  setText(elements.taskCounter, String(safeTasks.length));
  if (!safeTasks.length) {
    const item = document.createElement("li");
    item.className = "task-empty";
    item.textContent = "還沒有待辦。輸入一件小事，熊熊會先請你確認。";
    elements.taskList.replaceChildren(item);
    return;
  }

  elements.taskList.replaceChildren(...safeTasks.map((task) => {
    const item = document.createElement("li");
    item.className = "task-row";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "task-check";
    button.setAttribute("aria-label", `完成待辦：${task.title}`);
    button.addEventListener("click", () => completeTask(task.id));
    const title = document.createElement("span");
    title.className = "task-title";
    title.textContent = task.title;
    item.append(button, title);
    return item;
  }));
}

function renderConversations(conversations) {
  const rows = Array.isArray(conversations) ? conversations : [];
  setText(elements.conversationCount, String(rows.length));
  if (!rows.length) {
    const item = document.createElement("li");
    item.className = "conversation-empty";
    item.textContent = "尚未有對話。試著和熊熊說聲你好。";
    elements.conversationHistory.replaceChildren(item);
    return;
  }

  elements.conversationHistory.replaceChildren(...rows.map((row) => {
    const isUser = row.role === "user";
    const item = document.createElement("li");
    item.className = `conversation-entry ${isUser ? "is-user" : "is-bear"}`;
    const avatar = document.createElement("span");
    avatar.className = "conversation-avatar";
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = isUser ? "你" : "熊";
    const copy = document.createElement("div");
    copy.className = "conversation-copy";
    const role = document.createElement("span");
    role.className = "conversation-role";
    role.textContent = isUser ? (row.source === "voice" ? "你的語音" : "你的訊息") : "熊熊";
    const text = document.createElement("p");
    text.className = "conversation-text";
    text.textContent = row.content;
    copy.append(role, text);
    item.append(avatar, copy);
    return item;
  }));
}

function renderDashboard(data) {
  if (!data) {
    return;
  }
  renderTasks(data.tasks);
  renderConversations(data.conversations);
  if (data.weather?.label) {
    setText(elements.weatherStatus, data.weather.label);
  }
}

function finiteNumber(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function formatNumber(value, { digits = 2, sign = false } = {}) {
  const number = finiteNumber(value);
  if (number === null) {
    return "--";
  }
  const prefix = sign && number > 0 ? "+" : "";
  return `${prefix}${new Intl.NumberFormat("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits
  }).format(number)}`;
}

function formatWholeNumber(value) {
  const number = finiteNumber(value);
  return number === null ? "--" : new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(number);
}

function formatTaipeiTimestamp(value, fallback = "--") {
  if (!value) {
    return fallback;
  }
  const normalized = typeof value === "string" && /^\d{4}-\d{2}-\d{2}T/.test(value) && !/(Z|[+-]\d{2}:?\d{2})$/.test(value)
    ? `${value}+08:00`
    : value;
  const date = new Date(normalized);
  if (Number.isNaN(date.valueOf())) {
    return fallback;
  }
  return new Intl.DateTimeFormat("zh-TW", {
    timeZone: "Asia/Taipei",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false
  }).format(date);
}

function setDataStatus(element, tone, text) {
  if (!element) {
    return;
  }
  element.className = `data-status ${tone}`;
  element.textContent = text;
}

function setModuleEmpty(container, message) {
  const empty = document.createElement("p");
  empty.className = "data-empty";
  empty.textContent = message;
  container.replaceChildren(empty);
}

function appendText(parent, tagName, className, text) {
  const element = document.createElement(tagName);
  element.className = className;
  element.textContent = text;
  parent.append(element);
  return element;
}

function marketPresentation(market) {
  if (market?.status !== "ok") {
    return { tone: "is-error", label: "資料暫時無法取得" };
  }
  if (market.is_stale) {
    return { tone: "is-stale", label: "資料更新延遲" };
  }
  if (!market.is_current_trading_day || market.data_type === "daily") {
    return { tone: "is-closed", label: "最近交易日" };
  }
  if (market.market_status === "open") {
    return { tone: "is-open", label: "最新行情" };
  }
  if (market.market_status === "closed") {
    return { tone: "is-closed", label: "已收盤" };
  }
  return { tone: "is-neutral", label: "最新可取得資料" };
}

function renderMarkets(payload) {
  const markets = Array.isArray(payload?.markets) ? payload.markets : [];
  const overallStatus = payload?.is_stale
    ? { tone: "is-stale", label: "資料更新延遲" }
    : payload?.status === "unavailable"
      ? { tone: "is-error", label: "暫時無法取得" }
      : { tone: "is-ready", label: "最新可取得資料" };
  setDataStatus(elements.marketsStatus, overallStatus.tone, overallStatus.label);
  setText(
    elements.marketsUpdatedAt,
    payload?.updated_at ? `伺服器更新 ${formatTaipeiTimestamp(payload.updated_at)}` : "等待市場資料"
  );
  if (!markets.length) {
    setModuleEmpty(elements.marketGrid, payload?.error || "市場資料暫時無法取得。");
    return;
  }

  elements.marketGrid.replaceChildren(...markets.map((market) => {
    const card = document.createElement("article");
    card.className = `market-card${market.status !== "ok" ? " is-unavailable" : ""}`;
    const header = document.createElement("div");
    appendText(header, "div", "market-name", market.name || market.symbol || "市場");
    appendText(header, "div", "market-symbol", market.contract ? `${market.symbol} · ${market.contract}` : (market.symbol || "--"));
    card.append(header);

    appendText(card, "div", "market-price", formatNumber(market.price));
    const change = finiteNumber(market.change);
    const direction = change === null || change === 0 ? "is-flat" : change > 0 ? "is-up" : "is-down";
    const arrow = direction === "is-up" ? "▲" : direction === "is-down" ? "▼" : "•";
    const changeRow = document.createElement("div");
    changeRow.className = `market-change ${direction}`;
    appendText(changeRow, "span", "market-change-points", `${arrow} ${formatNumber(Math.abs(change ?? 0))}`);
    appendText(changeRow, "span", "market-change-percent", formatNumber(market.change_percent, { sign: true }) === "--" ? "--" : `${formatNumber(market.change_percent, { sign: true })}%`);
    card.append(changeRow);

    const range = document.createElement("div");
    range.className = "market-range";
    appendText(range, "span", "market-high", `H ${formatNumber(market.high)}`);
    appendText(range, "span", "market-low", `L ${formatNumber(market.low)}`);
    card.append(range);

    const footer = document.createElement("div");
    footer.className = "market-footer";
    const displayTime = market.is_current_trading_day && market.data_timestamp
      ? `行情時間 ${formatTaipeiTimestamp(market.data_timestamp)}`
      : market.trading_date ? `最近交易日 ${market.trading_date}` : "行情時間 --";
    appendText(footer, "span", "market-time", displayTime);
    const state = marketPresentation(market);
    appendText(footer, "span", `market-source ${state.tone}`, `${state.label} · ${market.source || "資料來源未提供"}`);
    card.append(footer);
    return card;
  }));
}

function renderWeather(payload) {
  const cities = Array.isArray(payload?.cities) ? payload.cities : [];
  const state = payload?.is_stale
    ? { tone: "is-stale", label: "資料更新延遲" }
    : payload?.status === "unavailable"
      ? { tone: "is-error", label: "暫時無法取得" }
      : { tone: "is-ready", label: "最新天氣" };
  setDataStatus(elements.weatherModuleStatus, state.tone, state.label);
  setText(
    elements.weatherUpdatedAt,
    payload?.updated_at ? `更新 ${formatTaipeiTimestamp(payload.updated_at)}` : "等待天氣資料"
  );
  if (!cities.length) {
    setModuleEmpty(elements.weatherGrid, payload?.message || "天氣資料暫時無法取得。");
    return;
  }

  const firstCity = cities[0];
  setText(
    elements.weatherStatus,
    `${firstCity.weather_icon || "🌤️"} ${firstCity.city || "台北市"} ${formatNumber(firstCity.temperature, { digits: 0 })}°C · ${firstCity.weather_text || "天氣"}`
  );
  elements.weatherGrid.replaceChildren(...cities.map((city) => {
    const card = document.createElement("article");
    card.className = "weather-card";
    const top = document.createElement("div");
    top.className = "weather-card-top";
    appendText(top, "span", "weather-city", city.city || "--");
    appendText(top, "span", "weather-condition", `${city.weather_icon || "🌤️"} ${city.weather_text || "天氣"}`);
    card.append(top);
    appendText(card, "div", "weather-temperature", `${formatNumber(city.temperature, { digits: 0 })}°C`);
    appendText(card, "div", "weather-detail", `體感 ${formatNumber(city.apparent_temperature, { digits: 0 })}°C · 💧 濕度 ${formatWholeNumber(city.humidity)}%`);
    const metrics = document.createElement("div");
    metrics.className = "weather-metrics";
    appendText(metrics, "span", "weather-high", `最高 ${formatNumber(city.temp_max, { digits: 0 })}°`);
    appendText(metrics, "span", "weather-low", `最低 ${formatNumber(city.temp_min, { digits: 0 })}°`);
    appendText(metrics, "span", "weather-rain", `降雨 ${formatWholeNumber(city.rain_probability)}%`);
    card.append(metrics);
    appendText(card, "div", "weather-updated", city.data_timestamp ? `觀測 ${formatTaipeiTimestamp(city.data_timestamp)}` : "觀測時間 --");
    return card;
  }));
}

function safeExternalUrl(value) {
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

function renderNews(payload) {
  const rows = Array.isArray(payload?.news) ? payload.news : [];
  const state = payload?.is_stale
    ? { tone: "is-stale", label: "更新延遲" }
    : payload?.status === "unavailable"
      ? { tone: "is-error", label: "暫時無法取得" }
      : { tone: "is-ready", label: "中央社最新" };
  setDataStatus(elements.newsStatus, state.tone, state.label);
  if (!rows.length) {
    const placeholder = document.createElement("span");
    placeholder.className = "news-placeholder";
    placeholder.textContent = payload?.message || "新聞資料暫時無法取得。";
    elements.newsTrack.replaceChildren(placeholder);
    return;
  }

  const group = document.createElement("div");
  group.className = "news-group";
  rows.forEach((row) => {
    const href = safeExternalUrl(row.link);
    if (!href) {
      return;
    }
    const link = document.createElement("a");
    link.className = "news-link";
    link.href = href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = row.title || "中央社新聞";
    group.append(link);
  });
  if (!group.childElementCount) {
    setModuleEmpty(elements.newsTrack, "新聞資料暫時無法取得。");
    return;
  }
  const duplicate = group.cloneNode(true);
  duplicate.setAttribute("aria-hidden", "true");
  elements.newsTrack.replaceChildren(group, duplicate);
}

async function loadMarkets() {
  try {
    renderMarkets(await requestJson("/api/markets"));
  } catch (error) {
    console.warn("Unable to load markets:", error);
    renderMarkets({ status: "unavailable", error: "市場資料暫時無法取得。" });
  }
}

async function loadWeather() {
  try {
    renderWeather(await requestJson("/api/weather"));
  } catch (error) {
    console.warn("Unable to load weather:", error);
    renderWeather({ status: "unavailable", message: "天氣資料暫時無法取得。" });
  }
}

async function loadNews() {
  try {
    renderNews(await requestJson("/api/news"));
  } catch (error) {
    console.warn("Unable to load news:", error);
    renderNews({ status: "unavailable", message: "新聞資料暫時無法取得。" });
  }
}

function showPendingAction(action) {
  pendingAction = action || null;
  if (!pendingAction) {
    elements.pendingAction.hidden = true;
    elements.pendingActionText.textContent = "";
    return;
  }
  elements.pendingAction.hidden = false;
  elements.pendingActionText.textContent = `要將「${pendingAction.title}」加入本機待辦嗎？`;
}

function setMicrophoneUi(active, voiceActive = false) {
  elements.micToggle.setAttribute("aria-pressed", String(active));
  setSensorTone(
    elements.micChip,
    active ? "is-online" : "is-off",
    active ? (voiceActive ? "偵測到說話" : "麥克風聆聽中") : "麥克風關閉"
  );
}

function describeCameraError(error) {
  if (error?.name === "NotAllowedError") {
    return "相機權限被拒絕。請在網址列左側允許 127.0.0.1 使用相機，再按「重新開啟相機」。";
  }
  if (error?.name === "NotFoundError") {
    return "找不到可用的相機。請確認 Google Meet 中可使用的那顆相機仍已啟用。";
  }
  if (error?.name === "NotReadableError") {
    return "相機目前被其他程式獨占。請先關閉 Meet、Teams 或 Windows 相機後再試。";
  }
  return `無法開啟瀏覽器相機：${error?.message || "未知錯誤"}`;
}

async function sendBrowserState(state, details = {}) {
  return requestJson("/api/camera/browser-status", {
    method: "POST",
    body: JSON.stringify({ state, ...details })
  });
}

function canvasToJpeg(canvas) {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) {
        resolve(blob);
      } else {
        reject(new Error("無法轉換相機畫面。"));
      }
    }, "image/jpeg", 0.8);
  });
}

function scheduleFrameUpload(delay = FRAME_INTERVAL_MS) {
  window.clearTimeout(frameTimer);
  if (!sensorsPaused && cameraStream) {
    frameTimer = window.setTimeout(uploadCameraFrame, delay);
  }
}

async function uploadCameraFrame() {
  if (sensorsPaused || !cameraStream || elements.cameraSource.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) {
    scheduleFrameUpload();
    return;
  }
  try {
    const sourceWidth = elements.cameraSource.videoWidth;
    const sourceHeight = elements.cameraSource.videoHeight;
    if (!sourceWidth || !sourceHeight) {
      scheduleFrameUpload();
      return;
    }
    const scale = Math.min(1, MAX_FRAME_WIDTH / sourceWidth);
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(sourceWidth * scale);
    canvas.height = Math.round(sourceHeight * scale);
    const context = canvas.getContext("2d", { alpha: false });
    context.drawImage(elements.cameraSource, 0, 0, canvas.width, canvas.height);
    const jpeg = await canvasToJpeg(canvas);
    const response = await fetch("/api/camera/frame", {
      method: "POST",
      headers: { "Content-Type": "image/jpeg" },
      body: jpeg
    });
    if (!response.ok) {
      throw new Error(`相機影像服務回傳 ${response.status}`);
    }
    renderStatus(await response.json());
  } catch (error) {
    console.warn("Unable to send camera frame:", error);
    showError(`相機畫面暫時無法傳送：${error.message}`);
  } finally {
    scheduleFrameUpload();
  }
}

function stopBrowserCamera() {
  window.clearTimeout(frameTimer);
  frameTimer = null;
  if (cameraStream) {
    cameraStream.getTracks().forEach((track) => track.stop());
    cameraStream = null;
  }
  elements.cameraSource.srcObject = null;
}

async function startBrowserCamera() {
  if (sensorsPaused || cameraStarting || cameraStream) {
    return;
  }
  if (!navigator.mediaDevices?.getUserMedia) {
    showError("這個瀏覽器不支援 getUserMedia，無法從網頁使用相機。");
    return;
  }

  cameraStarting = true;
  elements.cameraRetry.hidden = true;
  try {
    renderStatus(await sendBrowserState("requesting"));
    cameraStream = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: {
        facingMode: "user",
        width: { ideal: 640 },
        height: { ideal: 480 }
      }
    });
    elements.cameraSource.srcObject = cameraStream;
    await elements.cameraSource.play();
    const track = cameraStream.getVideoTracks()[0];
    renderStatus(await sendBrowserState("ready", { device_label: track?.label || null }));
    clearError();
    scheduleFrameUpload(120);
  } catch (error) {
    stopBrowserCamera();
    const message = describeCameraError(error);
    console.warn(message, error);
    try {
      renderStatus(await sendBrowserState("error", { error: message }));
    } catch (reportError) {
      console.warn("Unable to report camera error:", reportError);
      showError(message);
    }
    elements.cameraRetry.hidden = false;
  } finally {
    cameraStarting = false;
  }
}

async function fetchStatus() {
  try {
    const status = await requestJson("/api/status");
    renderStatus(status);
  } catch (error) {
    console.warn("Unable to load status:", error);
    setSensorTone(elements.cameraChip, "is-error", "服務未連線");
    showError("無法連線到魔鏡後端。請確認 http://127.0.0.1:8000 正在執行。");
  }
}

async function fetchDashboard() {
  try {
    renderDashboard(await requestJson("/api/dashboard"));
  } catch (error) {
    console.warn("Unable to load dashboard:", error);
    showError("無法讀取本機儀表板資料。請重新整理頁面後再試。");
  }
}

function presenceStateAfterReply() {
  if (sensorsPaused) {
    return "paused";
  }
  return derivePresenceState(currentCameraStatus);
}

function speakReply(text) {
  if (!speakingEnabled || !window.speechSynthesis) {
    return;
  }
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = "zh-TW";
  utterance.rate = 1.02;
  utterance.pitch = 1.08;
  utterance.onend = () => setInteractionState(presenceStateAfterReply());
  utterance.onerror = () => setInteractionState(presenceStateAfterReply());
  window.speechSynthesis.speak(utterance);
}

function showBearReply(text) {
  setText(elements.mascotSpeech, text);
  setInteractionState("speaking");
  speakReply(text);
  window.clearTimeout(speakingResetTimer);
  if (!speakingEnabled || !window.speechSynthesis) {
    speakingResetTimer = window.setTimeout(() => setInteractionState(presenceStateAfterReply()), 1600);
  }
}

async function sendConversation(rawText, source = "text") {
  const text = rawText.trim();
  if (!text) {
    return;
  }
  elements.conversationInput.value = "";
  setText(elements.liveTranscript, source === "voice" ? `已辨識：「${text}」` : "熊熊正在思考你的訊息…");
  await setInteractionState("thinking");
  try {
    const result = await requestJson("/api/conversation/message", {
      method: "POST",
      body: JSON.stringify({ text, source })
    });
    renderDashboard(result);
    showPendingAction(result.pending_action);
    showBearReply(result.reply);
    setText(elements.liveTranscript, source === "voice" ? "語音已轉為文字並完成處理。" : "可以繼續輸入，或按麥克風和熊熊說話。"
    );
    clearError();
  } catch (error) {
    console.warn("Unable to send conversation:", error);
    showError(`熊熊暫時無法回覆：${error.message}`);
    setInteractionState(presenceStateAfterReply());
  }
}

async function confirmPendingAction(confirmed) {
  if (!pendingAction) {
    return;
  }
  const action = pendingAction;
  elements.pendingConfirm.disabled = true;
  elements.pendingCancel.disabled = true;
  try {
    const result = await requestJson("/api/conversation/confirm", {
      method: "POST",
      body: JSON.stringify({ action_id: action.action_id, confirmed })
    });
    showPendingAction(null);
    renderDashboard(result);
    showBearReply(result.reply);
    setText(elements.liveTranscript, confirmed ? "待辦已寫入本機資料庫。" : "這項動作沒有執行。"
    );
  } catch (error) {
    console.warn("Unable to confirm pending action:", error);
    showError(`無法完成確認：${error.message}`);
  } finally {
    elements.pendingConfirm.disabled = false;
    elements.pendingCancel.disabled = false;
  }
}

async function completeTask(taskId) {
  if (!Number.isInteger(taskId) || taskId <= 0) {
    return;
  }
  try {
    const result = await requestJson(`/api/tasks/${taskId}/complete`, { method: "POST" });
    renderDashboard(result);
    showBearReply(result.reply);
    setText(elements.liveTranscript, "完成紀錄已保存在本機。"
    );
  } catch (error) {
    console.warn("Unable to complete task:", error);
    showError(`無法完成待辦：${error.message}`);
  }
}

function stopVoiceActivityMonitor() {
  if (microphoneAnimationFrame) {
    window.cancelAnimationFrame(microphoneAnimationFrame);
    microphoneAnimationFrame = null;
  }
  if (microphoneSourceNode) {
    microphoneSourceNode.disconnect();
    microphoneSourceNode = null;
  }
  if (microphoneAnalyser) {
    microphoneAnalyser.disconnect();
    microphoneAnalyser = null;
  }
  if (microphoneAudioContext) {
    microphoneAudioContext.close().catch(() => undefined);
    microphoneAudioContext = null;
  }
}

function beginVoiceActivityMonitor(stream) {
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass) {
    return;
  }
  microphoneAudioContext = new AudioContextClass();
  microphoneAnalyser = microphoneAudioContext.createAnalyser();
  microphoneAnalyser.fftSize = 512;
  microphoneSourceNode = microphoneAudioContext.createMediaStreamSource(stream);
  microphoneSourceNode.connect(microphoneAnalyser);
  const samples = new Uint8Array(microphoneAnalyser.fftSize);
  const sampleVoice = () => {
    if (!microphoneStream || !microphoneAnalyser) {
      return;
    }
    microphoneAnalyser.getByteTimeDomainData(samples);
    let energy = 0;
    for (const sample of samples) {
      const normalized = (sample - 128) / 128;
      energy += normalized * normalized;
    }
    const voiceActive = Math.sqrt(energy / samples.length) > 0.028;
    setMicrophoneUi(true, voiceActive);
    microphoneAnimationFrame = window.requestAnimationFrame(sampleVoice);
  };
  sampleVoice();
}

function stopVoiceInput({ keepTranscript = false } = {}) {
  const recognition = speechRecognition;
  speechRecognition = null;
  if (recognition) {
    try {
      recognition.stop();
    } catch {
      // Recognition may already have ended.
    }
  }
  stopVoiceActivityMonitor();
  if (microphoneStream) {
    microphoneStream.getTracks().forEach((track) => track.stop());
    microphoneStream = null;
  }
  setMicrophoneUi(false);
  if (!keepTranscript) {
    setText(elements.liveTranscript, "按下麥克風後，會在這裡顯示即時文字。");
  }
  if (currentInteractionState === "listening") {
    setInteractionState(presenceStateAfterReply());
  }
}

function describeMicrophoneError(error) {
  if (error?.name === "NotAllowedError") {
    return "麥克風權限被拒絕。請在網址列允許本頁使用麥克風後再試。";
  }
  if (error?.name === "NotFoundError") {
    return "找不到可用的麥克風。請檢查 Windows 的輸入裝置。";
  }
  return `無法啟動麥克風：${error?.message || "未知錯誤"}`;
}

async function startVoiceInput() {
  if (sensorsPaused) {
    showError("感測已暫停。請先按右上角的「恢復感測」，再開啟麥克風。");
    return;
  }
  if (microphoneStream) {
    stopVoiceInput();
    return;
  }
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    showError("目前瀏覽器不支援網頁語音辨識。請使用 Chrome，或改用文字輸入。"
    );
    return;
  }
  if (!navigator.mediaDevices?.getUserMedia) {
    showError("這個瀏覽器不支援麥克風存取。請改用文字輸入。"
    );
    return;
  }

  try {
    microphoneStream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      video: false
    });
    beginVoiceActivityMonitor(microphoneStream);
    setMicrophoneUi(true);
    setText(elements.liveTranscript, "正在聆聽…請直接對熊熊說話。"
    );
    await setInteractionState("listening");

    const recognition = new SpeechRecognition();
    speechRecognition = recognition;
    recognition.lang = "zh-TW";
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.maxAlternatives = 1;

    recognition.onresult = (event) => {
      let interimText = "";
      let finalText = "";
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        const transcript = result[0]?.transcript || "";
        if (result.isFinal) {
          finalText += transcript;
        } else {
          interimText += transcript;
        }
      }
      if (interimText) {
        setText(elements.liveTranscript, `正在聽：${interimText}`);
      }
      if (finalText.trim()) {
        const text = finalText.trim();
        stopVoiceInput({ keepTranscript: true });
        setText(elements.liveTranscript, `已辨識：「${text}」`);
        sendConversation(text, "voice");
      }
    };
    recognition.onerror = (event) => {
      if (speechRecognition !== recognition) {
        return;
      }
      const message = event.error === "not-allowed"
        ? "語音辨識權限被拒絕。請確認已允許麥克風。"
        : `語音辨識暫時無法使用：${event.error || "未知錯誤"}`;
      stopVoiceInput();
      showError(message);
    };
    recognition.onend = () => {
      if (speechRecognition !== recognition) {
        return;
      }
      stopVoiceInput();
    };
    recognition.start();
    clearError();
  } catch (error) {
    stopVoiceInput();
    showError(describeMicrophoneError(error));
  }
}

function toggleSpeaker() {
  speakingEnabled = !speakingEnabled;
  elements.speakerToggle.setAttribute("aria-pressed", String(speakingEnabled));
  setText(elements.speakerToggle, speakingEnabled ? "⌁ 熊熊語音開啟" : "⌁ 熊熊語音");
  if (!speakingEnabled && window.speechSynthesis) {
    window.speechSynthesis.cancel();
  }
}

async function togglePrivacy() {
  if (!sensorsPaused) {
    sensorsPaused = true;
    document.body.classList.add("is-sensors-paused");
    stopBrowserCamera();
    stopVoiceInput();
    applyInteractionVisuals("paused");
    setSensorTone(elements.cameraChip, "is-off", "相機已暫停");
    setMicrophoneUi(false);
    setText(elements.privacyToggle, "恢復感測");
    setText(elements.privacyDescription, "感測已暫停；相機、麥克風與即時辨識均不會被使用。文字待辦仍可操作。"
    );
    try {
      renderStatus(await sendBrowserState("stopped"));
      await setInteractionState("paused");
    } catch (error) {
      console.debug("Unable to report paused sensors:", error.message);
    }
    renderAlerts(currentCameraStatus);
    return;
  }

  sensorsPaused = false;
  document.body.classList.remove("is-sensors-paused");
  setText(elements.privacyToggle, "暫停感測");
  setText(elements.privacyDescription, "不儲存原始影像或音訊；待辦與文字對話會保存在本機資料庫。"
  );
  lastPushedInteractionState = null;
  await setInteractionState("idle");
  renderAlerts(currentCameraStatus);
  startBrowserCamera();
}

elements.cameraRetry.addEventListener("click", startBrowserCamera);
elements.privacyToggle.addEventListener("click", togglePrivacy);
elements.micToggle.addEventListener("click", startVoiceInput);
elements.speakerToggle.addEventListener("click", toggleSpeaker);
elements.conversationForm.addEventListener("submit", (event) => {
  event.preventDefault();
  sendConversation(elements.conversationInput.value, "text");
});
elements.quickTaskForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const taskText = elements.quickTaskInput.value.trim();
  if (!taskText) {
    elements.quickTaskInput.focus();
    return;
  }
  elements.quickTaskInput.value = "";
  const hasCreationIntent = /(新增|建立|加入|記下|提醒我|幫我記)/.test(taskText);
  sendConversation(hasCreationIntent ? taskText : `新增待辦：${taskText}`, "text");
});
elements.pendingConfirm.addEventListener("click", () => confirmPendingAction(true));
elements.pendingCancel.addEventListener("click", () => confirmPendingAction(false));

window.addEventListener("pagehide", () => {
  stopBrowserCamera();
  stopVoiceInput({ keepTranscript: true });
  if (window.speechSynthesis) {
    window.speechSynthesis.cancel();
  }
  navigator.sendBeacon(
    "/api/camera/browser-status",
    new Blob([JSON.stringify({ state: "stopped" })], { type: "application/json" })
  );
});

updateClock();
applyInteractionVisuals("idle");
setMicrophoneUi(false);
fetchStatus();
fetchDashboard();
loadMarkets();
loadWeather();
loadNews();
startBrowserCamera();
window.setInterval(updateClock, 1000);
window.setInterval(fetchStatus, 2400);
window.setInterval(loadMarkets, MARKET_REFRESH_MS);
window.setInterval(loadWeather, WEATHER_REFRESH_MS);
window.setInterval(loadNews, NEWS_REFRESH_MS);
