const state = {
  user: null,
  video: null,
  sources: {
    pinned_comment: { text: "", songs: [] },
    desc: { text: "", songs: [] },
    pages: { text: "", songs: [] },
    manual: { text: "", songs: [] },
  },
  activeSource: "pinned_comment",
  videoCoverUrl: "",
  customCoverFile: null,
  customCoverPreview: "",
  songs: [], // { id, checked, title, artist, query, candidates, selectedId, matching }
  qrTimer: null,
  qrUnikey: "",
  nextRowId: 1,
  crop: {
    active: false,
    imgW: 0,
    imgH: 0,
    baseScale: 1,
    zoom: 1,
    offsetX: 0,
    offsetY: 0,
    dragging: false,
    startX: 0,
    startY: 0,
    startOffsetX: 0,
    startOffsetY: 0,
  },
};

const CROP_STAGE_SIZE = 320;

const el = (id) => document.getElementById(id);

function showMsg(node, text, type = "error") {
  node.textContent = text;
  node.classList.remove("hidden", "info");
  if (type === "info") node.classList.add("info");
}

function hideMsg(node) {
  node.classList.add("hidden");
  node.textContent = "";
}

async function apiJson(url, options = {}) {
  const resp = await fetch(url, options);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `请求失败 (${resp.status})`);
  }
  return data;
}

// ---------- Auth ----------
async function refreshLoginStatus() {
  try {
    const status = await apiJson("/api/ncm/status");
    state.user = status.logged_in ? status : null;
  } catch {
    state.user = null;
  }
  renderAuth();
}

function renderAuth() {
  const area = el("authArea");
  if (state.user && state.user.logged_in) {
    area.innerHTML = `
      <div class="user-pill">
        <img class="user-avatar" src="${escapeHtml(state.user.avatar || "")}" alt="avatar" />
        <span class="user-name">${escapeHtml(state.user.nickname || "网易云用户")}</span>
        <button class="btn btn-ghost btn-sm" id="btnLogout" type="button">退出</button>
      </div>
    `;
    el("btnLogout").addEventListener("click", async () => {
      await apiJson("/api/ncm/logout", { method: "POST" });
      state.user = null;
      renderAuth();
    });
  } else {
    area.innerHTML = `<button class="btn btn-outline" id="btnOpenLogin" type="button">扫码登录网易云</button>`;
    el("btnOpenLogin").addEventListener("click", openQrModal);
  }
}

async function openQrModal() {
  el("qrModal").classList.remove("hidden");
  switchLoginTab("qr");
}

function switchLoginTab(tab) {
  document.querySelectorAll("#loginTabs .tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.loginTab === tab);
  });
  el("qrTabPane").classList.toggle("hidden", tab !== "qr");
  el("cookieTabPane").classList.toggle("hidden", tab !== "cookie");
  hideMsg(el("cookieLoginStatus"));

  if (tab === "qr") {
    loadQrCode();
  } else if (state.qrTimer) {
    clearInterval(state.qrTimer);
    state.qrTimer = null;
  }
}

async function handleCookieLogin() {
  const cookie = el("ncmCookieInput").value.trim();
  const statusNode = el("cookieLoginStatus");
  hideMsg(statusNode);

  if (!cookie) {
    showMsg(statusNode, "请先粘贴 MUSIC_U 或完整 Cookie");
    return;
  }

  const btn = el("btnCookieLogin");
  btn.disabled = true;
  btn.textContent = "验证中...";

  try {
    const res = await apiJson("/api/ncm/login/cookie", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cookie }),
    });
    state.user = res.user;
    renderAuth();
    closeQrModal();
  } catch (err) {
    showMsg(statusNode, err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "使用 Cookie 登录";
  }
}

function closeQrModal() {
  el("qrModal").classList.add("hidden");
  if (state.qrTimer) {
    clearInterval(state.qrTimer);
    state.qrTimer = null;
  }
}

async function loadQrCode() {
  if (state.qrTimer) {
    clearInterval(state.qrTimer);
    state.qrTimer = null;
  }
  el("qrImage").classList.add("hidden");
  el("qrLoading").classList.remove("hidden");
  el("qrStatusText").textContent = "正在生成二维码...";

  try {
    const data = await apiJson("/api/ncm/qr/create", { method: "POST" });
    state.qrUnikey = data.unikey;
    el("qrImage").src = data.qr_base64;
    el("qrImage").classList.remove("hidden");
    el("qrLoading").classList.add("hidden");
    el("qrStatusText").textContent = "请使用网易云音乐 App 扫码";

    state.qrTimer = setInterval(pollQrStatus, 2000);
  } catch (err) {
    el("qrLoading").textContent = "生成失败";
    el("qrStatusText").textContent = err.message;
  }
}

