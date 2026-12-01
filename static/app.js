const API_BASE = ((window.HP_CONFIG && window.HP_CONFIG.API_BASE) || "").replace(/\/+$/, "");
const apiUrl = (path) => `${API_BASE}${path}`;

const state = {
  video: null,
  duration: 0,
  start: 0,
  end: 10,
  format: "mp4",
  quality: "best",
  ytPlayer: null,
  ytReady: false,
  previewTimer: null,
  pollTimer: null,
};

const el = {
  urlForm: document.getElementById("urlForm"),
  urlInput: document.getElementById("urlInput"),
  clearUrlBtn: document.getElementById("clearUrlBtn"),
  loadVideoBtn: document.getElementById("loadVideoBtn"),
  statusBanner: document.getElementById("statusBanner"),
  studioCard: document.getElementById("studioCard"),
  metaThumb: document.getElementById("metaThumb"),
  metaTitle: document.getElementById("metaTitle"),
  metaChannel: document.getElementById("metaChannel"),
  metaDuration: document.getElementById("metaDuration"),
  metaMaxQuality: document.getElementById("metaMaxQuality"),
  resetStudioBtn: document.getElementById("resetStudioBtn"),
  playerFallbackImg: document.getElementById("playerFallbackImg"),
  playerFallbackNote: document.getElementById("playerFallbackNote"),
  rangeStart: document.getElementById("rangeStart"),
  rangeEnd: document.getElementById("rangeEnd"),
  rangeFill: document.getElementById("rangeFill"),
  startText: document.getElementById("startText"),
  endText: document.getElementById("endText"),
  clipDurationLabel: document.getElementById("clipDurationLabel"),
  setStartCurrentBtn: document.getElementById("setStartCurrentBtn"),
  setEndCurrentBtn: document.getElementById("setEndCurrentBtn"),
  previewClipBtn: document.getElementById("previewClipBtn"),
  formatPills: document.getElementById("formatPills"),
  qualityWrap: document.getElementById("qualityWrap"),
  qualitySelect: document.getElementById("qualitySelect"),
  rawCopyWrap: document.getElementById("rawCopyWrap"),
  rawCopyCheck: document.getElementById("rawCopyCheck"),
  createClipBtn: document.getElementById("createClipBtn"),
  jobBox: document.getElementById("jobBox"),
  jobStage: document.getElementById("jobStage"),
  jobPct: document.getElementById("jobPct"),
  jobProgressBar: document.getElementById("jobProgressBar"),
  jobResultArea: document.getElementById("jobResultArea"),
  jobMediaPreview: document.getElementById("jobMediaPreview"),
  jobFileInfo: document.getElementById("jobFileInfo"),
  jobDownloadLink: document.getElementById("jobDownloadLink"),
  clipsContainer: document.getElementById("clipsContainer"),
  navClipsCount: document.getElementById("navClipsCount"),
};

