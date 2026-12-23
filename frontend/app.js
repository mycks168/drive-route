(() => {
  "use strict";

  const CONFIG = window.DRIVE_ROUTE_CONFIG || {};
  const API_TOKEN = CONFIG.apiToken || "";
  const MAX_VIA_COUNT = 3;
  const MOVE_DEBOUNCE_MS = 350;
  const PAN_STEP_RATIO = 0.35;
  const MIN_PAN_STEP = -10;
  const MAX_PAN_STEP = 10;
  const ROUTE_COLORS = ["#1d4ed8", "#db2777", "#7c3aed", "#0f766e", "#b45309", "#be123c"];

  const urlParams = new URLSearchParams(window.location.search);
  const IS_EMBED = urlParams.get("embed") === "1" || urlParams.get("embed") === "true";
  const INIT_ZOOM_RAW = Number.parseInt(urlParams.get("zoom") || "", 10);
  const INIT_ZOOM = Number.isFinite(INIT_ZOOM_RAW) ? Math.min(18, Math.max(4, INIT_ZOOM_RAW)) : null;
  const INIT_ZOOM_OFFSET_RAW = Number.parseInt(urlParams.get("zoom_offset") || "", 10);
  const INIT_ZOOM_OFFSET = Number.isFinite(INIT_ZOOM_OFFSET_RAW)
    ? Math.min(6, Math.max(-6, INIT_ZOOM_OFFSET_RAW))
    : 0;
  const INIT_PAN_X_RAW = Number.parseInt(urlParams.get("pan_x") || "", 10);
  const INIT_PAN_X = Number.isFinite(INIT_PAN_X_RAW)
    ? Math.min(MAX_PAN_STEP, Math.max(MIN_PAN_STEP, INIT_PAN_X_RAW))
    : 0;
  const INIT_PAN_Y_RAW = Number.parseInt(urlParams.get("pan_y") || "", 10);
  const INIT_PAN_Y = Number.isFinite(INIT_PAN_Y_RAW)
    ? Math.min(MAX_PAN_STEP, Math.max(MIN_PAN_STEP, INIT_PAN_Y_RAW))
    : 0;

  if (IS_EMBED) {
    document.body.classList.add("is-embed");
  }

  const map = L.map("map", { zoomControl: true }).setView([35.68, 137.8], INIT_ZOOM || 7);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: "&copy; OpenStreetMap contributors",
  }).addTo(map);

  let routeLayers = [];
  let markerLayers = [];
  let regMapLayers = [];
  let flowMapLayers = [];
  let moveTimer = null;

  /**
   * 外部テキストをHTMLポップアップへ安全に埋め込むためエスケープする。
   */
  function escapeHtml(raw) {
    return String(raw || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  /**
   * Bearer認証付きでJSON APIを呼び出す。
   */
  async function apiFetch(path, options = {}) {
    const res = await fetch(path, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${API_TOKEN}`,
        ...(options.headers || {}),
      },
      cache: "no-store",
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
    return data;
  }

  /**
   * 秒数を「X時間Y分」または「Y分」へ整形する。
   */
  function formatDuration(sec) {
    const mins = Math.max(1, Math.round(sec / 60));
    const hours = Math.floor(mins / 60);
    const rem = mins % 60;
    return hours > 0 ? `${hours}時間${rem}分` : `${rem}分`;
  }

  /**
   * 経由地入力行を1件追加する（最大3件）。
   */
  function addViaInputRow(initialValue = "") {
    const container = document.getElementById("via-container");
    if (container.children.length >= MAX_VIA_COUNT) return;
    const row = document.createElement("div");
    row.className = "via-row";

    const input = document.createElement("input");
    input.type = "text";
    input.maxLength = 100;
    input.className = "via-input";
    input.placeholder = "経由地（例: 首都高速湾岸線、富山駅）";
    input.value = initialValue;

    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "btn-secondary";
    removeBtn.textContent = "削除";
    removeBtn.addEventListener("click", () => {
      row.remove();
      syncAddViaButtonState();
    });

    row.append(input, removeBtn);
    container.appendChild(row);
    syncAddViaButtonState();
  }

  /**
   * 経由地件数に応じて追加ボタンの有効／無効を切り替える。
   */
  function syncAddViaButtonState() {
    const container = document.getElementById("via-container");
    const addBtn = document.getElementById("add-via-btn");
    addBtn.disabled = container.children.length >= MAX_VIA_COUNT;
  }

  /**
   * 入力済み経由地リストを取得する。
   */
  function collectVias() {
    return Array.from(document.querySelectorAll(".via-input"))
      .map((el) => el.value.trim())
      .filter((val) => val.length > 0)
      .slice(0, MAX_VIA_COUNT);
  }

  /**
   * 地図上のルートと発着マーカーを削除する。
   */
  function clearRouteLayers() {
    for (const pair of routeLayers) {
      map.removeLayer(pair.casing);
      map.removeLayer(pair.line);
    }
    for (const marker of markerLayers) map.removeLayer(marker);
    routeLayers = [];
    markerLayers = [];
  }

  /**
   * 選択ルートを最前面の実線太線で強調し、非選択ルートを破線で表示する。
   */
  function highlightRoute(idx) {
    routeLayers.forEach((pair, i) => {
      const isSelected = i === idx;
      pair.casing.setStyle({ weight: isSelected ? 10 : 8, opacity: isSelected ? 0.92 : 0.82 });
      pair.line.setStyle({
        weight: isSelected ? 6 : 5,
        opacity: isSelected ? 0.98 : 0.86,
        dashArray: isSelected ? null : "10, 8",
      });
    });
    const activePair = routeLayers[idx];
    if (activePair) {
      activePair.casing.bringToFront();
      activePair.line.bringToFront();
    }
    document.querySelectorAll(".route-card").forEach((el, i) => {
      el.classList.toggle("is-selected", i === idx);
    });
  }

  /**
   * URLクエリで指定されたパン段階（画面幅・高さ比）だけ地図表示位置を平行移動する。
   */
  function applyInitialPan() {
    if (INIT_PAN_X === 0 && INIT_PAN_Y === 0) return;
    const size = map.getSize();
    map.panBy([INIT_PAN_X * size.x * PAN_STEP_RATIO, INIT_PAN_Y * size.y * PAN_STEP_RATIO], {
      animate: false,
    });
  }

  /**
   * ルート比較結果をサイドバーとLeaflet地図へ描画する。
   */
  function renderRoutes(data) {
    clearRouteLayers();
    const listEl = document.getElementById("route-list");
    const summaryEl = document.getElementById("route-summary");
    const warnEl = document.getElementById("route-warnings");
    listEl.replaceChildren();

    summaryEl.textContent = data.summary_text || "";
    summaryEl.hidden = !data.summary_text;

    const warnings = Array.isArray(data.warnings) ? data.warnings : [];
    warnEl.textContent = warnings.join(" / ");
    warnEl.hidden = warnings.length === 0;

    const bounds = L.latLngBounds([]);
    const startMarker = L.circleMarker([data.origin.latitude, data.origin.longitude], {
      radius: 7,
      color: "#ffffff",
      fillColor: "#1d4ed8",
      fillOpacity: 1,
      weight: 2,
    })
      .bindPopup(`出発: ${escapeHtml(data.origin.label)}`)
      .addTo(map);
    const endMarker = L.circleMarker([data.destination.latitude, data.destination.longitude], {
      radius: 7,
      color: "#ffffff",
      fillColor: "#ef4444",
      fillOpacity: 1,
      weight: 2,
    })
      .bindPopup(`目的: ${escapeHtml(data.destination.label)}`)
      .addTo(map);
    markerLayers.push(startMarker, endMarker);
    bounds.extend([data.origin.latitude, data.origin.longitude]);
    bounds.extend([data.destination.latitude, data.destination.longitude]);

    (data.routes || []).forEach((route, idx) => {
      const color = ROUTE_COLORS[idx % ROUTE_COLORS.length];
      if (Array.isArray(route.points) && route.points.length > 0) {
        const casing = L.polyline(route.points, {
          color: "#ffffff",
          weight: idx === 0 ? 10 : 8,
          opacity: idx === 0 ? 0.92 : 0.82,
          lineCap: "round",
          lineJoin: "round",
        })
          .on("click", () => highlightRoute(idx))
          .addTo(map);
        const line = L.polyline(route.points, {
          color,
          weight: idx === 0 ? 6 : 5,
          opacity: idx === 0 ? 0.98 : 0.86,
          dashArray: idx === 0 ? null : "10, 8",
          lineCap: "round",
          lineJoin: "round",
        })
          .on("click", () => highlightRoute(idx))
          .addTo(map);
        routeLayers.push({ casing, line });
        bounds.extend(line.getBounds());
      }

      const card = document.createElement("div");
      card.className = "route-card" + (idx === 0 ? " is-selected" : "");
      card.style.borderLeftColor = color;
      card.addEventListener("click", () => highlightRoute(idx));

      const delayMin = Math.round((route.delay_seconds || 0) / 60);
      const diffMin = Math.round((route.diff_from_primary_seconds || 0) / 60);
      const diffLabel = route.is_primary
        ? "最速基準"
        : diffMin >= 0
          ? `メイン比 +${diffMin}分`
          : `メイン比 ${diffMin}分`;

      const top = document.createElement("div");
      top.className = "route-card-top";
      const title = document.createElement("span");
      title.className = "route-title";
      const dot = document.createElement("span");
      dot.className = "route-color-dot";
      dot.style.backgroundColor = color;
      title.append(dot, `[${route.label}] ${route.description}`);
      const time = document.createElement("span");
      time.className = "route-time";
      time.textContent = formatDuration(route.duration_seconds);
      top.append(title, time);

      const meta = document.createElement("div");
      meta.className = "route-meta";
      const dist = document.createElement("span");
      dist.textContent = `${route.distance_km} km`;
      const diff = document.createElement("span");
      diff.textContent = diffLabel;
      meta.append(dist, diff);
      if (delayMin > 0) {
        const delay = document.createElement("span");
        delay.className = "delay-tag";
        delay.textContent = `遅延 +${delayMin}分`;
        meta.append(delay);
      }

      card.append(top, meta);
      listEl.appendChild(card);
    });

    if (bounds.isValid()) {
      map.invalidateSize();
      map.fitBounds(bounds, { padding: [24, 24], animate: false });
      if (INIT_ZOOM !== null) {
        map.setZoom(INIT_ZOOM, { animate: false });
      } else if (INIT_ZOOM_OFFSET !== 0) {
        const targetZoom = Math.min(18, Math.max(4, map.getZoom() + INIT_ZOOM_OFFSET));
        map.setZoom(targetZoom, { animate: false });
      }
      applyInitialPan();
    }
    if (routeLayers.length > 0) highlightRoute(0);
  }

  /**
   * 複数ルート・経由地比較APIを呼び出す。
   */
  async function runCompare(origin, destination, vias, avoidHighways = false) {
    const statusEl = document.getElementById("route-status");
    const btn = document.getElementById("search-btn");
    statusEl.textContent = "検索中...";
    btn.disabled = true;
    try {
      const data = await apiFetch("/api/routes/compare", {
        method: "POST",
        body: JSON.stringify({
          origin,
          destination,
          vias,
          avoid_highways: avoidHighways,
          avoid_tolls: avoidHighways,
        }),
      });
      renderRoutes(data);
      statusEl.textContent = `${data.routes.length}ルート取得`;
    } catch (err) {
      statusEl.textContent = `エラー: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  }

  /**
   * iHighway 準拠の規制種別カラーを返す。
   */
  function regulationColor(kind) {
    if (kind === "closed" || kind === "ramp") return "#111827";
    if (kind === "jam") return "#ef4444";
    if (kind === "snowTires") return "#38bdf8";
    return "#f97316";
  }

  /**
   * 規制バッジCSSクラスを返す。
   */
  function regulationBadgeClass(kind) {
    if (kind === "closed" || kind === "ramp") return "is-closed";
    if (kind === "jam") return "is-jam";
    if (kind === "snowTires") return "is-snow";
    return "";
  }

  /**
   * 上り・下りに応じた平行オフセット量（px）を返す。
   */
  function directionOffsetPx(direction) {
    const text = direction || "";
    if (text.includes("上り") || text.includes("内回")) return 4.5;
    if (text.includes("下り") || text.includes("外回")) return -4.5;
    return 0;
  }

  /**
   * ポリラインを進行方向左手側へ指定ピクセル平行移動する。
   */
  function offsetPolylineByPx(latLngs, offsetPx) {
    if (!offsetPx || latLngs.length < 2) return latLngs;
    const pts = latLngs.map(([lat, lng]) => map.latLngToLayerPoint([lat, lng]));
    const shifted = pts.map((pt, i) => {
      const prev = pts[Math.max(0, i - 1)];
      const next = pts[Math.min(pts.length - 1, i + 1)];
      const dx = next.x - prev.x;
      const dy = next.y - prev.y;
      const len = Math.hypot(dx, dy);
      if (len < 1e-6) return pt;
      return L.point(pt.x + (-dy / len) * offsetPx, pt.y + (dx / len) * offsetPx);
    });
    return shifted.map((pt) => {
      const ll = map.layerPointToLatLng(pt);
      return [ll.lat, ll.lng];
    });
  }

  /**
   * 規制レイヤーを消去する。
   */
  function clearRegulationLayers() {
    for (const layer of regMapLayers) map.removeLayer(layer);
    regMapLayers = [];
  }

  /**
   * 高速道路規制を地図へ描画する。
   */
  function plotRegulationsOnMap(items) {
    clearRegulationLayers();
    const zOrder = {
      snowTires: 1,
      speed: 1,
      underRegulation: 1,
      laneRestriction: 2,
      accident: 3,
      jam: 4,
      ramp: 5,
      closed: 6,
    };
    const sorted = [...items].sort((a, b) => (zOrder[a.kind] || 0) - (zOrder[b.kind] || 0));

    for (const item of sorted) {
      if (!Array.isArray(item.points) || item.points.length === 0) continue;
      const color = regulationColor(item.kind);
      const jamText = item.jam_distance_km ? ` ${item.jam_distance_km}km` : "";
      const passText = item.passing_time ? `（通過 ${item.passing_time}）` : "";
      const reasonText = item.reason && item.reason !== item.kind_label ? ` / ${item.reason}` : "";
      const popupHtml =
        `<b>[${escapeHtml(item.kind_label + jamText)}]</b> ` +
        `${escapeHtml(item.road_name)} ${escapeHtml(item.direction)}<br>` +
        `${escapeHtml(item.section + reasonText + passText)}`;

      const offsetPx = directionOffsetPx(item.direction);
      const drawPoints =
        item.points.length >= 2 ? offsetPolylineByPx(item.points, offsetPx) : item.points;

      if (drawPoints.length >= 2) {
        if (item.kind === "closed" || item.kind === "ramp") {
          const halo = L.polyline(drawPoints, { color: "#ffffff", weight: 8, opacity: 0.85 }).addTo(map);
          regMapLayers.push(halo);
        }
        const seg = L.polyline(drawPoints, {
          color,
          weight: item.kind === "closed" ? 5 : 4.5,
          opacity: 0.95,
        })
          .bindPopup(popupHtml)
          .addTo(map);
        regMapLayers.push(seg);
      }

      const midPoint = drawPoints[Math.floor(drawPoints.length / 2)];
      const marker = L.circleMarker(midPoint, {
        radius: 6,
        color: "#ffffff",
        fillColor: color,
        fillOpacity: 0.95,
        weight: 2,
      })
        .bindPopup(popupHtml)
        .addTo(map);
      regMapLayers.push(marker);
    }
  }

  /**
   * 規制一覧をサイドバーへ描画する。
   */
  function renderRegulationList(items) {
    const listEl = document.getElementById("reg-list");
    listEl.replaceChildren();
    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "muted";
      empty.textContent = "該当する規制情報はありません。";
      listEl.appendChild(empty);
      return;
    }
    for (const item of items) {
      const row = document.createElement("div");
      row.className = "reg-item";

      const badge = document.createElement("span");
      badge.className = `reg-kind ${regulationBadgeClass(item.kind)}`;
      badge.textContent = item.kind_label;

      const title = document.createElement("strong");
      title.textContent = `${item.road_name} ${item.direction}`;

      const detail = document.createElement("div");
      const reason = item.reason && item.reason !== item.kind_label ? `（${item.reason}）` : "";
      const pass = item.passing_time ? ` / 通過 ${item.passing_time}` : "";
      detail.textContent = `${item.section}${reason}${pass}`;

      row.append(badge, title, detail);
      listEl.appendChild(row);
    }
  }

  /**
   * 現在の地図表示範囲の BBOX クエリ文字列を返す。
   */
  function currentMapBboxParam() {
    const b = map.getBounds();
    return `${b.getSouth().toFixed(4)},${b.getWest().toFixed(4)},${b.getNorth().toFixed(4)},${b.getEast().toFixed(4)}`;
  }

  /**
   * 高速道路規制を取得して地図と一覧へ反映する。
   */
  async function loadRegulations() {
    const statusEl = document.getElementById("reg-status");
    const road = document.getElementById("reg-road").value.trim();
    const kind = document.getElementById("reg-kind").value;
    const bboxOnly = document.getElementById("bbox-only").checked;

    const params = new URLSearchParams();
    if (road) params.set("road", road);
    if (kind) params.set("kind", kind);
    if (bboxOnly) params.set("bbox", currentMapBboxParam());

    statusEl.textContent = "取得中...";
    try {
      const data = await apiFetch(`/api/regulations?${params.toString()}`);
      plotRegulationsOnMap(data.items || []);
      renderRegulationList(data.items || []);
      statusEl.textContent = `${data.total_count}件`;
    } catch (err) {
      statusEl.textContent = `エラー: ${err.message}`;
    }
  }

  /**
   * リアルタイム渋滞線レイヤーを消去する。
   */
  function clearFlowLayers() {
    for (const layer of flowMapLayers) map.removeLayer(layer);
    flowMapLayers = [];
  }

  /**
   * HERE リアルタイム渋滞線を取得して地図へ描画する。
   */
  async function loadTrafficFlow() {
    const statusEl = document.getElementById("flow-status");
    const enabled = document.getElementById("flow-enabled").checked;
    if (!enabled) {
      clearFlowLayers();
      statusEl.textContent = "渋滞線: OFF";
      return;
    }

    const params = new URLSearchParams({ bbox: currentMapBboxParam() });
    try {
      const data = await apiFetch(`/api/traffic/flow?${params.toString()}`);
      clearFlowLayers();
      if (data.omitted_reason) {
        statusEl.textContent = data.omitted_reason;
        return;
      }
      const levelColors = { closed: "#111827", jam: "#ef4444", crowded: "#f97316" };
      for (const seg of data.segments || []) {
        if (!Array.isArray(seg.points) || seg.points.length < 2) continue;
        const line = L.polyline(seg.points, {
          color: levelColors[seg.level] || "#f97316",
          weight: 4,
          opacity: 0.85,
        }).addTo(map);
        flowMapLayers.push(line);
      }
      statusEl.textContent = `渋滞・混雑線: ${data.total_count}区間`;
    } catch (err) {
      clearFlowLayers();
      statusEl.textContent = `渋滞線エラー: ${err.message}`;
    }
  }

  /**
   * 地図移動後にデバウンスして規制・渋滞を再取得する。
   */
  function scheduleViewportRefresh() {
    if (moveTimer) clearTimeout(moveTimer);
    moveTimer = setTimeout(() => {
      loadRegulations();
      loadTrafficFlow();
    }, MOVE_DEBOUNCE_MS);
  }

  document.getElementById("add-via-btn").addEventListener("click", () => addViaInputRow(""));
  document.getElementById("search-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const origin = document.getElementById("origin-input").value.trim();
    const destination = document.getElementById("destination-input").value.trim();
    if (!origin || !destination) {
      document.getElementById("route-status").textContent = "出発地と目的地を入力してください。";
      return;
    }
    const avoidHighways = document.getElementById("avoid-highways").checked;
    runCompare(origin, destination, collectVias(), avoidHighways);
  });
  document.getElementById("reg-refresh-btn").addEventListener("click", () => {
    loadRegulations();
    loadTrafficFlow();
  });
  document.getElementById("reg-kind").addEventListener("change", loadRegulations);
  document.getElementById("bbox-only").addEventListener("change", loadRegulations);
  document.getElementById("flow-enabled").addEventListener("change", loadTrafficFlow);
  map.on("moveend", scheduleViewportRefresh);

  const initOrigin = (urlParams.get("origin") || "").trim();
  const initDest = (urlParams.get("destination") || "").trim();
  const initVias = urlParams
    .getAll("via")
    .map((v) => v.trim())
    .filter((v) => v.length > 0)
    .slice(0, MAX_VIA_COUNT);

  const initAvoidHighways =
    urlParams.get("avoid_highways") === "1" ||
    urlParams.get("avoid_highways") === "true" ||
    urlParams.get("avoid_tolls") === "1";

  if (initOrigin) document.getElementById("origin-input").value = initOrigin;
  if (initDest) document.getElementById("destination-input").value = initDest;
  document.getElementById("avoid-highways").checked = initAvoidHighways;
  for (const via of initVias) addViaInputRow(via);

  if (initOrigin && initDest) {
    runCompare(initOrigin, initDest, initVias, initAvoidHighways);
  } else {
    map.invalidateSize();
    applyInitialPan();
  }
  loadRegulations();
  loadTrafficFlow();
})();