async function pollQrStatus() {
  if (!state.qrUnikey) return;
  try {
    const res = await apiJson(`/api/ncm/qr/check?unikey=${encodeURIComponent(state.qrUnikey)}`);
    el("qrStatusText").textContent = res.message || "";
    if (res.status === "expired") {
      clearInterval(state.qrTimer);
      state.qrTimer = null;
    } else if (res.status === "confirmed") {
      clearInterval(state.qrTimer);
      state.qrTimer = null;
      state.user = res.user;
      renderAuth();
      setTimeout(closeQrModal, 600);
    }
  } catch {
    // ignore transient poll errors
  }
}

// ---------- Cover Handling ----------
function updateCoverDisplay() {
  const img = el("coverPreview");
  const placeholder = el("coverPlaceholder");
  const resetBtn = el("btnResetCover");
  const cropBtn = el("btnCropCover");

  if (state.customCoverPreview) {
    img.src = state.customCoverPreview;
    img.classList.remove("hidden");
    placeholder.classList.add("hidden");
    resetBtn.disabled = !state.videoCoverUrl;
    cropBtn.disabled = false;
  } else if (state.videoCoverUrl) {
    img.src = `/api/proxy-image?url=${encodeURIComponent(state.videoCoverUrl)}`;
    img.classList.remove("hidden");
    placeholder.classList.add("hidden");
    resetBtn.disabled = true;
    cropBtn.disabled = false;
  } else {
    img.src = "";
    img.classList.add("hidden");
    placeholder.classList.remove("hidden");
    resetBtn.disabled = true;
    cropBtn.disabled = true;
  }
}

function getCurrentCoverSrc() {
  if (state.customCoverPreview) return state.customCoverPreview;
  if (state.videoCoverUrl) return `/api/proxy-image?url=${encodeURIComponent(state.videoCoverUrl)}`;
  return "";
}

function clampCropOffsets() {
  const c = state.crop;
  const scale = c.baseScale * c.zoom;
  const minX = CROP_STAGE_SIZE - c.imgW * scale;
  const minY = CROP_STAGE_SIZE - c.imgH * scale;
  c.offsetX = Math.min(0, Math.max(minX, c.offsetX));
  c.offsetY = Math.min(0, Math.max(minY, c.offsetY));
}

function renderCropTransform() {
  const c = state.crop;
  const scale = c.baseScale * c.zoom;
  const img = el("cropImg");
  img.style.width = `${c.imgW}px`;
  img.style.height = `${c.imgH}px`;
  img.style.transform = `translate3d(${c.offsetX}px, ${c.offsetY}px, 0) scale(${scale})`;
  el("cropZoomSlider").value = c.zoom.toFixed(2);
  el("cropZoomLabel").textContent = `${Math.round(c.zoom * 100)}%`;
}

function resetCropPosition() {
  const c = state.crop;
  c.zoom = 1;
  c.offsetX = (CROP_STAGE_SIZE - c.imgW * c.baseScale) / 2;
  c.offsetY = (CROP_STAGE_SIZE - c.imgH * c.baseScale) / 2;
  clampCropOffsets();
  renderCropTransform();
}

function setCropZoom(newZoom, pivotX = CROP_STAGE_SIZE / 2, pivotY = CROP_STAGE_SIZE / 2) {
  const c = state.crop;
  const clampedZoom = Math.min(4, Math.max(1, newZoom));
  const oldScale = c.baseScale * c.zoom;
  const newScale = c.baseScale * clampedZoom;
  const imgPointX = (pivotX - c.offsetX) / oldScale;
  const imgPointY = (pivotY - c.offsetY) / oldScale;
  c.zoom = clampedZoom;
  c.offsetX = pivotX - imgPointX * newScale;
  c.offsetY = pivotY - imgPointY * newScale;
  clampCropOffsets();
  renderCropTransform();
}