function fmtTime(sec) {
  const total = Math.max(0, Math.round(sec));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) {
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function parseTime(str) {
  const parts = str.trim().split(":").map((p) => Number(p));
  if (parts.some((n) => Number.isNaN(n) || n < 0)) return null;
  if (parts.length === 1) return parts[0];
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  return null;
}

function fmtBytes(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  let val = bytes;
  while (val >= 1024 && i < units.length - 1) {
    val /= 1024;
    i++;
  }
  return `${val.toFixed(i === 0 ? 0 : 2)} ${units[i]}`;
}

function showBanner(type, message) {
  if (!type) {
    el.statusBanner.className = "status-banner";
    el.statusBanner.textContent = "";
    return;
  }
  el.statusBanner.className = `status-banner ${type}`;
  el.statusBanner.textContent = message;
}

function syncRangeUI() {
  const dur = Math.max(1, state.duration);
  const leftPct = (state.start / dur) * 100;
  const rightPct = (state.end / dur) * 100;
  el.rangeFill.style.left = `${leftPct}%`;
  el.rangeFill.style.width = `${Math.max(0, rightPct - leftPct)}%`;
  el.rangeStart.value = state.start;
  el.rangeEnd.value = state.end;
  el.startText.value = fmtTime(state.start);
  el.endText.value = fmtTime(state.end);
  el.clipDurationLabel.textContent = `Length: ${fmtTime(Math.max(0, state.end - state.start))}`;
}

function mountYouTubePlayer(videoId, thumbnail) {
  el.playerFallbackImg.src = thumbnail || "";
  if (!videoId || !window.YT || !window.YT.Player) {
    el.playerFallbackImg.style.display = "block";
    el.playerFallbackNote.style.display = "block";
    return;
  }

  el.playerFallbackImg.style.display = "none";
  el.playerFallbackNote.style.display = "none";

  if (state.ytPlayer && typeof state.ytPlayer.loadVideoById === "function") {
    state.ytPlayer.cueVideoById(videoId);
    return;
  }

  state.ytPlayer = new YT.Player("ytPlayerMount", {
    videoId,
    playerVars: { rel: 0, modestbranding: 1, playsinline: 1 },
    events: {
      onReady: () => { state.ytReady = true; },
      onError: () => {
        el.playerFallbackImg.style.display = "block";
        el.playerFallbackNote.style.display = "block";
      },
    },
  });
}

async function fetchVideoInfo(url) {
  showBanner("loading", "Fetching video metadata & available 4K / MP3 streams...");
  el.loadVideoBtn.disabled = true;
  el.loadVideoBtn.textContent = "Loading...";

  try {
    const res = await fetch(apiUrl("/api/info"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Failed to load video.");

    state.video = data;
    state.duration = Math.max(1, Math.round(data.duration || 60));
    state.start = 0;
    state.end = Math.min(state.duration, Math.max(5, Math.min(30, state.duration)));

    el.metaThumb.src = data.thumbnail || "";
    el.metaTitle.textContent = data.title;
    el.metaChannel.textContent = data.channel;
    el.metaDuration.textContent = fmtTime(state.duration);
    el.metaMaxQuality.textContent = `Max: ${data.max_quality_label} • ${data.max_audio_kbps}k Audio`;

    el.rangeStart.max = state.duration;
    el.rangeEnd.max = state.duration;
    syncRangeUI();

    // Populate quality dropdown
    el.qualitySelect.innerHTML = "";
    const bestOpt = document.createElement("option");
    bestOpt.value = "best";
    bestOpt.textContent = `Highest Available (${data.max_quality_label})`;
    el.qualitySelect.appendChild(bestOpt);
    (data.qualities || []).forEach((q) => {
      const opt = document.createElement("option");
      opt.value = String(q.height);
      opt.textContent = `${q.label}${q.fps > 30 ? ` • ${q.fps}fps` : ""}`;
      el.qualitySelect.appendChild(opt);
    });

    el.jobBox.classList.remove("visible");
    el.jobResultArea.style.display = "none";
    el.studioCard.classList.add("open");
    mountYouTubePlayer(data.id, data.thumbnail);
    showBanner(null);
    el.studioCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (err) {
    showBanner("error", err.message || "Could not load video.");
  } finally {
    el.loadVideoBtn.disabled = false;
    el.loadVideoBtn.textContent = "Trim";
  }
}

function selectFormat(fmt) {
  state.format = fmt;
  document.querySelectorAll("#formatPills .format-pill").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.fmt === fmt);
  });
  const isVideo = fmt === "mp4" || fmt === "webm";
  el.qualityWrap.style.display = isVideo ? "block" : "none";
  el.rawCopyWrap.style.display = isVideo ? "flex" : "none";
  el.createClipBtn.textContent = isVideo
    ? `Create Highest Quality ${fmt.toUpperCase()} Clip`
    : `Extract 320kbps ${fmt.toUpperCase()} Audio Clip`;
}

async function createClip() {
  if (!state.video) return;
  if (state.end <= state.start) {
    showBanner("error", "End time must be greater than start time.");
    return;
  }

  showBanner(null);
  el.createClipBtn.disabled = true;
  el.createClipBtn.textContent = "Processing Clip...";
  el.jobBox.classList.add("visible");
  el.jobResultArea.style.display = "none";
  el.jobStage.textContent = "Submitting job...";
  el.jobPct.textContent = "2%";
  el.jobProgressBar.style.width = "2%";

  if (state.pollTimer) clearInterval(state.pollTimer);

  try {
    const res = await fetch(apiUrl("/api/clip"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: state.video.webpage_url || el.urlInput.value.trim(),
        start: state.start,
        end: state.end,
        format: state.format,
        quality: el.qualitySelect.value || "best",
        raw_copy: el.rawCopyCheck.checked,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Failed to start clip job.");

    const jobId = data.job_id;
    state.pollTimer = setInterval(async () => {
      try {
        const jr = await fetch(apiUrl(`/api/jobs/${jobId}`));
        const job = await jr.json();
        const pct = Math.round(job.progress || 0);
        el.jobStage.textContent = job.stage || "Processing...";
        el.jobPct.textContent = `${pct}%`;
        el.jobProgressBar.style.width = `${pct}%`;

        if (job.status === "done") {
          clearInterval(state.pollTimer);
          el.createClipBtn.disabled = false;
          selectFormat(state.format);
          renderJobResult(job);
          loadSavedClips();
        } else if (job.status === "error") {
          clearInterval(state.pollTimer);
          el.createClipBtn.disabled = false;
          selectFormat(state.format);
          el.jobStage.textContent = "Error";
          showBanner("error", job.error || "Failed to process clip.");
        }
      } catch (pollErr) {
        clearInterval(state.pollTimer);
        el.createClipBtn.disabled = false;
        selectFormat(state.format);
      }
    }, 800);
  } catch (err) {
    el.createClipBtn.disabled = false;
    selectFormat(state.format);
    showBanner("error", err.message);
  }
}

function renderJobResult(job) {
  el.jobResultArea.style.display = "block";
  const isAudio = ["mp3", "m4a", "ogg", "opus"].includes(job.format);
  el.jobMediaPreview.innerHTML = isAudio
    ? `<audio controls src="${apiUrl(job.stream_url)}"></audio>`
    : `<video controls playsinline src="${apiUrl(job.stream_url)}"></video>`;
  el.jobFileInfo.textContent = `${job.format.toUpperCase()} • ${fmtBytes(job.file_size)} • ${fmtTime(job.clip_duration)}`;
  el.jobDownloadLink.href = apiUrl(job.download_url);
  el.jobDownloadLink.setAttribute("download", job.filename || `hp_clip.${job.format}`);
  el.jobDownloadLink.textContent = `⬇ Download ${job.format.toUpperCase()}`;
}

async function loadSavedClips() {
  try {
    const res = await fetch(apiUrl("/api/clips"));
    const data = await res.json();
    const clips = data.clips || [];
    el.navClipsCount.textContent = String(clips.length);

    if (!clips.length) {
      el.clipsContainer.innerHTML = `
        <div class="empty-clips" style="grid-column:1/-1;">
          <strong>No clips created yet.</strong> Paste any YouTube link above to cut your first highest-quality MP4 or MP3 clip.
        </div>`;
      return;
    }

    el.clipsContainer.innerHTML = clips
      .map(
        (c) => `
      <div class="clip-item">
        <div class="clip-thumb-wrap">
          <img src="${c.thumbnail || ""}" alt="${(c.title || "Clip").replace(/"/g, "&quot;")}" />
          <span class="clip-fmt-badge">${c.format} • ${c.quality || "max"}</span>
        </div>
        <div class="clip-body">
          <div class="clip-title">${c.title || "Untitled Clip"}</div>
          <div class="clip-meta">${fmtTime(c.start)} → ${fmtTime(c.end)} (${fmtTime(c.clip_duration)}) • ${fmtBytes(c.file_size)}</div>
          <div class="clip-actions">
            <a href="${apiUrl(c.download_url)}" download class="btn btn-primary" style="flex:1;padding:9px 12px;font-size:0.86rem;">⬇ Download</a>
            <button type="button" class="btn btn-outline" style="padding:9px 12px;font-size:0.84rem;" onclick="previewSavedClip('${apiUrl(c.stream_url)}', '${c.format}')">▶ Play</button>
            <button type="button" class="btn btn-outline" style="padding:9px 11px;font-size:0.84rem;color:#ef4444;" onclick="deleteSavedClip('${c.job_id}')">✕</button>
          </div>
        </div>
      </div>`
      )
      .join("");
  } catch (e) {
    // ignore transient error
  }
}

window.previewSavedClip = (streamUrl, format) => {
  const isAudio = ["mp3", "m4a", "ogg", "opus"].includes(format);
  el.studioCard.classList.add("open");
  el.jobBox.classList.add("visible");
  el.jobResultArea.style.display = "block";
  el.jobStage.textContent = "Playing saved clip";
  el.jobPct.textContent = "100%";
  el.jobProgressBar.style.width = "100%";
  el.jobMediaPreview.innerHTML = isAudio
    ? `<audio controls autoplay src="${streamUrl}"></audio>`
    : `<video controls autoplay playsinline src="${streamUrl}"></video>`;
  el.jobBox.scrollIntoView({ behavior: "smooth", block: "center" });
};

window.deleteSavedClip = async (jobId) => {
  await fetch(apiUrl(`/api/clips/${jobId}`), { method: "DELETE" });
  loadSavedClips();
};

// Event bindings
el.urlInput.addEventListener("input", () => {
  el.clearUrlBtn.classList.toggle("visible", el.urlInput.value.trim().length > 0);
});

el.clearUrlBtn.addEventListener("click", () => {
  el.urlInput.value = "";
  el.clearUrlBtn.classList.remove("visible");
  el.urlInput.focus();
});

el.urlForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const url = el.urlInput.value.trim();
  if (url) fetchVideoInfo(url);
});

document.querySelectorAll(".sample-chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    el.urlInput.value = chip.dataset.url;
    el.clearUrlBtn.classList.add("visible");
    fetchVideoInfo(chip.dataset.url);
  });
});

