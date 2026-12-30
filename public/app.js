(() => {
  const YOUTUBE_RE =
    /^https?:\/\/(www\.|m\.|music\.)?(youtube\.com\/(watch\?[^\s]*v=[\w-]{6,}|shorts\/[\w-]{6,}|live\/[\w-]{6,}|embed\/[\w-]{6,})|youtu\.be\/[\w-]{6,})([^\s]*)?$/i;

  const YOUTUBE_GLOBAL_RE =
    /https?:\/\/(?:www\.|m\.|music\.)?(?:youtube\.com\/(?:watch\?[^\s,"'<>]*v=[\w-]{6,}|shorts\/[\w-]{6,}|live\/[\w-]{6,}|embed\/[\w-]{6,})|youtu\.be\/[\w-]{6,})(?:[^\s,"'<>]*)?/gi;

  const state = {
    bitrate: "128",
    autoDownload: localStorage.getItem("audiodrop.auto") !== "false",
    embedMeta: localStorage.getItem("audiodrop.meta") !== "false",
    embedThumb: localStorage.getItem("audiodrop.thumb") !== "false",
    activeJobId: null,
    activeJobEntry: null,
    eventSource: null,
    pollTimer: null,
    queue: [],
    queueSeq: 1,
    history: [],
    currentTrackFilename: null,
    isBusy: false,
  };

  // Elements
  const engineStatus = document.getElementById("engine-status");
  const btnOpenFolder = document.getElementById("btn-open-folder");
  const dropCard = document.getElementById("drop-card");
  const form = document.getElementById("download-form");
  const urlInput = document.getElementById("url-input");
  const btnClear = document.getElementById("btn-clear");
  const btnPaste = document.getElementById("btn-paste");
  const btnSubmit = document.getElementById("btn-submit");
  const formError = document.getElementById("form-error");

  const segButtons = Array.from(document.querySelectorAll(".seg-btn"));
  const optAuto = document.getElementById("opt-auto");
  const optMeta = document.getElementById("opt-meta");
  const optThumb = document.getElementById("opt-thumb");

  const activeJobSection = document.getElementById("active-job-section");
  const activeJobCard = document.getElementById("active-job-card");
  const jobThumb = document.getElementById("job-thumb");
  const jobThumbPlaceholder = document.getElementById("job-thumb-placeholder");
  const jobDuration = document.getElementById("job-duration");
  const jobTitle = document.getElementById("job-title");
  const jobUploader = document.getElementById("job-uploader");
  const jobPercent = document.getElementById("job-percent");
  const jobProgressBar = document.getElementById("job-progressbar");
  const jobProgressFill = document.getElementById("job-progress-fill");
  const jobMessage = document.getElementById("job-message");
  const jobSpeed = document.getElementById("job-speed");
  const jobEta = document.getElementById("job-eta");
  const stagePills = Array.from(document.querySelectorAll(".stage-pill"));
  const jobDoneActions = document.getElementById("job-done-actions");
  const btnJobPlay = document.getElementById("btn-job-play");
  const btnJobRedownload = document.getElementById("btn-job-redownload");
  const queuePanel = document.getElementById("queue-panel");
  const queueCount = document.getElementById("queue-count");
  const queueList = document.getElementById("queue-list");
  const btnClearQueue = document.getElementById("btn-clear-queue");

  const historyList = document.getElementById("history-list");
  const historyEmpty = document.getElementById("history-empty");
  const historyCount = document.getElementById("history-count");
  const historySearch = document.getElementById("history-search");

  const miniPlayer = document.getElementById("mini-player");
  const audioEl = document.getElementById("audio-el");
  const playerThumb = document.getElementById("player-thumb");
  const playerTitle = document.getElementById("player-title");
  const playerUploader = document.getElementById("player-uploader");
  const playerToggle = document.getElementById("player-toggle");
  const iconPlay = document.getElementById("icon-play");
  const iconPause = document.getElementById("icon-pause");
  const playerSeek = document.getElementById("player-seek");
  const playerCurrent = document.getElementById("player-current");
  const playerTotal = document.getElementById("player-total");
  const playerVolume = document.getElementById("player-volume");
  const playerClose = document.getElementById("player-close");

  const toastContainer = document.getElementById("toast-container");

  // Helpers
  function toast(message, type = "info") {
    const el = document.createElement("div");
    el.className = `toast toast-${type}`;
    el.textContent = message;
    toastContainer.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transform = "translateY(-6px)";
      el.style.transition = "all 0.2s ease";
      setTimeout(() => el.remove(), 220);
    }, 3400);
  }

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return "—";
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function formatTime(sec) {
    if (!Number.isFinite(sec) || sec < 0) return "0:00";
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  function formatRelativeDate(iso) {
    if (!iso) return "";
    const diff = Date.now() - new Date(iso).getTime();
    const min = Math.floor(diff / 60000);
    if (min < 1) return "ahora mismo";
    if (min < 60) return `hace ${min} min`;
    const h = Math.floor(min / 60);
    if (h < 24) return `hace ${h} h`;
    const d = Math.floor(h / 24);
    return `hace ${d} d`;
  }

  function setError(msg) {
    if (!msg) {
      formError.textContent = "";
      formError.classList.add("hidden");
    } else {
      formError.textContent = msg;
      formError.classList.remove("hidden");
    }
  }

  function updateClearButton() {
    btnClear.classList.toggle("hidden", !urlInput.value.trim());
  }

  function triggerBrowserDownload(url, filename) {
    const a = document.createElement("a");
    a.href = url;
    if (filename) a.download = filename;
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    setTimeout(() => a.remove(), 1000);
  }

  function escapeHtml(str) {
    return String(str || "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  // Restore saved preferences
  function syncPreferencesUI() {
    segButtons.forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.bitrate === state.bitrate);
    });
    optAuto.checked = state.autoDownload;
    optMeta.checked = state.embedMeta;
    optThumb.checked = state.embedThumb;
  }

  // Health check
  async function checkHealth() {
    try {
      const res = await fetch("/api/health");
      const data = await res.json();
      if (data.ok) {
        engineStatus.className = "status-pill status-ok";
        engineStatus.querySelector(".status-label").textContent = "Motor listo";
        engineStatus.title = `yt-dlp ${data.yt_dlp || ""} · ffmpeg disponible`;
      } else {
        engineStatus.className = "status-pill status-error";
        engineStatus.querySelector(".status-label").textContent = "Falta yt-dlp/ffmpeg";
      }
    } catch {
      engineStatus.className = "status-pill status-error";
      engineStatus.querySelector(".status-label").textContent = "Sin conexión";
    }
  }

  // History
  async function loadHistory() {
    try {
      const res = await fetch("/api/history");
      const data = await res.json();
      state.history = Array.isArray(data.items) ? data.items : [];
      renderHistory();
    } catch {
      // Ignore silently on initial load
    }
  }

  function renderHistory() {
    const query = historySearch.value.trim().toLowerCase();
    const filtered = state.history.filter((item) => {
      if (!query) return true;
      return (
        (item.title || "").toLowerCase().includes(query) ||
        (item.uploader || "").toLowerCase().includes(query)
      );
    });

    historyCount.textContent = String(state.history.length);

    if (filtered.length === 0) {
      historyList.innerHTML = "";
      historyEmpty.classList.remove("hidden");
      historyEmpty.querySelector("h3").textContent = query
        ? "Sin resultados para tu búsqueda"
        : "Todavía no hay audios descargados";
      return;
    }

    historyEmpty.classList.add("hidden");
    historyList.innerHTML = filtered
      .map((item) => {
        const isPlaying =
          state.currentTrackFilename === item.filename && !audioEl.paused;
        const streamUrl = `/api/files/${encodeURIComponent(item.filename)}`;
        const dlUrl = `${streamUrl}?download=1`;
        const thumb = item.thumbnail
          ? `<img class="hist-thumb" src="${escapeHtml(item.thumbnail)}" alt="" loading="lazy" />`
          : `<div class="hist-thumb" style="display:grid;place-items:center;color:#667085;">♪</div>`;
        return `
          <article class="history-item ${isPlaying ? "playing" : ""}" data-filename="${escapeHtml(item.filename)}">
            ${thumb}
            <div class="hist-info">
              <div class="hist-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</div>
              <div class="hist-meta">
                <span>${escapeHtml(item.uploader || "YouTube")}</span>
                <span>·</span>
                <span class="hist-badge">${escapeHtml(item.bitrate || "320")} kbps</span>
                <span>${escapeHtml(item.duration_text || "--:--")}</span>
                <span>·</span>
                <span>${formatBytes(item.size_bytes)}</span>
                <span>·</span>
                <span>${formatRelativeDate(item.created_at)}</span>
              </div>
            </div>
            <div class="hist-actions">
              <button class="hist-btn play-btn" type="button" data-action="play" title="${isPlaying ? "Pausar" : "Reproducir"}">
                ${
                  isPlaying
                    ? `<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/></svg>`
                    : `<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><polygon points="6 4 20 12 6 20 6 4"/></svg>`
                }
              </button>
              <a class="hist-btn" href="${dlUrl}" download="${escapeHtml(item.filename)}" title="Descargar MP3">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
                  <polyline points="7 10 12 15 17 10"/>
                  <line x1="12" y1="15" x2="12" y2="3"/>
                </svg>
              </a>
              <button class="hist-btn delete-btn" type="button" data-action="delete" title="Eliminar archivo">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <polyline points="3 6 5 6 21 6"/>
                  <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>
                  <path d="M10 11v6M14 11v6"/>
                </svg>
              </button>
            </div>
          </article>
        `;
      })
      .join("");
  }

  // Player
  function playTrack(entry) {
    if (!entry || !entry.filename) return;
    if (state.currentTrackFilename === entry.filename) {
      if (audioEl.paused) {
        audioEl.play().catch(() => {});
      } else {
        audioEl.pause();
      }
      renderHistory();
      return;
    }

    state.currentTrackFilename = entry.filename;
    const url = `/api/files/${encodeURIComponent(entry.filename)}`;
    audioEl.src = url;
    audioEl.volume = parseFloat(playerVolume.value);
    playerTitle.textContent = entry.title || entry.filename;
    playerUploader.textContent = entry.uploader || "YouTube";
    if (entry.thumbnail) {
      playerThumb.src = entry.thumbnail;
      playerThumb.classList.remove("hidden");
    } else {
      playerThumb.classList.add("hidden");
    }
    miniPlayer.classList.remove("hidden");
    audioEl.play().catch(() => {});
    renderHistory();
  }

  function updatePlayIcons() {
    const paused = audioEl.paused;
    iconPlay.classList.toggle("hidden", !paused);
    iconPause.classList.toggle("hidden", paused);
    renderHistory();
  }

  // Job Progress UI
  const STAGE_ORDER = ["resolving", "downloading", "converting", "done"];

  function updateStagePills(status) {
    const idx = STAGE_ORDER.indexOf(status);
    stagePills.forEach((pill) => {
      const pIdx = STAGE_ORDER.indexOf(pill.dataset.stage);
      pill.classList.remove("active", "completed");
      if (status === "done") {
        pill.classList.add("completed");
      } else if (pIdx < idx) {
        pill.classList.add("completed");
      } else if (pIdx === idx) {
        pill.classList.add("active");
      }
    });
  }

  function renderJob(job) {
    activeJobSection.classList.remove("hidden");
    activeJobCard.classList.toggle("is-error", job.status === "error");

    const pct = Math.max(0, Math.min(100, Math.round(job.progress || 0)));
    jobPercent.textContent = job.status === "error" ? "Error" : `${pct}%`;
    jobProgressFill.style.width = `${pct}%`;
    jobProgressBar.setAttribute("aria-valuenow", String(pct));

    jobTitle.textContent = job.title || "Obteniendo información del vídeo…";
    jobUploader.textContent = job.uploader || "YouTube";
    jobMessage.textContent =
      job.status === "error" ? job.error || job.message : job.message || "";

    if (job.thumbnail) {
      if (jobThumb.src !== job.thumbnail) jobThumb.src = job.thumbnail;
      jobThumb.classList.remove("hidden");
      jobThumbPlaceholder.classList.add("hidden");
    } else {
      jobThumb.classList.add("hidden");
      jobThumbPlaceholder.classList.remove("hidden");
    }

    if (job.duration_text) {
      jobDuration.textContent = job.duration_text;
      jobDuration.classList.remove("hidden");
    } else {
      jobDuration.classList.add("hidden");
    }

    if (job.speed) {
      jobSpeed.textContent = job.speed;
      jobSpeed.classList.remove("hidden");
    } else {
      jobSpeed.classList.add("hidden");
    }

    if (job.eta) {
      jobEta.textContent = `ETA ${job.eta}`;
      jobEta.classList.remove("hidden");
    } else {
      jobEta.classList.add("hidden");
    }

    updateStagePills(job.status);

    if (job.status === "done") {
      state.activeJobEntry = job.entry || {
        filename: job.filename,
        title: job.title,
        uploader: job.uploader,
        thumbnail: job.thumbnail,
      };
      btnJobRedownload.href = job.download_url;
      btnJobRedownload.download = job.filename;
      jobDoneActions.classList.remove("hidden");
    } else {
      jobDoneActions.classList.add("hidden");
    }
  }

  function extractYouTubeUrls(rawText) {
    const matches = String(rawText || "").match(YOUTUBE_GLOBAL_RE) || [];
    const seen = new Set();
    const out = [];
    for (const m of matches) {
      const clean = m.trim().replace(/[).,;]+$/, "");
      if (YOUTUBE_RE.test(clean) && !seen.has(clean)) {
        seen.add(clean);
        out.push(clean);
      }
    }
    return out;
  }

  function autoResizeInput() {
    urlInput.style.height = "auto";
    urlInput.style.height = `${Math.min(urlInput.scrollHeight, 140)}px`;
  }

  function renderQueue() {
    queueCount.textContent = String(state.queue.length);
    if (state.queue.length === 0) {
      queuePanel.classList.add("hidden");
      queueList.innerHTML = "";
      return;
    }
    activeJobSection.classList.remove("hidden");
    queuePanel.classList.remove("hidden");
    queueList.innerHTML = state.queue
      .map(
        (item, idx) => `
        <div class="queue-item" data-qid="${item.id}">
          <span class="queue-index">#${idx + 1}</span>
          <span class="queue-url" title="${escapeHtml(item.url)}">${escapeHtml(item.url)}</span>
          <button class="queue-remove" type="button" data-action="remove-queue" title="Quitar de la cola" aria-label="Quitar de la cola">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <line x1="18" y1="6" x2="6" y2="18"/>
              <line x1="6" y1="6" x2="18" y2="18"/>
            </svg>
          </button>
        </div>
      `
      )
      .join("");
  }

  function updateSubmitButtonLabel() {
    const label = btnSubmit.querySelector(".btn-text");
    if (!label) return;
    if (state.isBusy) {
      label.textContent = "Añadir a la cola";
    } else {
      label.textContent = "Añadir a la cola";
    }
  }

  function closeEventSource() {
    if (state.eventSource) {
      state.eventSource.close();
      state.eventSource = null;
    }
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function finishJob(data) {
    closeEventSource();
    state.isBusy = false;
    updateSubmitButtonLabel();
    if (data.status === "done") {
      toast(`Descargado: ${data.title}`, "success");
      triggerBrowserDownload(data.download_url, data.filename);
      loadHistory();
    } else if (data.status === "error") {
      toast(data.error || "Error al convertir el audio.", "error");
    }
    if (state.queue.length > 0) {
      setTimeout(() => processQueue(), 400);
    }
  }

  function startPollingFallback(jobId) {
    if (state.pollTimer) return;
    state.pollTimer = setInterval(async () => {
      try {
        const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`, {
          cache: "no-store",
        });
        if (!res.ok) return;
        const data = await res.json();
        renderJob(data);
        if (data.status === "done" || data.status === "error") {
          finishJob(data);
        }
      } catch {
        // Retry on next tick
      }
    }, 1200);
  }

  function enqueueUrls(rawText) {
    const text = (rawText ?? urlInput.value).trim();
    if (!text) {
      setError("Introduce o pega una o varias direcciones de YouTube.");
      urlInput.focus();
      return;
    }
    const urls = extractYouTubeUrls(text);
    if (urls.length === 0) {
      setError("No se encontró ninguna dirección válida de YouTube.");
      return;
    }

    setError("");
    let added = 0;
    for (const url of urls) {
      state.queue.push({ id: state.queueSeq++, url });
      added++;
    }

    urlInput.value = "";
    autoResizeInput();
    updateClearButton();
    renderQueue();

    if (state.isBusy) {
      toast(
        added === 1
          ? `Enlace añadido a la cola (#${state.queue.length})`
          : `${added} enlaces añadidos a la cola`,
        "info"
      );
    } else if (added > 1) {
      toast(`${added} enlaces en cola. Descargando por orden…`, "info");
    }

    processQueue();
  }

  async function processQueue() {
    if (state.isBusy || state.queue.length === 0) return;

    const next = state.queue.shift();
    renderQueue();

    state.isBusy = true;
    updateSubmitButtonLabel();
    closeEventSource();

    try {
      const res = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: next.url,
          bitrate: "128",
          embed_metadata: state.embedMeta,
          embed_thumbnail: state.embedThumb,
        }),
      });
      const job = await res.json();
      if (!res.ok) {
        throw new Error(job.error || "No se pudo iniciar la descarga.");
      }

      state.activeJobId = job.id;
      renderJob(job);

      const es = new EventSource(`/api/jobs/${encodeURIComponent(job.id)}/events`);
      state.eventSource = es;

      es.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          renderJob(data);
          if (data.status === "done" || data.status === "error") {
            finishJob(data);
          }
        } catch {
          // Malformed SSE chunk
        }
      };

      es.onerror = () => {
        if (state.eventSource) {
          state.eventSource.close();
          state.eventSource = null;
        }
        // Seamless fallback to polling so long conversions over tunnels never freeze
        if (state.isBusy && state.activeJobId) {
          startPollingFallback(state.activeJobId);
        }
      };
    } catch (err) {
      state.isBusy = false;
      updateSubmitButtonLabel();
      toast(err.message || "Error al iniciar la descarga.", "error");
      if (state.queue.length > 0) {
        setTimeout(() => processQueue(), 600);
      }
    }
  }

  // Event Listeners
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    enqueueUrls();
  });

  urlInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      enqueueUrls();
    }
  });

  urlInput.addEventListener("input", () => {
    setError("");
    autoResizeInput();
    updateClearButton();
  });

  urlInput.addEventListener("paste", () => {
    setTimeout(() => {
      autoResizeInput();
      updateClearButton();
      const val = urlInput.value.trim();
      if (state.autoDownload && extractYouTubeUrls(val).length > 0) {
        enqueueUrls(val);
      }
    }, 30);
  });

  btnClear.addEventListener("click", () => {
    urlInput.value = "";
    autoResizeInput();
    setError("");
    updateClearButton();
    urlInput.focus();
  });

  btnPaste.addEventListener("click", async () => {
    try {
      const text = (await navigator.clipboard.readText()).trim();
      if (!text) {
        toast("El portapapeles está vacío.", "info");
        return;
      }
      urlInput.value = text;
      autoResizeInput();
      updateClearButton();
      setError("");
      if (state.autoDownload && extractYouTubeUrls(text).length > 0) {
        enqueueUrls(text);
      }
    } catch {
      urlInput.focus();
      toast("No se pudo leer el portapapeles. Pega con Ctrl+V.", "info");
    }
  });

  queueList.addEventListener("click", (e) => {
    const btn = e.target.closest('button[data-action="remove-queue"]');
    if (!btn) return;
    const itemEl = btn.closest(".queue-item");
    const qid = Number(itemEl?.dataset.qid);
    if (!qid) return;
    state.queue = state.queue.filter((q) => q.id !== qid);
    renderQueue();
  });

  btnClearQueue.addEventListener("click", () => {
    state.queue = [];
    renderQueue();
    toast("Cola vaciada.", "info");
  });

  // Drag & Drop URL support
  ["dragenter", "dragover"].forEach((evt) => {
    dropCard.addEventListener(evt, (e) => {
      e.preventDefault();
      dropCard.classList.add("drag-over");
    });
  });
  ["dragleave", "drop"].forEach((evt) => {
    dropCard.addEventListener(evt, (e) => {
      e.preventDefault();
      dropCard.classList.remove("drag-over");
    });
  });
  dropCard.addEventListener("drop", (e) => {
    const text = (
      e.dataTransfer?.getData("text/uri-list") ||
      e.dataTransfer?.getData("text/plain") ||
      ""
    ).trim();
    if (text) {
      if (extractYouTubeUrls(text).length > 0) {
        enqueueUrls(text);
      } else {
        urlInput.value = text;
        autoResizeInput();
        updateClearButton();
        setError("El texto soltado no contiene ninguna dirección válida de YouTube.");
      }
    }
  });

  // Options
  segButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      state.bitrate = btn.dataset.bitrate;
      localStorage.setItem("audiodrop.bitrate", state.bitrate);
      syncPreferencesUI();
    });
  });

  optAuto.addEventListener("change", () => {
    state.autoDownload = optAuto.checked;
    localStorage.setItem("audiodrop.auto", String(state.autoDownload));
  });

  optMeta.addEventListener("change", () => {
    state.embedMeta = optMeta.checked;
    localStorage.setItem("audiodrop.meta", String(state.embedMeta));
  });

  optThumb.addEventListener("change", () => {
    state.embedThumb = optThumb.checked;
    localStorage.setItem("audiodrop.thumb", String(state.embedThumb));
  });

  btnOpenFolder.addEventListener("click", async () => {
    try {
      await fetch("/api/open-folder", { method: "POST" });
    } catch {
      toast("No se pudo abrir la carpeta de descargas.", "error");
    }
  });

  btnJobPlay.addEventListener("click", () => {
    if (state.activeJobEntry) playTrack(state.activeJobEntry);
  });

  historySearch.addEventListener("input", renderHistory);

  historyList.addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn) return;
    const row = btn.closest(".history-item");
    const filename = row?.dataset.filename;
    if (!filename) return;
    const entry = state.history.find((i) => i.filename === filename);
    if (!entry) return;

    if (btn.dataset.action === "play") {
      playTrack(entry);
    } else if (btn.dataset.action === "delete") {
      if (!confirm(`¿Eliminar "${entry.title}" de tu carpeta de descargas?`)) {
        return;
      }
      try {
        const res = await fetch(
          `/api/history/${encodeURIComponent(filename)}`,
          { method: "DELETE" }
        );
        if (!res.ok) throw new Error("No se pudo eliminar.");
        if (state.currentTrackFilename === filename) {
          audioEl.pause();
          audioEl.src = "";
          state.currentTrackFilename = null;
          miniPlayer.classList.add("hidden");
        }
        toast("Archivo eliminado.", "info");
        loadHistory();
      } catch {
        toast("Error al eliminar el archivo.", "error");
      }
    }
  });

  // Mini player events
  playerToggle.addEventListener("click", () => {
    if (!audioEl.src) return;
    if (audioEl.paused) audioEl.play().catch(() => {});
    else audioEl.pause();
  });
  audioEl.addEventListener("play", updatePlayIcons);
  audioEl.addEventListener("pause", updatePlayIcons);
  audioEl.addEventListener("loadedmetadata", () => {
    playerTotal.textContent = formatTime(audioEl.duration);
  });
  audioEl.addEventListener("timeupdate", () => {
    if (!audioEl.duration) return;
    playerCurrent.textContent = formatTime(audioEl.currentTime);
    playerSeek.value = String((audioEl.currentTime / audioEl.duration) * 100);
  });
  audioEl.addEventListener("ended", updatePlayIcons);

  playerSeek.addEventListener("input", () => {
    if (!audioEl.duration) return;
    audioEl.currentTime = (parseFloat(playerSeek.value) / 100) * audioEl.duration;
  });

  playerVolume.addEventListener("input", () => {
    audioEl.volume = parseFloat(playerVolume.value);
  });

  playerClose.addEventListener("click", () => {
    audioEl.pause();
    audioEl.src = "";
    state.currentTrackFilename = null;
    miniPlayer.classList.add("hidden");
    renderHistory();
  });

  // Boot
  syncPreferencesUI();
  updateClearButton();
  checkHealth();
  loadHistory();
})();