function openCropModal(srcUrl) {
  if (!srcUrl) return;
  const modal = el("cropModal");
  const img = el("cropImg");
  modal.classList.remove("hidden");
  state.crop.active = true;

  img.onload = () => {
    const c = state.crop;
    c.imgW = img.naturalWidth || CROP_STAGE_SIZE;
    c.imgH = img.naturalHeight || CROP_STAGE_SIZE;
    c.baseScale = Math.max(CROP_STAGE_SIZE / c.imgW, CROP_STAGE_SIZE / c.imgH);
    resetCropPosition();
  };
  img.src = srcUrl;
}

function closeCropModal() {
  el("cropModal").classList.add("hidden");
  state.crop.active = false;
  state.crop.dragging = false;
  el("cropStage").classList.remove("dragging");
}

function confirmCrop() {
  const c = state.crop;
  const img = el("cropImg");
  if (!c.imgW || !c.imgH) return;

  const scale = c.baseScale * c.zoom;
  const sx = -c.offsetX / scale;
  const sy = -c.offsetY / scale;
  const sw = CROP_STAGE_SIZE / scale;
  const sh = CROP_STAGE_SIZE / scale;

  const outSize = 800;
  const canvas = document.createElement("canvas");
  canvas.width = outSize;
  canvas.height = outSize;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(img, sx, sy, sw, sh, 0, 0, outSize, outSize);

  canvas.toBlob(
    (blob) => {
      if (!blob) return;
      state.customCoverFile = new File([blob], "cover_cropped.jpg", { type: "image/jpeg" });
      state.customCoverPreview = URL.createObjectURL(blob);
      updateCoverDisplay();
      closeCropModal();
    },
    "image/jpeg",
    0.92
  );
}

// ---------- Song List State ----------
function setSongsFromParsed(parsedList) {
  state.songs = parsedList.map((item) => ({
    id: state.nextRowId++,
    checked: true,
    title: item.title || "",
    artist: item.artist || "",
    query: item.query || item.title || "",
    candidates: [],
    selectedId: null,
    matching: false,
  }));
  renderSongs();
}

function updateSummary() {
  const checked = state.songs.filter((s) => s.checked);
  const matched = checked.filter((s) => s.selectedId);
  el("songSummary").textContent = `已选 ${checked.length} 首 · 已匹配 ${matched.length} 首`;

  const allChecked = state.songs.length > 0 && checked.length === state.songs.length;
  el("chkSelectAll").checked = allChecked;
  el("emptySongs").classList.toggle("hidden", state.songs.length > 0);
}