el.resetStudioBtn.addEventListener("click", () => {
  el.studioCard.classList.remove("open");
  el.urlInput.value = "";
  el.clearUrlBtn.classList.remove("visible");
  el.urlInput.focus();
});

el.rangeStart.addEventListener("input", () => {
  let val = Number(el.rangeStart.value);
  if (val >= state.end) val = Math.max(0, state.end - 1);
  state.start = val;
  syncRangeUI();
  if (state.ytPlayer && state.ytReady) state.ytPlayer.seekTo(val, true);
});

el.rangeEnd.addEventListener("input", () => {
  let val = Number(el.rangeEnd.value);
  if (val <= state.start) val = Math.min(state.duration, state.start + 1);
  state.end = val;
  syncRangeUI();
  if (state.ytPlayer && state.ytReady) state.ytPlayer.seekTo(Math.max(0, val - 2), true);
});

el.startText.addEventListener("change", () => {
  const parsed = parseTime(el.startText.value);
  if (parsed !== null && parsed < state.end) {
    state.start = Math.max(0, parsed);
  }
  syncRangeUI();
});

el.endText.addEventListener("change", () => {
  const parsed = parseTime(el.endText.value);
  if (parsed !== null && parsed > state.start) {
    state.end = Math.min(state.duration, parsed);
  }
  syncRangeUI();
});

