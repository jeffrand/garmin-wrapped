(() => {
  const landingView = document.getElementById("landing-view");
  const wrappedView = document.getElementById("wrapped-view");
  const authCard = document.getElementById("auth-card");
  const progressCard = document.getElementById("progress-card");

  const syncForm = document.getElementById("sync-form");
  const emailInput = document.getElementById("email");
  const passwordInput = document.getElementById("password");
  const forceRefreshInput = document.getElementById("force-refresh");
  const togglePasswordBtn = document.getElementById("toggle-password");
  const formError = document.getElementById("form-error");
  const demoBtn = document.getElementById("demo-btn");

  const progressTitle = document.getElementById("progress-title");
  const progressMessage = document.getElementById("progress-message");
  const progressFill = document.getElementById("progress-fill");
  const progressBarWrap = document.getElementById("progress-bar-wrap");
  const progressError = document.getElementById("progress-error");
  const resetSyncBtn = document.getElementById("reset-sync-btn");

  const mfaForm = document.getElementById("mfa-form");
  const mfaCodeInput = document.getElementById("mfa-code");

  const storyFrame = document.querySelector(".story-frame");
  const storyProgress = document.getElementById("story-progress");
  const storyMeta = document.getElementById("story-meta");
  const demoPill = document.getElementById("demo-pill");
  const slideStage = document.getElementById("slide-stage");
  const slideCounter = document.getElementById("slide-counter");
  const prevBtn = document.getElementById("prev-slide");
  const nextBtn = document.getElementById("next-slide");
  const hudUnitsBtn = document.getElementById("hud-units-btn");
  const hudShareBtn = document.getElementById("hud-share-btn");
  const hudHomeBtn = document.getElementById("hud-home-btn");
  const toastEl = document.getElementById("toast");
  const themeColorMeta = document.getElementById("theme-color-meta");

  const SLIDE_THEME_COLORS = {
    intro: "#0066b2",
    sport_dna: "#005f99",
    prs: "#ff5e3a",
    sport_highlights: "#0077b6",
    locations: "#0077b6",
    second_home: "#0284c7",
    away_moments: "#1d4ed8",
    rhythm: "#0077b6",
    heatmaps: "#005f73",
    streaks: "#00a878",
    steps: "#0284c7",
    hr_zones: "#be123c",
    pace_zones: "#0369a1",
    power_zones: "#4338ca",
    recovery: "#2563eb",
    readiness: "#0f766e",
    quirky_awards: "#ec4899",
    yoy: "#0d9488",
    finale: "#004e89",
  };

  function setBrowserThemeColor(hex) {
    if (themeColorMeta) themeColorMeta.setAttribute("content", hex);
  }

  const privacyDialog = document.getElementById("privacy-dialog");
  const openPrivacyTop = document.getElementById("open-privacy-top");
  const openPrivacyInline = document.getElementById("open-privacy-inline");
  const closePrivacy = document.getElementById("close-privacy");
  const closePrivacyOk = document.getElementById("close-privacy-ok");

  function showPrivacyDialog() {
    if (privacyDialog && typeof privacyDialog.showModal === "function") {
      privacyDialog.showModal();
    }
  }
  function hidePrivacyDialog() {
    if (privacyDialog && privacyDialog.open) {
      privacyDialog.close();
    }
  }
  if (openPrivacyTop) openPrivacyTop.addEventListener("click", showPrivacyDialog);
  if (openPrivacyInline) openPrivacyInline.addEventListener("click", showPrivacyDialog);
  if (closePrivacy) closePrivacy.addEventListener("click", hidePrivacyDialog);
  if (closePrivacyOk) closePrivacyOk.addEventListener("click", hidePrivacyDialog);
  if (privacyDialog) {
    privacyDialog.addEventListener("click", (e) => {
      if (e.target === privacyDialog) hidePrivacyDialog();
    });
  }

  let activeJobId = null;
  let activeEventSource = null;
  let currentReport = null;
  let currentSlideIdx = 0;
  let selectedSportHighlightIdx = 0;
  const urlUnitsParam = new URLSearchParams(window.location.search).get("units");
  let unitSystem =
    urlUnitsParam === "metric"
      ? "metric"
      : urlUnitsParam === "imperial"
      ? "imperial"
      : localStorage.getItem("gw_units") === "metric"
      ? "metric"
      : "imperial";
  let toastTimer = null;

  const KM_TO_MI = 0.621371;
  const M_TO_FT = 3.28084;
  const M_TO_YD = 1.09361;

  function isImperial() {
    return unitSystem === "imperial";
  }

  function syncUnitsButton() {
    if (!hudUnitsBtn) return;
    hudUnitsBtn.textContent = isImperial() ? "mi" : "km";
    hudUnitsBtn.setAttribute("aria-pressed", String(isImperial()));
    hudUnitsBtn.setAttribute(
      "aria-label",
      isImperial() ? "Units: Imperial (tap for Metric)" : "Units: Metric (tap for Imperial)"
    );
  }
  syncUnitsButton();

  function fmtDistance(km, decimals = 1) {
    const n = Number(km) || 0;
    if (isImperial()) {
      const mi = n * KM_TO_MI;
      return `${mi.toLocaleString(undefined, { maximumFractionDigits: decimals, minimumFractionDigits: decimals === 0 ? 0 : 1 })} mi`;
    }
    return `${n.toLocaleString(undefined, { maximumFractionDigits: decimals, minimumFractionDigits: decimals === 0 ? 0 : 1 })} km`;
  }

  function fmtElevation(meters) {
    const n = Number(meters) || 0;
    if (isImperial()) {
      return `${Math.round(n * M_TO_FT).toLocaleString()} ft`;
    }
    return `${Math.round(n).toLocaleString()} m`;
  }

  /**
   * Converts metric unit strings (km, m, /km, km/h, °C (°F)) to imperial when toggled.
   * Safe to run on both newly generated and previously cached reports.
   */
  function convertUnitText(str, { isWaterOrRow = false } = {}) {
    const raw = String(str ?? "");
    if (!isImperial()) return raw;

    // Pace: "4:52 /km" -> "7:50 /mi"
    let out = raw.replace(/(\d+):(\d{2})\s*\/km/gi, (_, m, s) => {
      const totalSec = (Number(m) * 60 + Number(s)) / KM_TO_MI;
      const pm = Math.floor(totalSec / 60);
      const ps = Math.round(totalSec % 60);
      return ps === 60 ? `${pm + 1}:00 /mi` : `${pm}:${String(ps).padStart(2, "0")} /mi`;
    });

    // Speed: "32.3 km/h" -> "20.1 mph"
    out = out.replace(/([\d,]+(?:\.\d+)?)\s*km\/h/gi, (_, num) => {
      const v = parseFloat(num.replace(/,/g, "")) * KM_TO_MI;
      return `${v.toFixed(1)} mph`;
    });

    // Distance in km: "73.6 km" -> "45.7 mi"
    out = out.replace(/([\d,]+(?:\.\d+)?)\s*km\b/gi, (_, num) => {
      const hasDec = num.includes(".");
      const v = parseFloat(num.replace(/,/g, "")) * KM_TO_MI;
      return `${v.toLocaleString(undefined, { maximumFractionDigits: hasDec ? 1 : 0 })} mi`;
    });

    // Distance/elevation in meters: "1,261 m" -> "4,137 ft" (or "yd" for swim/row)
    out = out.replace(/([\d,]+(?:\.\d+)?)\s*m\b(?!in|i\b|ph)/gi, (_, num) => {
      const val = parseFloat(num.replace(/,/g, ""));
      if (isWaterOrRow) {
        return `${Math.round(val * M_TO_YD).toLocaleString()} yd`;
      }
      return `${Math.round(val * M_TO_FT).toLocaleString()} ft`;
    });

    // Temperature: "1.5°C (35°F)" -> "35°F (1.5°C)"
    out = out.replace(/(-?\d+(?:\.\d+)?°C)\s*\((-?\d+(?:\.\d+)?°F)\)/g, "$2 ($1)");

    return out;
  }

  window.convertGarminUnitText = convertUnitText;
  window.getGarminUnitSystem = () => unitSystem;

  // ---------- Helpers ----------
  function trackClientEvent(eventType, shareId = null) {
    try {
      fetch("/api/events", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ event_type: eventType, share_id: shareId }),
        keepalive: true,
      }).catch(() => {});
    } catch {
      // non-blocking analytics
    }
  }

  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toastEl.hidden = true;
    }, 2800);
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function navigateTransition(updateDOM, direction) {
    if (!document.startViewTransition) {
      updateDOM();
      return;
    }
    try {
      document.startViewTransition({
        update: updateDOM,
        types: [direction],
      });
    } catch {
      updateDOM();
    }
  }

  // ---------- Password Show/Hide Toggle ----------
  togglePasswordBtn.addEventListener("click", () => {
    const isHidden = passwordInput.type === "password";
    passwordInput.type = isHidden ? "text" : "password";
    togglePasswordBtn.textContent = isHidden ? "Hide" : "Show";
    togglePasswordBtn.setAttribute("aria-label", isHidden ? "Hide password" : "Show password");
    togglePasswordBtn.setAttribute("aria-pressed", String(isHidden));
  });

  // ---------- Auth & Background Job Flow ----------
  function enterProgressMode(title, msg) {
    authCard.hidden = true;
    progressCard.hidden = false;
    progressError.hidden = true;
    resetSyncBtn.hidden = true;
    mfaForm.hidden = true;
    progressTitle.textContent = title;
    progressMessage.textContent = msg;
    updateProgressBar(8);
  }

  function resetToAuth() {
    if (activeEventSource) {
      activeEventSource.close();
      activeEventSource = null;
    }
    activeJobId = null;
    progressCard.hidden = true;
    authCard.hidden = false;
    formError.hidden = true;
  }

  function updateProgressBar(pct) {
    const clamped = Math.max(5, Math.min(100, Number(pct) || 0));
    progressFill.style.width = `${clamped}%`;
    progressBarWrap.setAttribute("aria-valuenow", String(clamped));
  }

  function subscribeToJob(jobId) {
    activeJobId = jobId;
    if (activeEventSource) activeEventSource.close();
    const es = new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/events`);
    activeEventSource = es;

    es.onmessage = async (event) => {
      let data;
      try {
        data = JSON.parse(event.data);
      } catch {
        return;
      }
      updateProgressBar(data.progress);
      if (data.message) progressMessage.textContent = data.message;

      if (data.status === "mfa_required") {
        progressTitle.textContent = "2-Step Verification Required";
        mfaForm.hidden = false;
        mfaCodeInput.value = "";
        mfaCodeInput.focus();
      } else if (data.status === "ready" && data.wrapped_id) {
        es.close();
        activeEventSource = null;
        progressTitle.textContent = "All set! Opening your Wrapped…";
        await loadWrapped(data.wrapped_id, true);
      } else if (data.status === "error") {
        es.close();
        activeEventSource = null;
        progressTitle.textContent = "Sync paused";
        progressError.textContent = data.error || "Unable to complete Garmin sync.";
        progressError.hidden = false;
        mfaForm.hidden = true;
        resetSyncBtn.hidden = false;
      }
    };

    es.onerror = () => {
      // Fallback poll if SSE drops temporarily
      if (!activeJobId) return;
      setTimeout(async () => {
        if (!activeJobId) return;
        try {
          const res = await fetch(`/api/jobs/${encodeURIComponent(activeJobId)}`);
          if (!res.ok) return;
          const data = await res.json();
          if (data.status === "ready" && data.wrapped_id) {
            es.close();
            await loadWrapped(data.wrapped_id, true);
          }
        } catch {
          // ignore
        }
      }, 1200);
    };
  }

  syncForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    formError.hidden = true;

    const email = emailInput.value.trim();
    const password = passwordInput.value;
    const forceRefresh = Boolean(forceRefreshInput && forceRefreshInput.checked);
    if (!email || !password) {
      formError.textContent = "Please enter both your Garmin Connect email and password.";
      formError.hidden = false;
      return;
    }

    enterProgressMode("Checking saved Wrapped…", "Verifying credentials and checking for a cached report…");
    // Clear password field immediately after capture
    passwordInput.value = "";

    try {
      const res = await fetch("/api/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password, force_refresh: forceRefresh }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "Could not start background sync.");
      }
      const data = await res.json();
      if (data.cached && data.wrapped_id) {
        updateProgressBar(100);
        await loadWrapped(data.wrapped_id, true);
        showToast("Loaded your saved Wrapped instantly!");
        return;
      }
      subscribeToJob(data.job_id);
    } catch (err) {
      progressError.textContent = err.message;
      progressError.hidden = false;
      resetSyncBtn.hidden = false;
    }
  });

  mfaForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!activeJobId) return;
    const code = mfaCodeInput.value.trim();
    if (!code) return;
    mfaForm.hidden = true;
    progressTitle.textContent = "Verifying MFA code…";
    try {
      const res = await fetch(`/api/sync/${encodeURIComponent(activeJobId)}/mfa`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "Invalid MFA code.");
      }
    } catch (err) {
      progressError.textContent = err.message;
      progressError.hidden = false;
      resetSyncBtn.hidden = false;
    }
  });

  demoBtn.addEventListener("click", async () => {
    enterProgressMode("Building Demo Garmin Wrapped…", "Queuing realistic 2-year athlete dataset…");
    try {
      const res = await fetch("/api/demo", { method: "POST" });
      if (!res.ok) throw new Error("Failed to launch demo job.");
      const { job_id } = await res.json();
      subscribeToJob(job_id);
    } catch (err) {
      progressError.textContent = err.message;
      progressError.hidden = false;
      resetSyncBtn.hidden = false;
    }
  });

  resetSyncBtn.addEventListener("click", resetToAuth);

  function buildCurrentShareUrl({ includeSlide = true } = {}) {
    if (!currentReport || !currentReport.share_id) return window.location.href;
    const params = new URLSearchParams();
    const slide = (currentReport.slides || [])[currentSlideIdx];
    if (includeSlide && slide && slide.id && slide.id !== "intro" && slide.id !== "finale") {
      params.set("slide", slide.id);
    }
    if (!isImperial()) {
      params.set("units", "metric");
    }
    const qs = params.toString();
    return `${window.location.origin}/w/${encodeURIComponent(currentReport.share_id)}${qs ? `?${qs}` : ""}`;
  }

  function syncBrowserUrl() {
    if (!currentReport || !currentReport.share_id) return;
    const full = buildCurrentShareUrl({ includeSlide: true });
    const rel = full.replace(window.location.origin, "");
    window.history.replaceState({ shareId: currentReport.share_id }, "", rel);
  }

  // ---------- Wrapped Story Loader & Renderer ----------
  async function loadWrapped(shareId, pushHistory = false, initialSlideId = null) {
    const res = await fetch(`/api/wrapped/${encodeURIComponent(shareId)}`);
    if (!res.ok) {
      showToast("That Wrapped link was not found.");
      landingView.hidden = false;
      wrappedView.hidden = true;
      resetToAuth();
      return;
    }
    currentReport = await res.json();
    const slides = currentReport.slides || [];
    const foundIdx = initialSlideId ? slides.findIndex((s) => s.id === initialSlideId) : -1;
    currentSlideIdx = foundIdx >= 0 ? foundIdx : 0;

    if (pushHistory) {
      const full = buildCurrentShareUrl({ includeSlide: true });
      window.history.pushState({ shareId }, "", full.replace(window.location.origin, ""));
    }

    storyMeta.textContent = `GARMIN WRAPPED • ${currentReport.year}`;
    demoPill.hidden = !currentReport.is_demo;

    landingView.hidden = true;
    wrappedView.hidden = false;
    renderSlide("forward", false);
  }

  function renderProgressSegments() {
    const slides = currentReport.slides || [];
    storyProgress.innerHTML = slides
      .map((_, i) => {
        const cls = i < currentSlideIdx ? "seg done" : i === currentSlideIdx ? "seg active" : "seg";
        return `<button type="button" class="${cls}" data-idx="${i}" aria-label="Go to slide ${i + 1}"></button>`;
      })
      .join("");
    storyProgress.querySelectorAll(".seg").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = Number(btn.dataset.idx);
        if (target === currentSlideIdx) return;
        const dir = target > currentSlideIdx ? "forward" : "backward";
        currentSlideIdx = target;
        renderSlide(dir, true);
      });
    });
  }

  function buildScoreLineSvg(series, accentColor = "#FFD166", gradId = "scoreGrad") {
    const valid = (series || []).map((p, i) => ({ ...p, i })).filter((p) => p.score != null);
    if (valid.length < 2) return "";
    const W = 420;
    const H = 128;
    const padL = 24;
    const padR = 14;
    const padT = 18;
    const padB = 24;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;

    const scores = valid.map((p) => p.score);
    const minS = Math.max(0, Math.min(...scores) - 8);
    const maxS = Math.min(100, Math.max(...scores) + 6);
    const span = Math.max(10, maxS - minS);

    const pts = valid.map((p) => {
      const x = padL + (p.i / Math.max(series.length - 1, 1)) * plotW;
      const y = padT + (1 - (p.score - minS) / span) * plotH;
      return { ...p, x, y };
    });

    const peak = pts.reduce((a, b) => (b.score > a.score ? b : a), pts[0]);
    const poly = pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
    const area = `M ${pts[0].x.toFixed(1)},${(H - padB).toFixed(1)} ` +
      pts.map((p) => `L ${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ") +
      ` L ${pts[pts.length - 1].x.toFixed(1)},${(H - padB).toFixed(1)} Z`;

    const labels = (series || [])
      .map((p, i) => {
        const x = padL + (i / Math.max(series.length - 1, 1)) * plotW;
        return `<text x="${x.toFixed(1)}" y="${H - 6}" text-anchor="middle" fill="rgba(255,255,255,0.82)" font-size="10" font-weight="700">${escapeHtml(p.month[0])}</text>`;
      })
      .join("");

    const dots = pts
      .map((p) => {
        const isPeak = p === peak;
        return `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${isPeak ? 5 : 3}" fill="${isPeak ? accentColor : "#FFFFFF"}">
          <title>${escapeHtml(p.month)}: ${escapeHtml(p.score)}/100</title>
        </circle>`;
      })
      .join("");

    return `
      <svg class="line-chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Monthly score trend">
        <defs>
          <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${accentColor}" stop-opacity="0.45"/>
            <stop offset="100%" stop-color="${accentColor}" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        <line x1="${padL}" y1="${padT}" x2="${W - padR}" y2="${padT}" stroke="rgba(255,255,255,0.16)" stroke-dasharray="3,4"/>
        <line x1="${padL}" y1="${padT + plotH / 2}" x2="${W - padR}" y2="${padT + plotH / 2}" stroke="rgba(255,255,255,0.16)" stroke-dasharray="3,4"/>
        <text x="2" y="${padT + 4}" fill="rgba(255,255,255,0.72)" font-size="9" font-weight="700">${Math.round(maxS)}</text>
        <text x="2" y="${H - padB}" fill="rgba(255,255,255,0.72)" font-size="9" font-weight="700">${Math.round(minS)}</text>
        <path d="${area}" fill="url(#${gradId})"/>
        <polyline points="${poly}" fill="none" stroke="${accentColor}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
        ${dots}
        <text x="${Math.min(W - 44, Math.max(36, peak.x)).toFixed(1)}" y="${Math.max(12, peak.y - 8).toFixed(1)}" text-anchor="middle" fill="${accentColor}" font-size="10" font-weight="800">${peak.month} ${peak.score}</text>
        ${labels}
      </svg>`;
  }

  function renderSlideHtml(slide) {
    switch (slide.id) {
      case "intro": {
        const primaryDist = isImperial()
          ? `${Number(slide.total_miles ?? slide.total_km * KM_TO_MI).toLocaleString(undefined, { maximumFractionDigits: 1 })} mi`
          : `${Number(slide.total_km).toLocaleString()} km`;
        const secondaryDist = isImperial()
          ? `${Number(slide.total_km).toLocaleString()} km`
          : `${Number(slide.total_miles ?? slide.total_km * KM_TO_MI).toLocaleString(undefined, { maximumFractionDigits: 1 })} miles`;
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.athlete_name)},<br>${escapeHtml(slide.title)}</h1>
          <div class="big-metric">${escapeHtml(slide.total_activities)} <span style="font-size:0.42em;font-weight:700">activities</span></div>
          <div class="glass-grid">
            <div class="glass-tile">
              <div class="tile-val">${escapeHtml(slide.total_hours)} hrs</div>
              <div class="tile-label">Active Time</div>
            </div>
            <div class="glass-tile">
              <div class="tile-val">${escapeHtml(primaryDist)}</div>
              <div class="tile-label">${escapeHtml(secondaryDist)}</div>
            </div>
          </div>
          <div class="callout-banner">🗺️ ${escapeHtml(slide.comparison)}</div>
          <div class="swipe-hint">← Swipe or tap Next to explore →</div>
        `;
      }

      case "sport_dna": {
        const arch = slide.archetype || {};
        const rows = (slide.breakdown || [])
          .slice(0, 5)
          .map(
            (s) => `
            <div class="sport-row">
              <div class="sport-row-head">
                <span>${escapeHtml(s.emoji)} ${escapeHtml(s.label)}</span>
                <span>${escapeHtml(s.count)} (${escapeHtml(s.pct)}%)</span>
              </div>
              <div class="bar-bg"><div class="bar-fill" style="width:${Math.max(6, s.pct)}%"></div></div>
            </div>`
          )
          .join("");
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(arch.emoji)} ${escapeHtml(arch.title)}</h1>
          <p class="slide-sub">${escapeHtml(arch.tagline)}</p>
          <div class="sport-list">${rows}</div>
        `;
      }

      case "prs": {
        const tiles = (slide.items || [])
          .map(
            (it) => `
            <div class="glass-tile">
              <div class="tile-label">${escapeHtml(it.emoji)} ${escapeHtml(it.label)}</div>
              <div class="tile-val">${escapeHtml(convertUnitText(it.value))}</div>
              <div class="tile-sub">${escapeHtml(it.sub)}</div>
            </div>`
          )
          .join("");
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          <div class="callout-banner">⛰️ Total climb: ${escapeHtml(fmtElevation(slide.total_elevation_m))} — ${escapeHtml(convertUnitText(slide.elevation_comparison))}</div>
          <div class="glass-grid">${tiles}</div>
        `;
      }

      case "rhythm": {
        const months = slide.months || [];
        const maxHrs = Math.max(1, ...months.map((m) => m.hours));
        const bars = months
          .map((m) => {
            const hPct = Math.max(8, Math.round((m.hours / maxHrs) * 100));
            const peakCls = m.month === slide.peak_month ? "m-bar peak" : "m-bar";
            return `
              <div class="m-col" title="${escapeHtml(m.month)}: ${escapeHtml(m.hours)} hrs (${escapeHtml(m.count)} sessions)">
                <div class="${peakCls}" style="height:${hPct}%"></div>
                <span class="m-lbl">${escapeHtml(m.month[0])}</span>
              </div>`;
          })
          .join("");
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          <p class="slide-sub">Peak month: <strong>${escapeHtml(slide.peak_month)}</strong> (${escapeHtml(slide.peak_month_hours)} hrs) • Favorite day: <strong>${escapeHtml(slide.favorite_day)}</strong></p>
          <div class="month-chart" aria-label="Monthly training hours">${bars}</div>
          <div class="glass-grid">
            <div class="glass-tile">
              <div class="tile-val">${escapeHtml(slide.peak_month)}</div>
              <div class="tile-label">Biggest Month</div>
            </div>
            <div class="glass-tile">
              <div class="tile-val">${escapeHtml(slide.favorite_day)}</div>
              <div class="tile-label">Go-To Training Day</div>
            </div>
          </div>
        `;
      }

      case "streaks":
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          <div class="big-metric">${escapeHtml(slide.longest_streak)} <span style="font-size:0.42em;font-weight:700">day streak</span></div>
          <p class="slide-sub">Longest unbroken run: <strong>${escapeHtml(slide.streak_window)}</strong></p>
          <div class="glass-grid">
            <div class="glass-tile">
              <div class="tile-val">${escapeHtml(slide.pct_of_year)}%</div>
              <div class="tile-label">Of the Year Active</div>
            </div>
            <div class="glass-tile">
              <div class="tile-val">${escapeHtml(slide.best_week_sessions)}</div>
              <div class="tile-label">Best Week Sessions</div>
            </div>
          </div>
        `;

      case "steps":
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          <div class="big-metric">${(slide.total_steps / 1e6).toFixed(2)}M <span style="font-size:0.4em;font-weight:700">steps</span></div>
          <div class="glass-grid">
            <div class="glass-tile">
              <div class="tile-val">${Number(slide.avg_steps).toLocaleString()}</div>
              <div class="tile-label">Daily Average</div>
            </div>
            <div class="glass-tile">
              <div class="tile-val">${Number(slide.best_day_steps).toLocaleString()}</div>
              <div class="tile-label">Best Day (${escapeHtml(slide.best_day_date)})</div>
            </div>
          </div>
          <div class="callout-banner">🌍 ${escapeHtml(slide.fun_fact)}</div>
        `;

      case "sport_highlights": {
        const sports = slide.sports || [];
        const safeIdx = Math.min(selectedSportHighlightIdx, Math.max(0, sports.length - 1));
        const active = sports[safeIdx] || sports[0];
        const isWaterOrRow = active && (active.key === "swimming" || active.key === "rowing");
        const tabs = sports
          .map(
            (s, i) => `
            <button type="button" class="sport-tab${i === safeIdx ? " active" : ""}" data-sport-idx="${i}">
              ${escapeHtml(s.emoji)} ${escapeHtml(s.label)} (${escapeHtml(s.count)})
            </button>`
          )
          .join("");
        const tiles = (active?.highlights || [])
          .map(
            (h) => `
            <div class="glass-tile">
              <div class="tile-label">${escapeHtml(h.label)}</div>
              <div class="tile-val">${escapeHtml(convertUnitText(h.value, { isWaterOrRow }))}</div>
              <div class="tile-sub">${escapeHtml(convertUnitText(h.sub, { isWaterOrRow }))}</div>
            </div>`
          )
          .join("");
        const totalHrs = active ? Number(active.total_hours || 0) : 0;
        const totalKm = active ? Number(active.total_km || 0) : 0;
        const summaryParts = [];
        if (totalKm > 0) {
          summaryParts.push(`<strong>${escapeHtml(fmtDistance(totalKm, 1))}</strong>`);
        }
        summaryParts.push(`<strong>${escapeHtml(totalHrs)} hrs</strong>`);
        const summaryBanner = active
          ? `<div class="callout-banner">${escapeHtml(active.emoji)} ${escapeHtml(active.label)} Totals: ${summaryParts.join(" • ")} across ${escapeHtml(active.count)} sessions</div>`
          : "";
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          <div class="sport-tabs" role="tablist" aria-label="Popular sports">${tabs}</div>
          ${summaryBanner}
          <div class="glass-grid">${tiles}</div>
        `;
      }

      case "locations": {
        const home = slide.home_turf || {};
        const farthest = slide.farthest_spot;
        const away = slide.away_spots || [];
        const awayHtml = away.length
          ? `<div class="away-list">
              ${away
                .map((s) => {
                  const distBadge =
                    s.distance_from_home_km != null && s.distance_from_home_km > 0
                      ? `<span class="away-dist">✈️ ${escapeHtml(fmtDistance(s.distance_from_home_km, 0))} away</span>`
                      : `<span class="away-dist">${escapeHtml(s.count)}×</span>`;
                  return `
                    <div class="away-item">
                      <div class="away-left">
                        <span class="away-emoji">${escapeHtml(s.emoji)}</span>
                        <div>
                          <strong>${escapeHtml(s.name)}</strong>
                          <small>${escapeHtml(s.count)} session${s.count === 1 ? "" : "s"} • ${escapeHtml(s.highlight_activity)}</small>
                        </div>
                      </div>
                      ${distBadge}
                    </div>`;
                })
                .join("")}
            </div>`
          : `<div class="callout-banner">🏡 Every GPS workout was logged right on your home turf!</div>`;

        const farthestBanner = farthest && farthest.distance_from_home_km
          ? `<div class="callout-banner">🌍 Farthest from home: <strong>${escapeHtml(farthest.name)}</strong> (${escapeHtml(fmtDistance(farthest.distance_from_home_km, 0))} away)</div>`
          : "";

        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)} • ${escapeHtml(slide.places_explored)} PLACE${slide.places_explored === 1 ? "" : "S"}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          <div class="home-turf-card">
            <div class="home-turf-top">
              <span>📍 HOME TURF (NORMAL AREA)</span>
              <span>${escapeHtml(home.pct)}% OF GPS WORKOUTS</span>
            </div>
            <div class="home-turf-name">${escapeHtml(home.name)}</div>
            <div style="font-size:0.84rem;opacity:0.92">${escapeHtml(home.count)} sessions • ${escapeHtml(fmtDistance(home.km, 1))} logged</div>
          </div>
          ${farthestBanner}
          ${away.length ? `<div style="font-size:0.74rem;font-weight:800;letter-spacing:0.08em;opacity:0.88">✈️ VACATION &amp; AWAY ADVENTURES</div>` : ""}
          ${awayHtml}
        `;
      }

      case "second_home": {
        const sb = slide.second_base;
        const passport = (slide.passport || [])
          .map(
            (p) => `
            <span class="passport-stamp${p.is_home ? " home" : ""}">
              ${p.is_home ? "🏡" : "✈️"} ${escapeHtml(p.region)} <small>${escapeHtml(p.count)}×</small>
            </span>`
          )
          .join("");

        const sbCard = sb
          ? `
          <div class="home-turf-card">
            <div class="home-turf-top">
              <span>🏖️ #1 AWAY HUB${sb.month_window ? ` • ${escapeHtml(sb.month_window.toUpperCase())}` : ""}</span>
              <span>${sb.distance_from_home_km ? `${escapeHtml(fmtDistance(sb.distance_from_home_km, 0))} AWAY` : "SECOND BASE"}</span>
            </div>
            <div class="home-turf-name">${escapeHtml(sb.name)}</div>
            <div style="font-size:0.86rem;opacity:0.94">
              <strong>${escapeHtml(sb.count)} workouts</strong> • ${escapeHtml(sb.hours)} hrs • ${escapeHtml(fmtDistance(sb.km, 1))}
            </div>
            <div style="font-size:0.78rem;opacity:0.86;margin-top:4px">Go-to sport there: ${escapeHtml(sb.top_sport)}</div>
          </div>`
          : `<div class="callout-banner">🗺️ You spread your away workouts across ${escapeHtml(slide.region_count)} different regions!</div>`;

        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          ${sbCard}
          <div style="font-size:0.74rem;font-weight:800;letter-spacing:0.08em;opacity:0.88">🛂 WORKOUT PASSPORT (${escapeHtml(slide.region_count)} REGION${slide.region_count === 1 ? "" : "S"})</div>
          <div class="passport-grid">${passport}</div>
        `;
      }

      case "away_moments": {
        const tiles = (slide.items || [])
          .map(
            (it) => `
            <div class="glass-tile">
              <div class="tile-label">${escapeHtml(it.emoji)} ${escapeHtml(it.label)}</div>
              <div class="tile-val">${escapeHtml(convertUnitText(it.value))}</div>
              <div class="tile-sub">${escapeHtml(it.sub)}</div>
            </div>`
          )
          .join("");
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          <div class="callout-banner">🧳 Logged ${escapeHtml(slide.away_sessions)} away workouts totaling ${escapeHtml(fmtDistance(slide.total_away_km, 1))} outside your home turf.</div>
          <div class="glass-grid">${tiles}</div>
        `;
      }

      case "heatmaps": {
        const daily = slide.daily || { cells: [] };
        const wd = slide.weekday || { slots: [], rows: [] };
        const calCells = (daily.cells || [])
          .map((c) => {
            const cls = c.level > 0 ? `cal-cell l${c.level}` : "cal-cell";
            return `<div class="${cls}" title="${escapeHtml(c.date)}: ${escapeHtml(c.mins)} min"></div>`;
          })
          .join("");

        const slotShortMap = { Morning: "AM", Midday: "Noon", Evening: "PM", Night: "Late" };
        const wdHeaders = `<span class="wd-col-hdr"></span>` +
          (wd.slots || []).map((s) => `<span class="wd-col-hdr">${escapeHtml(slotShortMap[s] || s.slice(0, 4))}</span>`).join("") +
          `<span class="wd-col-hdr">Hrs</span>`;

        const wdRows = (wd.rows || [])
          .map((r) => {
            const cells = (r.cells || [])
              .map((c) => {
                const cls = c.level > 0 ? `wd-cell l${c.level}` : "wd-cell";
                return `<div class="${cls}" title="${escapeHtml(r.full_day)} ${escapeHtml(c.slot)}: ${escapeHtml(c.mins)} min (${escapeHtml(c.count)} sessions)">${c.count || "·"}</div>`;
              })
              .join("");
            return `<span>${escapeHtml(r.day)}</span>${cells}<span class="wd-hrs">${escapeHtml(r.total_hours)}h</span>`;
          })
          .join("");

        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          <div class="hm-card">
            <div class="hm-head">
              <span>📅 Workout Time per Day</span>
              <span class="hm-sub">Peak: ${escapeHtml(daily.best_day_mins)}m (${escapeHtml(daily.best_day_date)}) • Avg active: ${escapeHtml(daily.avg_active_mins)}m</span>
            </div>
            <div class="cal-heatmap-scroll" tabindex="0" role="region" aria-label="Scrollable daily workout minutes calendar heatmap">
              <div class="cal-heatmap">${calCells}</div>
            </div>
            <div class="hm-legend">
              <span>Less</span>
              <i class="cal-cell"></i><i class="cal-cell l1"></i><i class="cal-cell l2"></i><i class="cal-cell l3"></i><i class="cal-cell l4"></i>
              <span>More</span>
            </div>
          </div>
          <div class="hm-card">
            <div class="hm-head">
              <span>🗓️ Day of Week × Time of Day</span>
              <span class="hm-sub">Sweet spot: ${escapeHtml(wd.sweet_spot)}</span>
            </div>
            <div class="wd-matrix" aria-label="Day of week workout heatmap">${wdHeaders}${wdRows}</div>
          </div>
        `;
      }

      case "hr_zones":
      case "pace_zones":
      case "power_zones": {
        const zones = slide.zones || [];
        const maxPct = Math.max(10, ...zones.map((z) => z.pct || 0));
        const rows = zones
          .map((z) => {
            const rangeTxt =
              slide.id === "pace_zones"
                ? `<span class="zone-range">${escapeHtml(isImperial() ? z.range_imperial : z.range_metric)}</span>`
                : "";
            const rightStat =
              slide.id === "pace_zones" && z.km
                ? `${escapeHtml(z.hours)}h • ${escapeHtml(fmtDistance(z.km, 0))} (${escapeHtml(z.pct)}%)`
                : `${escapeHtml(z.hours)}h (${escapeHtml(z.pct)}%)`;
            const barW = Math.max(4, Math.round(((z.pct || 0) / maxPct) * 100));
            return `
              <div class="zone-row">
                <div class="zone-row-head">
                  <span class="zone-label-group">
                    <span class="zone-pill" style="background:${escapeHtml(z.color || "#FFFFFF")}">${escapeHtml(z.zone)}</span>
                    <span>${escapeHtml(z.name)}</span>
                    ${rangeTxt}
                  </span>
                  <span>${rightStat}</span>
                </div>
                <div class="zone-bar-bg">
                  <div class="zone-bar-fill" style="width:${barW}%;background:${escapeHtml(z.color || "#FFFFFF")}"></div>
                </div>
              </div>`;
          })
          .join("");
        const subline =
          slide.id === "hr_zones"
            ? `${escapeHtml(slide.total_hours)} total hours tracked across Heart Rate Zones 1–5.`
            : slide.id === "pace_zones"
            ? `${escapeHtml(slide.total_hours)} hrs across ${escapeHtml(slide.run_count)} runs.`
            : `${escapeHtml(slide.power_activities)} power-tracked sessions (${escapeHtml(slide.total_hours)} hrs total).`;
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          <p class="slide-sub">${subline}</p>
          <div class="zone-list">${rows}</div>
          <div class="callout-banner">💡 ${escapeHtml(slide.insight)}</div>
        `;
      }

      case "recovery": {
        const tiles = [];
        if (slide.avg_resting_hr != null) {
          tiles.push(`<div class="glass-tile"><div class="tile-val">${escapeHtml(slide.avg_resting_hr)} bpm</div><div class="tile-label">❤️ Avg Resting HR</div></div>`);
        }
        if (slide.peak_hr != null) {
          tiles.push(`<div class="glass-tile"><div class="tile-val">${escapeHtml(slide.peak_hr)} bpm</div><div class="tile-label">🔥 Peak Heart Rate</div><div class="tile-sub">${escapeHtml(slide.peak_hr_activity || "")}</div></div>`);
        }
        if (slide.avg_sleep_hours != null || slide.avg_sleep_score != null) {
          const val = slide.avg_sleep_score != null ? `${slide.avg_sleep_score}/100` : `${slide.avg_sleep_hours} hrs`;
          const sub = slide.avg_sleep_hours != null && slide.avg_sleep_score != null ? `${slide.avg_sleep_hours} hrs/night avg` : "";
          tiles.push(`<div class="glass-tile"><div class="tile-val">${escapeHtml(val)}</div><div class="tile-label">😴 Avg Sleep Score</div><div class="tile-sub">${escapeHtml(sub)}</div></div>`);
        }
        if (slide.avg_body_battery_high != null) {
          tiles.push(`<div class="glass-tile"><div class="tile-val">${escapeHtml(slide.avg_body_battery_high)} → ${escapeHtml(slide.avg_body_battery_low ?? "—")}</div><div class="tile-label">🔋 Body Battery</div></div>`);
        }
        const sleepSvg = buildScoreLineSvg(slide.sleep_score_series, "#FFD166", "sleepGrad");
        const sleepGraphBlock = sleepSvg
          ? `<div class="chart-card">
               <div class="chart-card-head">
                 <span>😴 Sleep Score Trend</span>
                 <span>${slide.best_sleep_point ? `Best: ${escapeHtml(slide.best_sleep_point.month)} (${escapeHtml(slide.best_sleep_point.score)})` : ""}</span>
               </div>
               ${sleepSvg}
             </div>`
          : "";
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          ${sleepGraphBlock}
          <div class="glass-grid">${tiles.join("")}</div>
        `;
      }

      case "readiness": {
        const dist = slide.distribution || { prime: 0, high: 0, moderate: 0, low: 0 };
        const total = Math.max(1, dist.prime + dist.high + dist.moderate + dist.low);
        const pPct = (dist.prime / total) * 100;
        const hPct = (dist.high / total) * 100;
        const mPct = (dist.moderate / total) * 100;
        const lPct = (dist.low / total) * 100;
        const readySvg = buildScoreLineSvg(slide.monthly_series, "#38F9D7", "readyGrad");
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          <div class="chart-card">
            <div class="chart-card-head">
              <span>⚡ Readiness Breakdown (${escapeHtml(slide.days_tracked)} days)</span>
            </div>
            <div class="readiness-stack" aria-label="Training readiness level distribution">
              <div class="r-seg-prime" style="width:${pPct}%" title="Prime: ${dist.prime}d"></div>
              <div class="r-seg-high" style="width:${hPct}%" title="High: ${dist.high}d"></div>
              <div class="r-seg-mod" style="width:${mPct}%" title="Moderate: ${dist.moderate}d"></div>
              <div class="r-seg-low" style="width:${lPct}%" title="Low: ${dist.low}d"></div>
            </div>
            <div class="readiness-legend">
              <span>💎 Prime<br>${dist.prime}d</span>
              <span>🟢 High<br>${dist.high}d</span>
              <span>🟡 Mod<br>${dist.moderate}d</span>
              <span>🔴 Low<br>${dist.low}d</span>
            </div>
          </div>
          ${readySvg ? `<div class="chart-card"><div class="chart-card-head"><span>📈 Monthly Readiness Score</span></div>${readySvg}</div>` : ""}
          <div class="glass-grid">
            <div class="glass-tile">
              <div class="tile-val">${slide.avg_workout_day ?? "—"}</div>
              <div class="tile-label">Avg on Workout Days</div>
            </div>
            <div class="glass-tile">
              <div class="tile-val">${slide.avg_rest_day ?? "—"}</div>
              <div class="tile-label">Avg on Rest Days</div>
            </div>
          </div>
          <div class="callout-banner">🧠 ${escapeHtml(slide.insight)}</div>
        `;
      }

      case "quirky_awards": {
        const items = (slide.awards || [])
          .map(
            (a) => `
            <div class="award-card">
              <div class="award-emoji">${escapeHtml(a.emoji)}</div>
              <div>
                <strong>${escapeHtml(a.badge)} — ${escapeHtml(convertUnitText(a.stat))}</strong>
                <span>${escapeHtml(a.detail)}</span>
              </div>
            </div>`
          )
          .join("");
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          <div class="award-list">${items}</div>
        `;
      }

      case "yoy": {
        const tiles = (slide.metrics || [])
          .map((m) => {
            const d = m.delta_pct;
            const sign = d != null && d > 0 ? "+" : "";
            const upCls = d != null && d >= 0 ? "delta-pill up" : "delta-pill";
            const badge = d != null ? `<span class="${upCls}">${sign}${d}% vs ${escapeHtml(slide.prev_year)}</span>` : "";
            let displayVal = `${Number(m.curr).toLocaleString()} ${m.unit}`.trim();
            if (isImperial() && m.unit === "km") {
              displayVal = fmtDistance(m.curr, 1);
            } else if (isImperial() && m.unit === "m") {
              displayVal = fmtElevation(m.curr);
            }
            return `
              <div class="glass-tile">
                <div class="tile-label">${escapeHtml(m.label)}</div>
                <div class="tile-val">${escapeHtml(displayVal)}</div>
                ${badge}
              </div>`;
          })
          .join("");
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <h1 class="slide-title">${escapeHtml(slide.title)}</h1>
          <p class="slide-sub">Comparing ${escapeHtml(slide.curr_year)} against ${escapeHtml(slide.prev_year)}.</p>
          <div class="glass-grid">${tiles}</div>
        `;
      }

      case "finale": {
        const arch = slide.archetype || {};
        const stats = (slide.headline_stats || [])
          .map((s) => `<div><strong>${escapeHtml(convertUnitText(s.value))}</strong><span>${escapeHtml(s.label)}</span></div>`)
          .join("");
        return `
          <div class="slide-kicker">${escapeHtml(slide.kicker)}</div>
          <div class="finale-poster">
            <div style="font-size:0.78rem;font-weight:800;letter-spacing:0.1em;opacity:0.86">${escapeHtml(slide.athlete_name)}</div>
            <h1 class="slide-title" style="margin-top:4px">${escapeHtml(arch.emoji)} ${escapeHtml(arch.title)}</h1>
            <div class="finale-stats">${stats}</div>
          </div>
          <div class="share-cta-row">
            <button type="button" id="copy-link-btn" class="share-btn solid">🔗 Copy Share Link</button>
            <button type="button" id="download-png-btn" class="share-btn outline">🖼️ Download PNG</button>
          </div>
        `;
      }

      default:
        return `<h1 class="slide-title">${escapeHtml(slide.title || "Garmin Wrapped")}</h1>`;
    }
  }

  function renderSlide(direction, animate) {
    const slides = currentReport.slides || [];
    const slide = slides[currentSlideIdx];
    if (!slide) return;

    const doUpdate = () => {
      storyFrame.dataset.theme = slide.id;
      setBrowserThemeColor(SLIDE_THEME_COLORS[slide.id] || "#007cc3");
      slideStage.innerHTML = renderSlideHtml(slide);
      slideStage.scrollTop = 0;
      renderProgressSegments();
      syncBrowserUrl();
      slideCounter.textContent = `${currentSlideIdx + 1} / ${slides.length}`;
      prevBtn.disabled = currentSlideIdx === 0;
      nextBtn.textContent = currentSlideIdx === slides.length - 1 ? "Replay ↺" : "Next →";

      const copyBtn = document.getElementById("copy-link-btn");
      if (copyBtn) copyBtn.addEventListener("click", () => handleShareLink({ includeSlide: false }));
      const pngBtn = document.getElementById("download-png-btn");
      if (pngBtn) {
        pngBtn.addEventListener("click", () => {
          trackClientEvent("share_png", currentReport?.share_id || null);
          window.downloadWrappedCard(currentReport);
          showToast("Preparing 1080×1920 PNG card…");
        });
      }
      slideStage.querySelectorAll(".sport-tab").forEach((tab) => {
        tab.addEventListener("click", () => {
          selectedSportHighlightIdx = Number(tab.dataset.sportIdx);
          renderSlide("forward", false);
        });
      });
    };

    if (animate) {
      navigateTransition(doUpdate, direction);
    } else {
      doUpdate();
    }
  }

  async function handleShareLink({ includeSlide = true } = {}) {
    if (!currentReport || !currentReport.share_id) return;
    trackClientEvent("share_link", currentReport.share_id);
    const shareUrl = buildCurrentShareUrl({ includeSlide });
    const slide = (currentReport.slides || [])[currentSlideIdx];
    const pageLabel = includeSlide && slide && slide.id !== "intro" && slide.id !== "finale"
      ? `${slide.title || slide.kicker} — `
      : "";
    if (navigator.share) {
      try {
        await navigator.share({
          title: `${currentReport.athlete_name}'s Garmin Wrapped ${currentReport.year}`,
          text: `${pageLabel}Check out my Garmin Wrapped ${currentReport.year}!`,
          url: shareUrl,
        });
        return;
      } catch {
        // User cancelled or unsupported — fall through to clipboard
      }
    }
    try {
      await navigator.clipboard.writeText(shareUrl);
      showToast(includeSlide && slide && slide.id !== "intro" && slide.id !== "finale"
        ? "Link to this slide copied!"
        : "Shareable link copied to clipboard!");
    } catch {
      showToast(`Share URL: ${shareUrl}`);
    }
  }

  prevBtn.addEventListener("click", () => {
    if (!currentReport || currentSlideIdx <= 0) return;
    currentSlideIdx -= 1;
    renderSlide("backward", true);
  });

  nextBtn.addEventListener("click", () => {
    if (!currentReport) return;
    const slides = currentReport.slides || [];
    if (currentSlideIdx >= slides.length - 1) {
      currentSlideIdx = 0;
      renderSlide("backward", true);
    } else {
      currentSlideIdx += 1;
      renderSlide("forward", true);
    }
  });

  if (hudUnitsBtn) {
    hudUnitsBtn.addEventListener("click", () => {
      unitSystem = isImperial() ? "metric" : "imperial";
      try {
        localStorage.setItem("gw_units", unitSystem);
      } catch {
        // ignore private browsing storage errors
      }
      syncUnitsButton();
      if (currentReport) {
        syncBrowserUrl();
        renderSlide("forward", false);
      }
      showToast(isImperial() ? "Switched to Imperial (mi / ft)" : "Switched to Metric (km / m)");
    });
  }

  hudShareBtn.addEventListener("click", () => handleShareLink({ includeSlide: true }));
  hudHomeBtn.addEventListener("click", () => {
    trackClientEvent("make_yours_click", currentReport?.share_id || null);
    window.history.pushState({}, "", "/");
    wrappedView.hidden = true;
    landingView.hidden = false;
    setBrowserThemeColor("#f5fbff");
    resetToAuth();
  });

  // Mobile touch swipe navigation (left = Next, right = Prev)
  let touchStartX = 0;
  let touchStartY = 0;
  let touchIgnore = false;

  slideStage.addEventListener(
    "touchstart",
    (e) => {
      if (e.touches.length !== 1) return;
      // Don't hijack horizontal scrolling inside scrollable tabs or calendar heatmap
      const target = e.target;
      touchIgnore = Boolean(target && target.closest && target.closest(".cal-heatmap-scroll, .sport-tabs"));
      touchStartX = e.touches[0].clientX;
      touchStartY = e.touches[0].clientY;
    },
    { passive: true }
  );

  slideStage.addEventListener(
    "touchend",
    (e) => {
      if (touchIgnore || e.changedTouches.length !== 1 || wrappedView.hidden) return;
      const dx = e.changedTouches[0].clientX - touchStartX;
      const dy = e.changedTouches[0].clientY - touchStartY;
      // Require clear horizontal swipe (>48px and more horizontal than vertical)
      if (Math.abs(dx) > 48 && Math.abs(dx) > Math.abs(dy) * 1.3) {
        if (dx < 0) {
          nextBtn.click();
        } else if (currentSlideIdx > 0) {
          prevBtn.click();
        }
      }
    },
    { passive: true }
  );

  document.addEventListener("keydown", (e) => {
    if (wrappedView.hidden) return;
    if (e.key === "ArrowRight" || e.key === " ") {
      e.preventDefault();
      nextBtn.click();
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      prevBtn.click();
    }
  });

  // Check if Garmin OAuth2 is enabled on the server & handle OAuth callback redirects
  const oauthSection = document.getElementById("oauth-section");
  fetch("/api/config")
    .then((r) => (r.ok ? r.json() : null))
    .then((cfg) => {
      if (cfg && cfg.oauth_enabled && oauthSection) {
        oauthSection.hidden = false;
      }
    })
    .catch(() => {});

  const initParams = new URLSearchParams(window.location.search);
  const oauthJob = initParams.get("oauth_job");
  const oauthError = initParams.get("oauth_error");
  if (oauthJob) {
    window.history.replaceState({}, "", "/");
    enterProgressMode("Connected with Garmin OAuth…", "Fetching your last 365 days from Garmin…");
    subscribeToJob(oauthJob);
  } else if (oauthError) {
    window.history.replaceState({}, "", "/");
    const errMap = {
      denied: "Garmin sign-in was cancelled.",
      invalid_state: "Your Garmin OAuth session expired. Please try again.",
      token_exchange_failed: "Could not complete Garmin OAuth token exchange. Please try again.",
      not_configured: "Garmin OAuth credentials are not configured yet on the server.",
    };
    formError.textContent = errMap[oauthError] || "Garmin OAuth sign-in could not be completed.";
    formError.hidden = false;
  }

  // Boot: detect /w/{share_id}[?slide=...] URL on initial load
  const match = window.location.pathname.match(/^\/w\/([^/]+)$/);
  if (match && match[1]) {
    const initialSlide = new URLSearchParams(window.location.search).get("slide");
    loadWrapped(decodeURIComponent(match[1]), false, initialSlide);
  }
})();