function formatDuration(ms) {
  if (!ms) return "";
  const totalSec = Math.round(ms / 1000);
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function renderSongs() {
  const container = el("songList");
  container.innerHTML = "";

  for (const song of state.songs) {
    const row = document.createElement("div");
    row.className = `song-row ${song.checked ? "" : "unchecked"}`;

    let selectHtml = "";
    if (song.matching) {
      selectHtml = `<option value="">正在搜索网易云曲库...</option>`;
    } else if (!song.candidates.length) {
      selectHtml = `<option value="">未匹配（可点右侧重新搜索或跳过）</option>`;
    } else {
      selectHtml = song.candidates
        .map((c) => {
          const dur = formatDuration(c.duration_ms);
          const feeTag = c.fee === 1 ? " [VIP]" : "";
          const label = `${c.name} - ${c.artists || "未知歌手"}${c.album ? `《${c.album}》` : ""}${dur ? ` (${dur})` : ""}${feeTag}`;
          const selected = Number(song.selectedId) === Number(c.id) ? "selected" : "";
          return `<option value="${c.id}" ${selected}>${escapeHtml(label)}</option>`;
        })
        .join("");
      selectHtml += `<option value="" ${!song.selectedId ? "selected" : ""}>-- 跳过此曲 --</option>`;
    }

    const selectCls = song.selectedId ? "select matched" : "select unmatched";

    row.innerHTML = `
      <div class="col-check">
        <input type="checkbox" class="row-check" ${song.checked ? "checked" : ""} />
      </div>
      <div class="col-title">
        <input type="text" class="input row-title" value="${escapeHtml(song.title)}" placeholder="歌曲名" />
      </div>
      <div class="col-artist">
        <input type="text" class="input row-artist" value="${escapeHtml(song.artist)}" placeholder="歌手（可选）" />
      </div>
      <div class="col-match">
        <select class="${selectCls}">${selectHtml}</select>
      </div>
      <div class="col-actions">
        <button class="icon-btn row-research" type="button" title="重新搜索这首歌">↻</button>
        <button class="icon-btn danger row-delete" type="button" title="删除">✕</button>
      </div>
    `;

    row.querySelector(".row-check").addEventListener("change", (e) => {
      song.checked = e.target.checked;
      row.classList.toggle("unchecked", !song.checked);
      updateSummary();
    });

    row.querySelector(".row-title").addEventListener("input", (e) => {
      song.title = e.target.value;
      song.query = `${song.title} ${song.artist}`.trim();
    });

    row.querySelector(".row-artist").addEventListener("input", (e) => {
      song.artist = e.target.value;
      song.query = `${song.title} ${song.artist}`.trim();
    });

    row.querySelector("select").addEventListener("change", (e) => {
      song.selectedId = e.target.value ? Number(e.target.value) : null;
      e.target.className = song.selectedId ? "select matched" : "select unmatched";
      updateSummary();
    });

    row.querySelector(".row-research").addEventListener("click", () => matchSingleSong(song));

    row.querySelector(".row-delete").addEventListener("click", () => {
      state.songs = state.songs.filter((s) => s.id !== song.id);
      renderSongs();
    });

    container.appendChild(row);
  }

  updateSummary();
}

async function matchSongs(targetSongs) {
  if (!targetSongs.length) return;
  targetSongs.forEach((s) => (s.matching = true));
  renderSongs();

  try {
    const payload = targetSongs.map((s) => ({
      title: s.title,
      artist: s.artist,
      query: `${s.title} ${s.artist}`.trim(),
    }));
    const res = await apiJson("/api/ncm/match", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ songs: payload }),
    });
    const matches = res.matches || [];
    targetSongs.forEach((song, idx) => {
      song.matching = false;
      const candidates = matches[idx] || [];
      song.candidates = candidates;
      song.selectedId = candidates.length ? candidates[0].id : null;
    });
  } catch (err) {
    targetSongs.forEach((s) => (s.matching = false));
    showMsg(el("createError"), `匹配曲库失败: ${err.message}`);
  }
  renderSongs();
}

async function matchSingleSong(song) {
  await matchSongs([song]);
}

// ---------- Source Switching ----------
function switchSourceTab(sourceKey) {
  state.activeSource = sourceKey;
  document.querySelectorAll("#sourceTabs .tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.source === sourceKey);
  });

  const src = state.sources[sourceKey] || { text: "", songs: [] };
  el("sourceTextarea").value = src.text || "";
  if (sourceKey !== "manual" && src.songs) {
    setSongsFromParsed(src.songs);
    if (src.songs.length) {
      matchSongs(state.songs);
    }
  }
}

// ---------- Parse Bilibili Video ----------
async function handleParseVideo() {
  const url = el("biliUrlInput").value.trim();
  const cookie = el("biliCookieInput").value.trim();
  const statusNode = el("parseStatus");
  hideMsg(statusNode);
  hideMsg(el("createError"));
  el("successBanner").classList.add("hidden");

  if (!url) {
    showMsg(statusNode, "请先输入 B 站视频链接或 BV 号");
    return;
  }

  const btn = el("btnParseVideo");
  btn.disabled = true;
  btn.querySelector(".btn-text").textContent = "解析中...";

  try {
    const data = await apiJson("/api/bili/parse", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, cookie: cookie || null }),
    });

    state.video = data.video;
    state.sources.pinned_comment = data.sources.pinned_comment;
    state.sources.desc = data.sources.desc;
    state.sources.pages = data.sources.pages;

    el("countPinned").textContent = data.sources.pinned_comment.songs.length;
    el("countDesc").textContent = data.sources.desc.songs.length;
    el("countPages").textContent = data.sources.pages.songs.length;

    el("playlistNameInput").value = sanitizePlaylistName(data.video.title || "");
    updatePlaylistNameCount();
    state.videoCoverUrl = data.video.pic || "";
    state.customCoverFile = null;
    state.customCoverPreview = "";
    updateCoverDisplay();

    const metaTag = el("videoMetaTag");
    metaTag.textContent = `${data.video.bvid}${data.video.owner ? ` · UP: ${data.video.owner}` : ""}`;
    metaTag.classList.remove("hidden");

    el("commentNoteText").textContent = data.video.comment_note || "";
    el("workspace").classList.remove("hidden");

    const defSource = data.default_source || "pinned_comment";
    state.activeSource = defSource;
    document.querySelectorAll("#sourceTabs .tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.source === defSource);
    });
    el("sourceTextarea").value = (state.sources[defSource] || {}).text || "";

    setSongsFromParsed(data.songs || []);
    if (state.songs.length) {
      await matchSongs(state.songs);
    } else {
      showMsg(
        statusNode,
        "已获取视频信息，但当前默认位置未提取到歌曲，请切换“视频简介/分P列表”或手动粘贴歌单文本。",
        "info"
      );
    }
  } catch (err) {
    showMsg(statusNode, err.message);
  } finally {
    btn.disabled = false;
    btn.querySelector(".btn-text").textContent = "解析视频";
  }
}

