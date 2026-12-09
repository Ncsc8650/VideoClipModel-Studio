/* VideoClipModel Studio (05) Frontend SPA */
(() => {
  const state = {
    lang: localStorage.getItem("vcm_lang") || "th",
    theme: localStorage.getItem("vcm_theme") || "dark",
    authEnabled: true,
    authInitialized: true,
    allowRegistration: true,
    authMode: "login", // setup | login | register
    currentUser: null,
    projects: [],
    currentProject: null,
    activeJobId: null,
    sse: null,
  };

  const $ = (id) => document.getElementById(id);

  function showToast(msg, isError = false) {
    const t = $("toast");
    t.textContent = msg;
    t.style.borderColor = isError ? "#ef4444" : "#6366f1";
    t.classList.remove("hidden");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => t.classList.add("hidden"), 3500);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, { credentials: "same-origin", ...opts });
    const isJson = (res.headers.get("content-type") || "").includes("application/json");
    const data = isJson ? await res.json() : await res.text();
    if (!res.ok) {
      if (res.status === 401 && !url.startsWith("/api/v1/auth/")) {
        showAuthOverlay();
      }
      const detail = typeof data === "object" && data.detail ? data.detail : data;
      const msg = typeof detail === "object" ? (detail.error_message || JSON.stringify(detail)) : String(detail);
      const err = new Error(msg);
      err.detail = detail;
      err.status = res.status;
      throw err;
    }
    return data;
  }

  // -------------------- Multi-User Auth & Admin Users --------------------
  function setAuthMode(mode) {
    state.authMode = mode;
    const isSetup = mode === "setup";
    const isReg = mode === "register";
    $("authModeTabs").classList.toggle("hidden", isSetup);
    $("authTabRegister").classList.toggle("hidden", !state.allowRegistration);
    $("authTabLogin").classList.toggle("active", mode === "login");
    $("authTabRegister").classList.toggle("active", isReg);
    $("authExtraFields").classList.toggle("hidden", !(isSetup || isReg));
    $("authRememberWrap").classList.toggle("hidden", isSetup || isReg);
    $("authError").classList.add("hidden");
    if (isSetup) {
      $("authSubtitle").textContent = "ตั้งค่าบัญชีผู้ดูแลระบบครั้งแรก (First-Time Admin Setup)";
      $("authSubmitBtn").textContent = "Create Admin Account";
    } else if (isReg) {
      $("authSubtitle").textContent = "สร้างบัญชีผู้ใช้ใหม่ (Create New Account)";
      $("authSubmitBtn").textContent = "Register & Sign In";
    } else {
      $("authSubtitle").textContent = "เข้าสู่ระบบ VideoClipModel Studio (05)";
      $("authSubmitBtn").textContent = "Sign In";
    }
  }

  function showAuthOverlay() {
    $("authOverlay").classList.remove("hidden");
    setAuthMode(!state.authInitialized ? "setup" : "login");
  }

  function hideAuthOverlay() {
    $("authOverlay").classList.add("hidden");
  }

  function renderUserChrome() {
    const u = state.currentUser;
    const menu = $("userMenu");
    const usersTabBtn = $("tabBtnUsers");
    if (!state.authEnabled || !u) {
      menu.classList.add("hidden");
      usersTabBtn.classList.add("hidden");
      return;
    }
    menu.classList.remove("hidden");
    $("userBadgeName").textContent = u.display_name || u.username;
    const roleEl = $("userBadgeRole");
    roleEl.textContent = (u.role || "user").toUpperCase();
    roleEl.className = u.role === "admin" ? "pill pill-ok" : "pill pill-muted";
    usersTabBtn.classList.toggle("hidden", u.role !== "admin");
    $("btnSaveSettings").style.display = u.role === "admin" ? "inline-flex" : "none";
  }

  async function checkAuthAndBoot() {
    const st = await api("/api/v1/auth/status");
    state.authEnabled = !!st.auth_enabled;
    state.authInitialized = !!st.initialized;
    state.allowRegistration = !!st.allow_registration;
    state.currentUser = st.user || null;
    renderUserChrome();

    if (state.authEnabled && !st.authenticated) {
      showAuthOverlay();
      return;
    }
    hideAuthOverlay();
    connectSSE();
    await loadProjects();
  }

  async function loadAdminUsers() {
    try {
      const data = await api("/api/v1/auth/users");
      $("adminAllowRegToggle").checked = !!data.allow_registration;
      const list = data.users || [];
      $("usersListContainer").innerHTML = list
        .map(
          (u) => `
        <div class="user-row" data-uid="${u.id}">
          <div>
            <strong>${escapeHtml(u.display_name || u.username)}</strong>
            <span class="muted small mono">@${escapeHtml(u.username)}</span>
            <span class="pill ${u.role === "admin" ? "pill-ok" : "pill-muted"}">${escapeHtml(u.role.toUpperCase())}</span>
            ${u.is_active ? "" : `<span class="pill pill-err">DISABLED</span>`}
            <div class="muted small">${escapeHtml(u.email || "")}</div>
          </div>
          <div class="row-inline">
            <select class="input input-sm usr-role" style="width:95px">
              <option value="user" ${u.role === "user" ? "selected" : ""}>user</option>
              <option value="admin" ${u.role === "admin" ? "selected" : ""}>admin</option>
            </select>
            <button class="btn btn-ghost btn-xs usr-toggle">${u.is_active ? "Disable" : "Enable"}</button>
            <button class="btn btn-ghost btn-xs usr-reset">🔑 Reset Pwd</button>
            <button class="btn btn-danger btn-xs usr-del">🗑</button>
          </div>
        </div>`
        )
        .join("");

      document.querySelectorAll(".user-row").forEach((row) => {
        const uid = row.getAttribute("data-uid");
        row.querySelector(".usr-role").addEventListener("change", async (e) => {
          try {
            await api(`/api/v1/auth/users/${uid}`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ role: e.target.value }),
            });
            showToast("Role updated");
            loadAdminUsers();
          } catch (err) {
            showToast(err.message, true);
            loadAdminUsers();
          }
        });
        row.querySelector(".usr-toggle").addEventListener("click", async () => {
          const currentlyActive = row.querySelector(".usr-toggle").textContent === "Disable";
          try {
            await api(`/api/v1/auth/users/${uid}`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ is_active: !currentlyActive }),
            });
            showToast("Account status updated");
            loadAdminUsers();
          } catch (err) {
            showToast(err.message, true);
          }
        });
        row.querySelector(".usr-reset").addEventListener("click", async () => {
          const pwd = window.prompt("New password (min 6 chars):");
          if (!pwd) return;
          try {
            await api(`/api/v1/auth/users/${uid}`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ new_password: pwd }),
            });
            showToast("Password reset successfully");
          } catch (err) {
            showToast(err.message, true);
          }
        });
        row.querySelector(".usr-del").addEventListener("click", async () => {
          if (!confirm("Delete this user account?")) return;
          try {
            await api(`/api/v1/auth/users/${uid}`, { method: "DELETE" });
            showToast("User deleted");
            loadAdminUsers();
          } catch (err) {
            showToast(err.message, true);
          }
        });
      });
    } catch (err) {
      $("usersListContainer").innerHTML = `<div class="muted">${escapeHtml(err.message)}</div>`;
    }
  }

  function applyI18n() {
    const dict = window.VCM_I18N[state.lang] || window.VCM_I18N.th;
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      if (dict[key]) el.textContent = dict[key];
    });
    $("langToggle").textContent = state.lang === "th" ? "EN" : "TH";
  }

  function applyTheme() {
    document.documentElement.setAttribute("data-theme", state.theme);
    $("themeToggle").textContent = state.theme === "dark" ? "☀️" : "🌙";
  }

  function mediaUrlFromPath(path) {
    if (!path) return "";
    const norm = path.replace(/\\/g, "/");
    const mIdx = norm.lastIndexOf("/media/");
    if (mIdx >= 0) return norm.slice(mIdx);
    const oIdx = norm.lastIndexOf("/outputs/");
    if (oIdx >= 0) return norm.slice(oIdx);
    return "";
  }

  function updateSafeZonePreview() {
    const aspect = $("projAspect").value;
    const res = $("projRes").value;
    const box = $("safezoneBox");
    box.className = "safezone-box ratio-" + aspect.replace(":", "-");
    const map = {
      "16:9": { "720p": "1280×720", "1080p": "1920×1080", "4k": "3840×2160" },
      "9:16": { "720p": "720×1280", "1080p": "1080×1920", "4k": "2160×3840" },
      "1:1": { "720p": "720×720", "1080p": "1080×1080", "4k": "2160×2160" },
      "4:5": { "720p": "720×900", "1080p": "1080×1350", "4k": "2160×2700" },
    };
    $("safezoneLabel").textContent = `${aspect} (${(map[aspect] && map[aspect][res]) || ""})`;
    const style = $("projSubStyle").value;
    const sub = $("safezoneSubPreview");
    sub.style.display = style === "none" ? "none" : "block";
    sub.style.background = style === "tiktok_bold_box" ? "rgba(0,0,0,0.85)" : "transparent";
    sub.style.fontWeight = style === "minimal" ? "400" : "700";
  }

  // -------------------- System & SSE --------------------
  async function loadSystemInfo() {
    try {
      const sys = await api("/api/v1/system");
      const badge = $("ffmpegBadge");
      if (sys.ffmpeg && sys.ffmpeg.ffmpeg_available && sys.ffmpeg.ffprobe_available) {
        badge.textContent = "FFmpeg Ready";
        badge.className = "pill pill-ok";
      } else {
        badge.textContent = "FFmpeg Missing";
        badge.className = "pill pill-err";
      }
    } catch {}
  }

  function appendLog(log) {
    const con = $("dockConsole");
    const div = document.createElement("div");
    div.className = `log-line log-${log.level || "info"}`;
    div.textContent = `[${log.ts || "--:--:--"}] [${log.job_id || "sys"}] ${log.message}`;
    con.appendChild(div);
    con.scrollTop = con.scrollHeight;
  }

  function updateDockJob(job) {
    if (!job) return;
    const dot = $("dockDot");
    const stage = $("dockStage");
    const pct = Math.round(job.progress || 0);
    $("dockProgressBar").style.width = `${pct}%`;
    $("dockPct").textContent = `${pct}%`;
    $("dockSceneInfo").textContent = job.total_scenes ? `(Scene ${job.current_scene || 0}/${job.total_scenes})` : "";
    $("dockEta").textContent = job.eta_seconds ? `ETA ~${job.eta_seconds}s` : "";
    stage.textContent = `${job.stage || job.status}`;

    const cancelBtn = $("btnCancelJob");
    if (job.status === "queued" || job.status === "running") {
      state.activeJobId = job.job_id;
      dot.className = "status-dot dot-running";
      cancelBtn.style.display = "inline-flex";
    } else if (job.status === "completed") {
      dot.className = "status-dot dot-ok";
      cancelBtn.style.display = "none";
      if (state.activeJobId === job.job_id) {
        state.activeJobId = null;
        showToast("✅ Video rendered successfully!");
        loadVideoLibrary();
      }
    } else if (job.status === "failed" || job.status === "cancelled") {
      dot.className = "status-dot dot-err";
      cancelBtn.style.display = "none";
      if (state.activeJobId === job.job_id) {
        state.activeJobId = null;
        showToast(`Job ${job.status}: ${job.error_message || ""}`, true);
      }
    }
  }

  function connectSSE() {
    if (state.sse) state.sse.close();
    const sse = new EventSource("/api/v1/events");
    sse.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "init" && Array.isArray(msg.logs)) {
          $("dockConsole").innerHTML = "";
          msg.logs.forEach(appendLog);
        } else if (msg.type === "log") {
          appendLog(msg);
        } else if (msg.type === "job_update") {
          updateDockJob(msg.job);
        }
      } catch {}
    };
    state.sse = sse;
  }

  // -------------------- Projects & Scenes --------------------
  async function loadProjects(selectId = null) {
    state.projects = await api("/api/v1/projects");
    if (state.projects.length === 0) {
      const created = await api("/api/v1/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: "My First AI Video",
          aspect_ratio: "16:9",
          resolution: "1080p",
          scenes: [{ title: "Scene 1", narration_text: "สวัสดีครับ ยินดีต้อนรับสู่ VideoClipModel Studio", motion_effect: "zoom_in" }],
        }),
      });
      state.projects = [created];
    }
    const sel = $("projectSelect");
    sel.innerHTML = state.projects.map((p) => `<option value="${p.id}">${escapeHtml(p.title)}</option>`).join("");
    const targetId = selectId || (state.currentProject && state.currentProject.id) || state.projects[0].id;
    sel.value = state.projects.some((p) => p.id === targetId) ? targetId : state.projects[0].id;
    await selectProject(sel.value);
  }

  async function selectProject(projectId) {
    const p = await api(`/api/v1/projects/${projectId}`);
    state.currentProject = p;
    $("projTitle").value = p.title || "";
    $("projAspect").value = p.aspect_ratio || "16:9";
    $("projRes").value = p.resolution || "1080p";
    $("projFps").value = String(p.fps || 30);
    $("projFitMode").value = p.image_fit_mode || "contain_blur";
    $("projSubStyle").value = p.subtitle_style || "youtube_clean";
    const scfg = p.subtitle_config || {};
    $("projSubPos").value = scfg.position || "bottom";
    $("projSubSize").value = scfg.font_size || 46;
    $("projSubBurn").checked = scfg.burn_in !== false;

    $("projBgmPath").value = p.bgm_path || "";
    const acfg = p.audio_config || {};
    $("projDucking").checked = acfg.ducking_enabled !== false;
    $("projLoudnorm").checked = acfg.normalize_lufs !== false;
    $("projBgmDb").value = acfg.bgm_volume_db ?? -14;
    $("projFadeOut").value = acfg.fade_out_sec ?? 1.5;

    const wmcfg = p.watermark_config || {};
    $("projWmPos").value = wmcfg.position || "top_right";
    updateBrandingStatus();
    updateSafeZonePreview();
    renderScenesList();
  }

  function updateBrandingStatus() {
    const p = state.currentProject;
    if (!p) return;
    const parts = [];
    if (p.watermark_path) parts.push("🏷 Watermark OK");
    if (p.intro_path) parts.push("🎬 Intro OK");
    if (p.outro_path) parts.push("🎬 Outro OK");
    $("brandingStatus").textContent = parts.join(" • ") || "No watermark/intro/outro attached";
  }

  async function saveCurrentProject() {
    const p = state.currentProject;
    if (!p) return;
    const payload = {
      title: $("projTitle").value.trim() || "Untitled Project",
      aspect_ratio: $("projAspect").value,
      resolution: $("projRes").value,
      fps: parseInt($("projFps").value, 10) || 30,
      image_fit_mode: $("projFitMode").value || "contain_blur",
      subtitle_style: $("projSubStyle").value,
      subtitle_config: {
        burn_in: $("projSubBurn").checked,
        position: $("projSubPos").value,
        font_size: parseInt($("projSubSize").value, 10) || 46,
      },
      bgm_path: $("projBgmPath").value || null,
      audio_config: {
        ducking_enabled: $("projDucking").checked,
        normalize_lufs: $("projLoudnorm").checked,
        bgm_volume_db: parseFloat($("projBgmDb").value) || -14,
        fade_out_sec: parseFloat($("projFadeOut").value) || 1.5,
      },
      watermark_path: p.watermark_path || null,
      watermark_config: { position: $("projWmPos").value, opacity: 0.75, scale_percent: 12 },
      intro_path: p.intro_path || null,
      outro_path: p.outro_path || null,
    };
    state.currentProject = await api(`/api/v1/projects/${p.id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    await loadProjects(p.id);
    showToast("💾 Project saved");
  }

  function renderScenesList() {
    const container = $("scenesContainer");
    const scenes = (state.currentProject && state.currentProject.scenes) || [];
    if (!scenes.length) {
      container.innerHTML = `<div class="muted" style="padding:24px;text-align:center;">No scenes yet. Click "+ Add Scene" to begin.</div>`;
      return;
    }
    container.innerHTML = scenes
      .map((sc, idx) => {
        const visUrl = mediaUrlFromPath(sc.visual_path);
        const voUrl = mediaUrlFromPath(sc.voice_audio_path);
        const isVid = sc.visual_type === "video" || sc.visual_type === "ai_video" || (visUrl && visUrl.endsWith(".mp4"));
        const previewHtml = visUrl
          ? isVid
            ? `<video src="${visUrl}" muted loop controls></video>`
            : `<img src="${visUrl}" alt="Scene ${idx + 1}" />`
          : `<div>No visual attached<br><span class="small">Upload or Gen via 02</span></div>`;

        const certBadge =
          sc.voice_provenance && sc.voice_provenance.cert_id
            ? `<span class="pill pill-ok">Cert: ${escapeHtml(sc.voice_provenance.cert_id)}</span>`
            : "";

        return `
        <div class="scene-card" data-scene-id="${sc.id}">
          <div class="scene-head">
            <div class="row-inline">
              <span class="pill pill-muted">#${idx + 1}</span>
              <input class="input input-sm sc-title" value="${escapeHtml(sc.title || "")}" style="width:180px" />
              ${certBadge}
            </div>
            <div class="row-inline">
              <button class="btn btn-ghost btn-xs sc-up" ${idx === 0 ? "disabled" : ""}>▲</button>
              <button class="btn btn-ghost btn-xs sc-down" ${idx === scenes.length - 1 ? "disabled" : ""}>▼</button>
              <button class="btn btn-danger btn-xs sc-del">🗑</button>
            </div>
          </div>

          <div class="scene-body">
            <div>
              <div class="scene-preview-box">${previewHtml}</div>
              <div class="row-inline mt-1">
                <label class="btn btn-ghost btn-xs file-btn flex-1">
                  🖼 Image/Video <input type="file" class="sc-upload-vis" accept="image/*,video/*" multiple hidden />
                </label>
                <button class="btn btn-ghost btn-xs sc-gen-pic" title="Generate image from 02 PicModel">🎨 02 Pic</button>
              </div>
              <div class="row-inline mt-1">
                <button class="btn btn-ghost btn-xs sc-gen-ai-vid flex-1" title="Mode 2 AI Video Adapter">🎬 AI Video</button>
              </div>
            </div>

            <div>
              <div class="form-group">
                <label>Narration / Thai Subtitle Text</label>
                <textarea class="input textarea sc-narration" rows="2" placeholder="พิมพ์บทพูดและซับไตเติลภาษาไทย...">${escapeHtml(sc.narration_text || "")}</textarea>
              </div>

              <div class="grid-3">
                <div class="form-group">
                  <label>Motion (Ken Burns)</label>
                  <select class="input input-sm sc-motion">
                    ${["zoom_in", "zoom_out", "pan_left", "pan_right", "static"]
                      .map((m) => `<option value="${m}" ${sc.motion_effect === m ? "selected" : ""}>${m}</option>`)
                      .join("")}
                  </select>
                </div>
                <div class="form-group">
                  <label>Transition</label>
                  <select class="input input-sm sc-trans">
                    ${["crossfade", "fade", "slide_left", "wipe_left", "cut"]
                      .map((t) => `<option value="${t}" ${sc.transition_type === t ? "selected" : ""}>${t}</option>`)
                      .join("")}
                  </select>
                </div>
                <div class="form-group">
                  <label>Duration (s, empty=Auto)</label>
                  <input type="number" step="0.5" min="0.5" class="input input-sm sc-dur" value="${sc.duration_sec ?? ""}" placeholder="Auto voice sync" />
                </div>
              </div>

              <div class="row-inline mt-1">
                <label class="btn btn-ghost btn-xs file-btn">
                  🎙 Upload Voice <input type="file" class="sc-upload-vo" accept="audio/*" hidden />
                </label>
                <button class="btn btn-ghost btn-xs sc-gen-voice">🔊 Gen 01 VoiceStudio</button>
                <label class="btn btn-ghost btn-xs file-btn">
                  ✨ Upload SFX <input type="file" class="sc-upload-sfx" accept="audio/*" hidden />
                </label>
                ${voUrl ? `<audio src="${voUrl}" controls style="height:28px;max-width:210px"></audio>` : `<span class="muted small">No voice audio</span>`}
                ${sc.sfx_audio_path ? `<span class="pill pill-muted">SFX attached</span>` : ""}
              </div>
            </div>
          </div>
        </div>`;
      })
      .join("");

    bindSceneEvents();
  }

  async function uploadFile(file, kind) {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("kind", kind);
    return api("/api/v1/media/upload", { method: "POST", body: fd });
  }

  const MEDIA_EXT_RE = /\.(png|jpe?g|webp|gif|bmp|jfif|tiff?|mp4|mov|webm|mkv|avi|m4v)$/i;
  const VIDEO_EXT_RE = /\.(mp4|mov|webm|mkv|avi|m4v)$/i;

  function isAcceptedMediaFile(f) {
    if (!f) return false;
    return (f.type && (f.type.startsWith("image/") || f.type.startsWith("video/"))) || MEDIA_EXT_RE.test(f.name || "");
  }

  function isVideoFile(f) {
    if (!f) return false;
    return (f.type && f.type.startsWith("video/")) || VIDEO_EXT_RE.test(f.name || "");
  }

  async function batchUploadSceneFiles(fileList, replaceEmptyFirst = true) {
    if (!state.currentProject) return;
    const files = Array.from(fileList || []).filter(isAcceptedMediaFile);
    if (!files.length) {
      showToast("กรุณาเลือกไฟล์รูปภาพหรือวิดีโอ", true);
      return;
    }
    // Natural sort by filename (e.g., 1.png, 2.png, ..., 10.png)
    files.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }));

    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    fd.append("replace_empty_first", replaceEmptyFirst ? "true" : "false");
    showToast(`กำลังอัปโหลดและเพิ่ม ${files.length} ฉากอัตโนมัติ...`);
    try {
      const res = await api(`/api/v1/projects/${state.currentProject.id}/scenes/batch-upload`, {
        method: "POST",
        body: fd,
      });
      await selectProject(state.currentProject.id);
      showToast(`✅ เพิ่ม ${res.created_count} ฉากอัตโนมัติเรียบร้อยแล้ว!`);
    } catch (err) {
      showToast("Batch upload failed: " + err.message, true);
    }
  }

  function bindSceneEvents() {
    document.querySelectorAll(".scene-card").forEach((card) => {
      const sid = card.getAttribute("data-scene-id");
      const updateField = async (patch) => {
        await api(`/api/v1/scenes/${sid}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(patch),
        });
      };

      card.querySelector(".sc-title").addEventListener("change", (e) => updateField({ title: e.target.value }));
      card.querySelector(".sc-narration").addEventListener("change", (e) =>
        updateField({ narration_text: e.target.value, subtitle_text: e.target.value })
      );
      card.querySelector(".sc-motion").addEventListener("change", (e) => updateField({ motion_effect: e.target.value }));
      card.querySelector(".sc-trans").addEventListener("change", (e) => updateField({ transition_type: e.target.value }));
      card.querySelector(".sc-dur").addEventListener("change", (e) => {
        const v = e.target.value ? parseFloat(e.target.value) : null;
        updateField({ duration_sec: v });
      });

      card.querySelector(".sc-upload-vis").addEventListener("change", async (e) => {
        const files = Array.from(e.target.files || []).filter(isAcceptedMediaFile);
        if (!files.length) return;
        files.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }));
        const first = files[0];
        const isVid = isVideoFile(first);
        const up = await uploadFile(first, isVid ? "video" : "images");
        const firstTitle = (first.name || "").replace(/\.[^.]+$/, "").slice(0, 80);
        await updateField({
          visual_path: up.path,
          visual_type: isVid ? "video" : "image",
          ...(firstTitle ? { title: firstTitle } : {}),
        });
        if (files.length > 1) {
          await batchUploadSceneFiles(files.slice(1), false);
        } else {
          await selectProject(state.currentProject.id);
          showToast("Visual uploaded");
        }
      });

      const previewImg = card.querySelector(".scene-preview-box img");
      if (previewImg) {
        previewImg.addEventListener("click", () => {
          $("lightboxTitle").textContent = card.querySelector(".sc-title").value || "Image Preview";
          $("lightboxImg").src = previewImg.src;
          $("imageLightboxModal").classList.remove("hidden");
        });
      }

      card.querySelector(".sc-upload-vo").addEventListener("change", async (e) => {
        const f = e.target.files[0];
        if (!f) return;
        const up = await uploadFile(f, "voice");
        await updateField({ voice_audio_path: up.path });
        await selectProject(state.currentProject.id);
        showToast(`Voice uploaded (${up.duration_sec || "?"}s)`);
      });

      card.querySelector(".sc-upload-sfx").addEventListener("change", async (e) => {
        const f = e.target.files[0];
        if (!f) return;
        const up = await uploadFile(f, "sfx");
        await updateField({ sfx_audio_path: up.path });
        await selectProject(state.currentProject.id);
        showToast("SFX uploaded");
      });

      card.querySelector(".sc-gen-voice").addEventListener("click", async () => {
        const text = card.querySelector(".sc-narration").value.trim();
        if (!text) return showToast("Please type narration text first", true);
        try {
          showToast("Calling 01 VoiceStudio...");
          await api("/api/v1/ecosystem/voicestudio/generate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text, scene_id: sid }),
          });
          await selectProject(state.currentProject.id);
          showToast("✅ Voice generated from 01 VoiceStudio");
        } catch (err) {
          showToast("01 VoiceStudio failed: " + err.message, true);
        }
      });

      card.querySelector(".sc-gen-pic").addEventListener("click", async () => {
        const text = card.querySelector(".sc-narration").value.trim();
        const prompt = window.prompt("Prompt for 02 PicModel:", text || "Cinematic scene");
        if (!prompt) return;
        try {
          showToast("Calling 02 PicModel...");
          await api("/api/v1/ecosystem/picmodel/generate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ prompt, aspect_ratio: $("projAspect").value, scene_id: sid }),
          });
          await selectProject(state.currentProject.id);
          showToast("✅ Image generated from 02 PicModel");
        } catch (err) {
          showToast("02 PicModel failed: " + err.message, true);
        }
      });

      card.querySelector(".sc-gen-ai-vid").addEventListener("click", async () => {
        const adapter = window.prompt("Choose AI Video Adapter (gemini_veo / fal_ai / runway / local_gpu):", "gemini_veo");
        if (!adapter) return;
        const prompt = card.querySelector(".sc-narration").value.trim() || "Cinematic slow camera motion";
        try {
          showToast(`Calling Mode 2 adapter (${adapter})...`);
          await api("/api/v1/ecosystem/ai-video/generate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ adapter, prompt, aspect_ratio: $("projAspect").value, scene_id: sid }),
          });
          await selectProject(state.currentProject.id);
          showToast("✅ AI Video clip generated");
        } catch (err) {
          const code = (err.detail && err.detail.error_code) || "ADAPTER_FAILED";
          showToast(`[${code}] ${err.message} — ใช้ FFmpeg Ken Burns แทนได้ทันที`, true);
        }
      });

      card.querySelector(".sc-del").addEventListener("click", async () => {
        await api(`/api/v1/scenes/${sid}`, { method: "DELETE" });
        await selectProject(state.currentProject.id);
      });

      const moveScene = async (delta) => {
        const ids = state.currentProject.scenes.map((s) => s.id);
        const i = ids.indexOf(sid);
        const target = i + delta;
        if (target < 0 || target >= ids.length) return;
        [ids[i], ids[target]] = [ids[target], ids[i]];
        await api(`/api/v1/projects/${state.currentProject.id}/scenes/reorder`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(ids),
        });
        await selectProject(state.currentProject.id);
      };
      card.querySelector(".sc-up").addEventListener("click", () => moveScene(-1));
      card.querySelector(".sc-down").addEventListener("click", () => moveScene(1));
    });
  }

  // -------------------- Video Library --------------------
  async function loadVideoLibrary() {
    const cat = $("libCategoryFilter").value;
    const videos = await api(`/api/v1/videos?category=${encodeURIComponent(cat)}`);
    const grid = $("videoLibraryGrid");
    if (!videos.length) {
      grid.innerHTML = `<div class="muted" style="padding:24px">No rendered videos yet.</div>`;
      return;
    }
    grid.innerHTML = videos
      .map((v) => {
        const url = mediaUrlFromPath(v.video_path);
        const mb = (v.file_size_bytes / (1024 * 1024)).toFixed(2);
        return `
        <div class="video-card">
          <video src="${url}" controls preload="metadata"></video>
          <div class="video-card-body">
            <div class="row-inline" style="justify-content:space-between">
              <strong>${escapeHtml(v.title)}</strong>
              <span class="pill pill-muted">${escapeHtml(v.category)}</span>
            </div>
            <div class="muted small">${v.width}×${v.height} (${v.aspect_ratio}) • ${v.duration_sec.toFixed(1)}s • ${mb} MB</div>
            <div class="row-inline">
              <a class="btn btn-primary btn-xs" href="/api/v1/videos/${v.id}/download">⬇ MP4</a>
              ${v.srt_path ? `<a class="btn btn-ghost btn-xs" href="/api/v1/videos/${v.id}/srt">⬇ SRT</a>` : ""}
              <a class="btn btn-ghost btn-xs" href="/api/v1/videos/${v.id}/provenance?format=txt">📜 License TXT</a>
              <a class="btn btn-ghost btn-xs" href="/api/v1/videos/${v.id}/provenance?format=json">JSON</a>
              <button class="btn btn-danger btn-xs lib-del" data-vid="${v.id}">🗑</button>
            </div>
          </div>
        </div>`;
      })
      .join("");

    grid.querySelectorAll(".lib-del").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("Delete this rendered video?")) return;
        await api(`/api/v1/videos/${btn.getAttribute("data-vid")}`, { method: "DELETE" });
        loadVideoLibrary();
      });
    });
  }

  // -------------------- Ecosystem & Settings --------------------
  async function loadEcosystemHealth() {
    const data = await api("/api/v1/ecosystem/health");
    $("healthCards").innerHTML = data.services
      .map(
        (s) => `
      <div class="health-card">
        <div>
          <strong>${escapeHtml(s.label)}</strong>
          <div class="muted small mono">${escapeHtml(s.url || "Not set")}</div>
        </div>
        <div style="text-align:right">
          <span class="pill ${s.online ? "pill-ok" : "pill-err"}">${s.online ? "ONLINE" : "OFFLINE"}</span>
          ${s.latency_ms != null ? `<div class="muted small">${s.latency_ms} ms</div>` : ""}
        </div>
      </div>`
      )
      .join("");

    $("adaptersList").innerHTML = data.video_adapters
      .map(
        (a) => `
      <div class="adapter-row">
        <div>
          <strong>${escapeHtml(a.display_name)}</strong>
          <div class="muted small">${escapeHtml(a.message || "")} (${escapeHtml(a.model || "")})</div>
        </div>
        <span class="pill ${a.configured ? "pill-ok" : "pill-warn"}">${escapeHtml(a.status)}</span>
      </div>`
      )
      .join("");
  }

  async function loadEcosystemSettings() {
    const c = await api("/api/v1/ecosystem/settings");
    $("cfgVoiceUrl").value = c.voicestudio_url || "";
    $("cfgVoiceKey").value = c.voicestudio_api_key || "";
    $("cfgPicUrl").value = c.picmodel_url || "";
    $("cfgPicKey").value = c.picmodel_api_key || "";
    $("cfgMusicUrl").value = c.musicforge_url || "";
    $("cfgMusicKey").value = c.musicforge_api_key || "";
    $("cfgFlowUrl").value = c.flowforge_url || "";
    $("cfgFlowKey").value = c.flowforge_api_key || "";
    $("cfgGeminiKey").value = c.gemini_api_key || "";
    $("cfgGeminiModel").value = c.gemini_veo_model || "";
    $("cfgFalKey").value = c.fal_api_key || "";
    $("cfgFalModel").value = c.fal_video_model || "";
    $("cfgRunwayKey").value = c.runway_api_key || "";
    $("cfgRunwayModel").value = c.runway_video_model || "";
    $("cfgGpuUrl").value = c.local_gpu_worker_url || "";
    $("cfgGpuKey").value = c.local_gpu_worker_api_key || "";
  }

  function openPicker(title, html) {
    $("pickerTitle").textContent = title;
    $("pickerBody").innerHTML = html;
    $("pickerModal").classList.remove("hidden");
  }

  function escapeHtml(str) {
    return String(str || "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  }

  // -------------------- Event Bindings --------------------
  function initBindings() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        const tab = btn.getAttribute("data-tab");
        $("tab-" + tab).classList.add("active");
        if (tab === "library") loadVideoLibrary();
        if (tab === "ecosystem") {
          loadEcosystemHealth();
          if (!state.authEnabled || (state.currentUser && state.currentUser.role === "admin")) {
            loadEcosystemSettings();
          }
        }
        if (tab === "users") loadAdminUsers();
      });
    });

    // Auth & Profile bindings
    $("authTabLogin").addEventListener("click", () => setAuthMode("login"));
    $("authTabRegister").addEventListener("click", () => setAuthMode("register"));
    $("authForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      $("authError").classList.add("hidden");
      const username = $("authUsername").value.trim();
      const password = $("authPassword").value;
      const endpoint =
        state.authMode === "setup"
          ? "/api/v1/auth/setup"
          : state.authMode === "register"
          ? "/api/v1/auth/register"
          : "/api/v1/auth/login";
      const body =
        state.authMode === "login"
          ? { username, password, remember_me: $("authRemember").checked }
          : { username, password, display_name: $("authDisplayName").value.trim(), email: $("authEmail").value.trim() };
      try {
        const res = await api(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        state.currentUser = res.user;
        state.authInitialized = true;
        $("authPassword").value = "";
        renderUserChrome();
        hideAuthOverlay();
        showToast(`Welcome, ${res.user.display_name || res.user.username}!`);
        connectSSE();
        await loadProjects();
      } catch (err) {
        $("authError").textContent = err.message;
        $("authError").classList.remove("hidden");
      }
    });

    $("btnLogout").addEventListener("click", async () => {
      await api("/api/v1/auth/logout", { method: "POST" });
      state.currentUser = null;
      state.currentProject = null;
      renderUserChrome();
      showAuthOverlay();
      showToast("Logged out");
    });

    $("btnProfileModal").addEventListener("click", async () => {
      const me = await api("/api/v1/auth/me");
      const u = me.user || state.currentUser || {};
      $("profileIdentity").textContent = `${u.display_name || u.username} (@${u.username}) • ${(u.role || "user").toUpperCase()}`;
      $("profileApiKey").value = u.personal_api_key || "";
      $("profileModal").classList.remove("hidden");
    });
    $("profileClose").addEventListener("click", () => $("profileModal").classList.add("hidden"));
    $("btnCopyApiKey").addEventListener("click", () => {
      navigator.clipboard.writeText($("profileApiKey").value);
      showToast("Personal API Key copied");
    });
    $("btnRegenApiKey").addEventListener("click", async () => {
      const res = await api("/api/v1/auth/api-key/regenerate", { method: "POST" });
      $("profileApiKey").value = res.personal_api_key;
      showToast("New Personal API Key generated");
    });
    $("btnChangePassword").addEventListener("click", async () => {
      try {
        await api("/api/v1/auth/change-password", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ current_password: $("pwdCurrent").value, new_password: $("pwdNew").value }),
        });
        $("pwdCurrent").value = "";
        $("pwdNew").value = "";
        showToast("✅ Password updated");
      } catch (err) {
        showToast(err.message, true);
      }
    });

    // Admin Users Management bindings
    $("btnRefreshUsers").addEventListener("click", loadAdminUsers);
    $("btnAdminCreateUser").addEventListener("click", async () => {
      try {
        await api("/api/v1/auth/users", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            username: $("adminNewUsername").value.trim(),
            display_name: $("adminNewDisplay").value.trim(),
            email: $("adminNewEmail").value.trim(),
            password: $("adminNewPass").value,
            role: $("adminNewRole").value,
          }),
        });
        $("adminNewUsername").value = "";
        $("adminNewDisplay").value = "";
        $("adminNewEmail").value = "";
        $("adminNewPass").value = "";
        showToast("✅ User created");
        loadAdminUsers();
      } catch (err) {
        showToast(err.message, true);
      }
    });
    $("adminAllowRegToggle").addEventListener("change", async (e) => {
      await api("/api/v1/auth/registration-policy", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ allow_registration: e.target.checked }),
      });
      state.allowRegistration = e.target.checked;
      showToast(`Self-registration ${e.target.checked ? "enabled" : "disabled"}`);
    });

    $("langToggle").addEventListener("click", () => {
      state.lang = state.lang === "th" ? "en" : "th";
      localStorage.setItem("vcm_lang", state.lang);
      applyI18n();
    });

    $("themeToggle").addEventListener("click", () => {
      state.theme = state.theme === "dark" ? "light" : "dark";
      localStorage.setItem("vcm_theme", state.theme);
      applyTheme();
    });

    $("projAspect").addEventListener("change", updateSafeZonePreview);
    $("projRes").addEventListener("change", updateSafeZonePreview);
    $("projSubStyle").addEventListener("change", updateSafeZonePreview);

    $("projectSelect").addEventListener("change", (e) => selectProject(e.target.value));

    $("btnNewProject").addEventListener("click", async () => {
      const title = window.prompt("New Project Title:", "New AI Video");
      if (!title) return;
      const p = await api("/api/v1/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, scenes: [{ title: "Scene 1", narration_text: "" }] }),
      });
      await loadProjects(p.id);
    });

    $("btnDeleteProject").addEventListener("click", async () => {
      if (!state.currentProject || !confirm("Delete active project?")) return;
      await api(`/api/v1/projects/${state.currentProject.id}`, { method: "DELETE" });
      state.currentProject = null;
      await loadProjects();
    });

    $("btnSaveProject").addEventListener("click", saveCurrentProject);

    $("btnAddScene").addEventListener("click", async () => {
      if (!state.currentProject) return;
      await api(`/api/v1/projects/${state.currentProject.id}/scenes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: `Scene ${(state.currentProject.scenes || []).length + 1}` }),
      });
      await selectProject(state.currentProject.id);
    });

    $("batchUploadInput").addEventListener("change", async (e) => {
      await batchUploadSceneFiles(e.target.files);
      e.target.value = "";
    });

    const dropzone = $("batchDropzone");
    const timelinePanel = document.querySelector(".timeline-panel");
    dropzone.addEventListener("click", () => $("batchUploadInput").click());
    [dropzone, timelinePanel].forEach((zone) => {
      if (!zone) return;
      zone.addEventListener("dragover", (e) => {
        if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files")) {
          e.preventDefault();
          dropzone.classList.add("dragover");
        }
      });
      zone.addEventListener("dragleave", (e) => {
        if (!zone.contains(e.relatedTarget)) dropzone.classList.remove("dragover");
      });
      zone.addEventListener("drop", async (e) => {
        if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
          e.preventDefault();
          e.stopPropagation();
          dropzone.classList.remove("dragover");
          await batchUploadSceneFiles(e.dataTransfer.files);
        }
      });
    });

    $("lightboxClose").addEventListener("click", () => $("imageLightboxModal").classList.add("hidden"));
    $("imageLightboxModal").addEventListener("click", (e) => {
      if (e.target === $("imageLightboxModal")) $("imageLightboxModal").classList.add("hidden");
    });

    $("btnRenderProject").addEventListener("click", async () => {
      if (!state.currentProject) return;
      await saveCurrentProject();
      try {
        const job = await api(`/api/v1/projects/${state.currentProject.id}/render`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ async_mode: true, category: "general" }),
        });
        updateDockJob(job);
        showToast("🎬 Render started!");
      } catch (err) {
        showToast("Render failed: " + err.message, true);
      }
    });

    $("uploadBgmInput").addEventListener("change", async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      const up = await uploadFile(f, "bgm");
      $("projBgmPath").value = up.path;
      showToast("BGM uploaded");
    });

    $("btnClearBgm").addEventListener("click", () => {
      $("projBgmPath").value = "";
    });

    $("uploadWatermarkInput").addEventListener("change", async (e) => {
      const f = e.target.files[0];
      if (!f || !state.currentProject) return;
      const up = await uploadFile(f, "watermark");
      state.currentProject.watermark_path = up.path;
      updateBrandingStatus();
      showToast("Watermark uploaded (click Save Project)");
    });

    $("uploadIntroInput").addEventListener("change", async (e) => {
      const f = e.target.files[0];
      if (!f || !state.currentProject) return;
      const up = await uploadFile(f, "intro");
      state.currentProject.intro_path = up.path;
      updateBrandingStatus();
      showToast("Intro uploaded (click Save Project)");
    });

    $("uploadOutroInput").addEventListener("change", async (e) => {
      const f = e.target.files[0];
      if (!f || !state.currentProject) return;
      const up = await uploadFile(f, "outro");
      state.currentProject.outro_path = up.path;
      updateBrandingStatus();
      showToast("Outro uploaded (click Save Project)");
    });

    $("btnPickMusicForge").addEventListener("click", async () => {
      try {
        const data = await api("/api/v1/ecosystem/musicforge/tracks");
        const tracks = data.tracks || [];
        if (!tracks.length) return showToast("No tracks found in 03 MusicForge", true);
        openPicker(
          "Select BGM from 03 MusicForge",
          tracks
            .map(
              (t) => `<div class="picker-item">
                <div><strong>${escapeHtml(t.title || t.id)}</strong><div class="muted small">${t.bpm || ""} BPM • ${t.duration_sec || ""}s</div></div>
                <button class="btn btn-primary btn-xs pick-mf" data-tid="${escapeHtml(t.id)}">Use BGM</button>
              </div>`
            )
            .join("")
        );
        document.querySelectorAll(".pick-mf").forEach((b) => {
          b.addEventListener("click", async () => {
            const res = await api("/api/v1/ecosystem/musicforge/import", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ track_id: b.getAttribute("data-tid"), project_id: state.currentProject.id }),
            });
            $("projBgmPath").value = res.bgm_path;
            $("pickerModal").classList.add("hidden");
            showToast("✅ Imported BGM from 03 MusicForge");
          });
        });
      } catch (err) {
        showToast("03 MusicForge offline: " + err.message, true);
      }
    });

    $("btnImportPicModelSB").addEventListener("click", async () => {
      try {
        const list = await api("/api/v1/ecosystem/picmodel/storyboards");
        const items = Array.isArray(list) ? list : list.storyboards || list.items || [];
        if (!items.length) return showToast("No storyboards found in 02 PicModel", true);
        openPicker(
          "Import Storyboard from 02 PicModel",
          items
            .map(
              (sb) => `<div class="picker-item">
                <div><strong>${escapeHtml(sb.title || sb.id)}</strong></div>
                <button class="btn btn-primary btn-xs pick-sb" data-sbid="${escapeHtml(sb.id)}">Import</button>
              </div>`
            )
            .join("")
        );
        document.querySelectorAll(".pick-sb").forEach((b) => {
          b.addEventListener("click", async () => {
            const res = await api(`/api/v1/ecosystem/picmodel/import-storyboard/${b.getAttribute("data-sbid")}`, { method: "POST" });
            $("pickerModal").classList.add("hidden");
            await loadProjects(res.project_id);
            showToast(`✅ Imported ${res.scene_count} scenes from 02 PicModel`);
          });
        });
      } catch (err) {
        showToast("02 PicModel offline: " + err.message, true);
      }
    });

    $("pickerClose").addEventListener("click", () => $("pickerModal").classList.add("hidden"));

    $("btnRunFullPipeline").addEventListener("click", async () => {
      const script = $("pipeScript").value.trim();
      if (!script) return showToast("Please paste your script first", true);
      try {
        const job = await api("/api/v1/ecosystem/full-pipeline", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title: $("pipeTitle").value.trim() || "AI Pipeline Video",
            script,
            aspect_ratio: $("pipeAspect").value,
            subtitle_style: $("pipeSubStyle").value,
            voice: $("pipeVoice").value.trim() || "1",
            image_style: $("pipeImageStyle").value.trim() || "cinematic",
            use_voicestudio: $("pipeUseVoice").checked,
            use_picmodel: $("pipeUsePic").checked,
            use_musicforge: $("pipeUseMusic").checked,
            ducking_enabled: $("pipeDucking").checked,
            async_mode: true,
          }),
        });
        updateDockJob(job);
        showToast("🚀 Full Pipeline launched! Watch progress below.");
      } catch (err) {
        showToast("Pipeline error: " + err.message, true);
      }
    });

    $("btnRefreshLibrary").addEventListener("click", loadVideoLibrary);
    $("libCategoryFilter").addEventListener("change", loadVideoLibrary);
    $("btnRefreshHealth").addEventListener("click", loadEcosystemHealth);

    $("btnSaveSettings").addEventListener("click", async () => {
      await api("/api/v1/ecosystem/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          voicestudio_url: $("cfgVoiceUrl").value.trim(),
          voicestudio_api_key: $("cfgVoiceKey").value.trim(),
          picmodel_url: $("cfgPicUrl").value.trim(),
          picmodel_api_key: $("cfgPicKey").value.trim(),
          musicforge_url: $("cfgMusicUrl").value.trim(),
          musicforge_api_key: $("cfgMusicKey").value.trim(),
          flowforge_url: $("cfgFlowUrl").value.trim(),
          flowforge_api_key: $("cfgFlowKey").value.trim(),
          gemini_api_key: $("cfgGeminiKey").value.trim(),
          gemini_veo_model: $("cfgGeminiModel").value.trim(),
          fal_api_key: $("cfgFalKey").value.trim(),
          fal_video_model: $("cfgFalModel").value.trim(),
          runway_api_key: $("cfgRunwayKey").value.trim(),
          runway_video_model: $("cfgRunwayModel").value.trim(),
          local_gpu_worker_url: $("cfgGpuUrl").value.trim(),
          local_gpu_worker_api_key: $("cfgGpuKey").value.trim(),
        }),
      });
      showToast("💾 Settings saved");
      loadEcosystemHealth();
    });

    $("btnToggleConsole").addEventListener("click", () => {
      const con = $("dockConsole");
      con.classList.toggle("hidden");
      $("btnToggleConsole").textContent = con.classList.contains("hidden") ? "Live Console ▲" : "Live Console ▼";
    });

    $("btnCancelJob").addEventListener("click", async () => {
      if (!state.activeJobId) return;
      await api(`/jobs/${state.activeJobId}/cancel`, { method: "POST" });
      showToast("Cancel requested");
    });
  }

  // Boot
  applyTheme();
  applyI18n();
  initBindings();
  loadSystemInfo();
  checkAuthAndBoot();
})();