document.querySelectorAll(".nudge-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const delta = Number(btn.dataset.delta);
    if (btn.dataset.target === "start") {
      state.start = Math.max(0, Math.min(state.end - 1, state.start + delta));
    } else {
      state.end = Math.min(state.duration, Math.max(state.start + 1, state.end + delta));
    }
    syncRangeUI();
  });
});

el.setStartCurrentBtn.addEventListener("click", () => {
  if (state.ytPlayer && state.ytReady) {
    const t = Math.floor(state.ytPlayer.getCurrentTime());
    if (t < state.end) {
      state.start = t;
      syncRangeUI();
    }
  }
});

el.setEndCurrentBtn.addEventListener("click", () => {
  if (state.ytPlayer && state.ytReady) {
    const t = Math.ceil(state.ytPlayer.getCurrentTime());
    if (t > state.start) {
      state.end = Math.min(state.duration, t);
      syncRangeUI();
    }
  }
});

el.previewClipBtn.addEventListener("click", () => {
  if (!state.ytPlayer || !state.ytReady) return;
  if (state.previewTimer) clearInterval(state.previewTimer);
  state.ytPlayer.seekTo(state.start, true);
  state.ytPlayer.playVideo();
  state.previewTimer = setInterval(() => {
    if (state.ytPlayer.getCurrentTime() >= state.end) {
      state.ytPlayer.pauseVideo();
      clearInterval(state.previewTimer);
    }
  }, 250);
});

el.formatPills.addEventListener("click", (e) => {
  const pill = e.target.closest(".format-pill");
  if (pill) selectFormat(pill.dataset.fmt);
});

document.querySelectorAll("[data-pick-fmt]").forEach((card) => {
  card.addEventListener("click", () => {
    selectFormat(card.dataset.pickFmt);
    document.getElementById("top").scrollIntoView({ behavior: "smooth" });
    el.urlInput.focus();
  });
});

document.querySelectorAll(".faq-q").forEach((btn) => {
  btn.addEventListener("click", () => {
    btn.closest(".faq-item").classList.toggle("open");
  });
});

el.createClipBtn.addEventListener("click", createClip);

// Initialize
loadSavedClips();