async function handleReparseText() {
  const text = el("sourceTextarea").value;
  state.sources[state.activeSource].text = text;
  const res = await apiJson("/api/parse-text", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  const songs = res.songs || [];
  state.sources[state.activeSource].songs = songs;
  setSongsFromParsed(songs);
  if (songs.length) {
    await matchSongs(state.songs);
  }
}

async function handleCreatePlaylist() {
  const errNode = el("createError");
  const successNode = el("successBanner");
  hideMsg(errNode);
  successNode.classList.add("hidden");

  if (!state.user || !state.user.logged_in) {
    await openQrModal();
    return;
  }

  const name = el("playlistNameInput").value.trim() || "B站导入歌单";
  const trackIds = state.songs
    .filter((s) => s.checked && s.selectedId)
    .map((s) => Number(s.selectedId));

  if (!trackIds.length) {
    showMsg(errNode, "请先勾选并匹配至少 1 首歌曲");
    return;
  }

  const btn = el("btnCreatePlaylist");
  btn.disabled = true;
  btn.textContent = "正在创建歌单...";

  try {
    const formData = new FormData();
    formData.append("name", name);
    formData.append("track_ids", JSON.stringify(trackIds));
    if (state.customCoverFile) {
      formData.append("cover_file", state.customCoverFile);
    } else if (state.videoCoverUrl) {
      formData.append("cover_url", state.videoCoverUrl);
    }

    const res = await apiJson("/api/ncm/playlist/create", {
      method: "POST",
      body: formData,
    });

    const coverTip = res.cover_uploaded
      ? "封面已同步上传"
      : res.cover_message || "（未上传封面）";
    const errTip = res.add_error ? ` · 添歌异常：${res.add_error}` : "";

    successNode.innerHTML = `
      <div>
        <strong>${res.added_count > 0 ? "创建成功！" : "歌单已建，但部分/全部歌曲未导入"}</strong>已导入 ${res.added_count} 首歌曲 · ${escapeHtml(coverTip)}${escapeHtml(errTip)}
      </div>
      <a href="${escapeHtml(res.url)}" target="_blank" rel="noopener">在网易云音乐中打开 ↗</a>
    `;
    successNode.classList.remove("hidden");
  } catch (err) {
    if (err.message.includes("登录")) {
      await refreshLoginStatus();
      await openQrModal();
    }
    showMsg(errNode, err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "一键创建网易云歌单";
  }
}

function sanitizePlaylistName(name) {
  return String(name || "")
    .normalize("NFKC")
    .replace(/[\u{10000}-\u{10FFFF}\uFE0F\u200D]/gu, "")
    .replace(/\s+/g, " ")
    .trim();
}

function updatePlaylistNameCount() {
  const len = el("playlistNameInput").value.trim().length;
  const node = el("playlistNameCount");
  if (len > 40) {
    node.textContent = `${len} / 40（超出上限，建议精简，否则建单时将截取前 40 字）`;
    node.classList.add("over");
  } else {
    node.textContent = `${len} / 40`;
    node.classList.remove("over");
  }
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// ---------- Event Listeners ----------
document.addEventListener("DOMContentLoaded", () => {
  refreshLoginStatus();
  updatePlaylistNameCount();

  el("playlistNameInput").addEventListener("input", updatePlaylistNameCount);

  el("btnParseVideo").addEventListener("click", handleParseVideo);
  el("biliUrlInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") handleParseVideo();
  });

  el("btnManualMode").addEventListener("click", () => {
    el("workspace").classList.remove("hidden");
    switchSourceTab("manual");
    el("sourceTextarea").focus();
  });

  el("btnToggleCookie").addEventListener("click", () => {
    const box = el("cookieBox");
    const hidden = box.classList.toggle("hidden");
    el("btnToggleCookie").textContent = `${hidden ? "▸" : "▾"} 高级：B站 Cookie（可选，用于抓取风控评论）`;
  });

  el("coverWrapper").addEventListener("click", () => el("coverFileInput").click());
  el("coverFileInput").addEventListener("change", (e) => {
    const file = e.target.files[0];
    if (!file) return;
    state.customCoverFile = file;
    state.customCoverPreview = URL.createObjectURL(file);
    updateCoverDisplay();
    openCropModal(state.customCoverPreview);
  });
  el("btnCropCover").addEventListener("click", () => openCropModal(getCurrentCoverSrc()));
  el("btnResetCover").addEventListener("click", () => {
    state.customCoverFile = null;
    state.customCoverPreview = "";
    el("coverFileInput").value = "";
    updateCoverDisplay();
  });

  // Crop modal events
  const cropStage = el("cropStage");
  cropStage.addEventListener("mousedown", (e) => {
    if (!state.crop.active) return;
    e.preventDefault();
    state.crop.dragging = true;
    state.crop.startX = e.clientX;
    state.crop.startY = e.clientY;
    state.crop.startOffsetX = state.crop.offsetX;
    state.crop.startOffsetY = state.crop.offsetY;
    cropStage.classList.add("dragging");
  });
  window.addEventListener("mousemove", (e) => {
    if (!state.crop.dragging) return;
    state.crop.offsetX = state.crop.startOffsetX + (e.clientX - state.crop.startX);
    state.crop.offsetY = state.crop.startOffsetY + (e.clientY - state.crop.startY);
    clampCropOffsets();
    renderCropTransform();
  });
  window.addEventListener("mouseup", () => {
    if (!state.crop.dragging) return;
    state.crop.dragging = false;
    cropStage.classList.remove("dragging");
  });
  cropStage.addEventListener(
    "wheel",
    (e) => {
      if (!state.crop.active) return;
      e.preventDefault();
      const rect = cropStage.getBoundingClientRect();
      const pivotX = e.clientX - rect.left;
      const pivotY = e.clientY - rect.top;
      const factor = e.deltaY < 0 ? 1.1 : 1 / 1.1;
      setCropZoom(state.crop.zoom * factor, pivotX, pivotY);
    },
    { passive: false }
  );
  el("cropZoomSlider").addEventListener("input", (e) => {
    setCropZoom(parseFloat(e.target.value));
  });
  el("btnCropReset").addEventListener("click", resetCropPosition);
  el("btnCropCancel").addEventListener("click", closeCropModal);
  el("btnCloseCropModal").addEventListener("click", closeCropModal);
  el("btnCropConfirm").addEventListener("click", confirmCrop);
  el("cropModal").addEventListener("click", (e) => {
    if (e.target === el("cropModal")) closeCropModal();
  });

  document.querySelectorAll("#sourceTabs .tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchSourceTab(btn.dataset.source));
  });

  el("btnReparseText").addEventListener("click", handleReparseText);

  el("btnMatchAll").addEventListener("click", () => {
    const target = state.songs.filter((s) => s.checked);
    matchSongs(target.length ? target : state.songs);
  });

  el("btnAddSong").addEventListener("click", () => {
    state.songs.push({
      id: state.nextRowId++,
      checked: true,
      title: "",
      artist: "",
      query: "",
      candidates: [],
      selectedId: null,
      matching: false,
    });
    renderSongs();
  });

  el("chkSelectAll").addEventListener("change", (e) => {
    const checked = e.target.checked;
    state.songs.forEach((s) => (s.checked = checked));
    renderSongs();
  });

  el("btnCreatePlaylist").addEventListener("click", handleCreatePlaylist);
  el("btnCloseModal").addEventListener("click", closeQrModal);
  el("btnRefreshQr").addEventListener("click", loadQrCode);
  document.querySelectorAll("#loginTabs .tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchLoginTab(btn.dataset.loginTab));
  });
  el("btnCookieLogin").addEventListener("click", handleCookieLogin);
  el("qrModal").addEventListener("click", (e) => {
    if (e.target === el("qrModal")) closeQrModal();
  });
});
