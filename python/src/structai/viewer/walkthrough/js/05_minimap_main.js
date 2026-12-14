(function (WT) {
  "use strict";

  // ---------------------------------------------------------------------------
  // 2D Minimap Radar & Main Animation / GLB Loader Loop
  // ---------------------------------------------------------------------------
  const MM_CSS_SIZE = 200;
  let mmCtx = null;
  let _mmCamFwd = null;

  function getActiveMinimapData() {
    const S = WT.state;
    const st = S.stories[S.player.activeStoryIndex];
    if (st && S.minimapStories[st.name]) return S.minimapStories[st.name];
    const keys = Object.keys(S.minimapStories);
    return keys.length > 0 ? S.minimapStories[keys[0]] : null;
  }
  WT.getActiveMinimapData = getActiveMinimapData;

  function computeMinimapTransform(mmData) {
    const S = WT.state;
    const bounds = S.bounds;
    const pad = 14;
    const b = (mmData && mmData.bounds) || [
      bounds.min[0],
      bounds.max[0],
      -bounds.max[2],
      -bounds.min[2],
    ];
    const xmin = b[0];
    const xmax = b[1];
    const ymin = b[2];
    const ymax = b[3];
    const dx = Math.max(xmax - xmin, 1.0);
    const dy = Math.max(ymax - ymin, 1.0);
    const drawW = MM_CSS_SIZE - pad * 2;
    const drawH = MM_CSS_SIZE - pad * 2;
    const scale = Math.min(drawW / dx, drawH / dy);
    const offsetX = pad + (drawW - dx * scale) * 0.5;
    const offsetY = pad + (drawH - dy * scale) * 0.5;
    S.minimapTransform = { xmin, xmax, ymin, ymax, scale, offsetX, offsetY };
    return S.minimapTransform;
  }
  WT.computeMinimapTransform = computeMinimapTransform;

  function usmToMinimapCanvas(u, v, tf) {
    return [
      tf.offsetX + (u - tf.xmin) * tf.scale,
      tf.offsetY + (tf.ymax - v) * tf.scale,
    ];
  }
  WT.usmToMinimapCanvas = usmToMinimapCanvas;

  function minimapCanvasToUsm(mx, my, tf) {
    return [
      tf.xmin + (mx - tf.offsetX) / tf.scale,
      tf.ymax - (my - tf.offsetY) / tf.scale,
    ];
  }
  WT.minimapCanvasToUsm = minimapCanvasToUsm;

  function renderMinimap(timeSec) {
    const S = WT.state;
    const clamp = WT.util.clamp;
    const mmData = getActiveMinimapData();
    const tf = computeMinimapTransform(mmData);

    // Background
    mmCtx.clearRect(0, 0, MM_CSS_SIZE, MM_CSS_SIZE);
    mmCtx.fillStyle = "#08101e";
    mmCtx.fillRect(0, 0, MM_CSS_SIZE, MM_CSS_SIZE);

    // Subtle radar grid
    mmCtx.strokeStyle = "rgba(148, 163, 184, 0.08)";
    mmCtx.lineWidth = 1;
    for (let g = 25; g < MM_CSS_SIZE; g += 25) {
      mmCtx.beginPath();
      mmCtx.moveTo(g, 0);
      mmCtx.lineTo(g, MM_CSS_SIZE);
      mmCtx.moveTo(0, g);
      mmCtx.lineTo(MM_CSS_SIZE, g);
      mmCtx.stroke();
    }

    if (mmData) {
      // Beams / Walls lines
      const lines = mmData.lines || [];
      mmCtx.strokeStyle = "rgba(125, 211, 252, 0.42)";
      mmCtx.lineWidth = 1.1;
      mmCtx.beginPath();
      for (let i = 0; i < lines.length; i++) {
        const seg = lines[i];
        const p0 = usmToMinimapCanvas(seg[0], seg[1], tf);
        const p1 = usmToMinimapCanvas(seg[2], seg[3], tf);
        mmCtx.moveTo(p0[0], p0[1]);
        mmCtx.lineTo(p1[0], p1[1]);
      }
      mmCtx.stroke();

      // Columns
      const cols = mmData.cols || [];
      mmCtx.fillStyle = "#cbd5e1";
      for (let i = 0; i < cols.length; i++) {
        const c = usmToMinimapCanvas(cols[i][0], cols[i][1], tf);
        mmCtx.fillRect(c[0] - 1.7, c[1] - 1.7, 3.4, 3.4);
      }
    }

    // Inspection Beacons on Minimap
    if (S.inspectionState.active && S.inspectionTargets.length > 0) {
      const activeStory = S.stories[S.player.activeStoryIndex];
      const stZ = activeStory ? activeStory.z_m : 0;
      const pulse = 0.5 + 0.5 * Math.sin(timeSec * 5.0);

      for (let i = 0; i < S.inspectionTargets.length; i++) {
        const t = S.inspectionTargets[i];
        if (!t.pos_yup) continue;
        const u = t.pos_yup[0];
        const v = -t.pos_yup[2];
        const pt = usmToMinimapCanvas(u, v, tf);
        const isChecked = S.inspectionState.checked.has(i);
        const sameStory = Math.abs(t.pos_yup[1] - stZ) <= 4.2;

        if (!isChecked) {
          mmCtx.beginPath();
          mmCtx.arc(pt[0], pt[1], 4.2 + pulse * 2.8, 0, Math.PI * 2);
          mmCtx.strokeStyle = sameStory
            ? "rgba(245, 158, 11, " + (0.75 - pulse * 0.4).toFixed(2) + ")"
            : "rgba(245, 158, 11, 0.25)";
          mmCtx.lineWidth = 1.2;
          mmCtx.stroke();
        }

        mmCtx.beginPath();
        mmCtx.arc(pt[0], pt[1], sameStory ? 3.2 : 2.2, 0, Math.PI * 2);
        mmCtx.fillStyle = isChecked
          ? "#10b981"
          : sameStory
          ? "#f59e0b"
          : "rgba(245, 158, 11, 0.55)";
        mmCtx.fill();
      }
    }

    // Click teleport ripple
    if (S.minimapRipple) {
      const age = timeSec - S.minimapRipple.start;
      if (age < 0.6) {
        const frac = age / 0.6;
        mmCtx.beginPath();
        mmCtx.arc(S.minimapRipple.x, S.minimapRipple.y, 3 + frac * 14, 0, Math.PI * 2);
        mmCtx.strokeStyle = "rgba(56, 189, 248, " + (1 - frac).toFixed(2) + ")";
        mmCtx.lineWidth = 1.6;
        mmCtx.stroke();
      } else {
        S.minimapRipple = null;
      }
    }

    // Player position (glTF x, z -> USM u = x, v = -z)
    const pCanvas = usmToMinimapCanvas(S.player.pos.x, -S.player.pos.z, tf);
    const px = clamp(pCanvas[0], 6, MM_CSS_SIZE - 6);
    const py = clamp(pCanvas[1], 6, MM_CSS_SIZE - 6);

    // Live viewing cone: camera forward (fx, fz) maps directly to canvas (dx = fx, dy = fz)
    WT.three.camera.getWorldDirection(_mmCamFwd);
    const lookAngle = Math.atan2(_mmCamFwd.z, _mmCamFwd.x);
    const halfFov = 0.48;
    const coneLen = 24;

    const grad = mmCtx.createRadialGradient(px, py, 2, px, py, coneLen);
    grad.addColorStop(0, "rgba(56, 189, 248, 0.52)");
    grad.addColorStop(1, "rgba(56, 189, 248, 0.0)");
    mmCtx.fillStyle = grad;
    mmCtx.beginPath();
    mmCtx.moveTo(px, py);
    mmCtx.arc(px, py, coneLen, lookAngle - halfFov, lookAngle + halfFov);
    mmCtx.closePath();
    mmCtx.fill();

    // Player Dot
    mmCtx.beginPath();
    mmCtx.arc(px, py, 4.0, 0, Math.PI * 2);
    mmCtx.fillStyle = "#38bdf8";
    mmCtx.fill();
    mmCtx.lineWidth = 1.5;
    mmCtx.strokeStyle = "#ffffff";
    mmCtx.stroke();
  }
  WT.renderMinimap = renderMinimap;

  WT.initMinimap = function initMinimap() {
    const S = WT.state;
    const D = WT.dom;
    _mmCamFwd = new THREE.Vector3();

    mmCtx = D.elMinimapCanvas.getContext("2d");
    const mmDpr = Math.min(window.devicePixelRatio || 1, 2);
    D.elMinimapCanvas.width = MM_CSS_SIZE * mmDpr;
    D.elMinimapCanvas.height = MM_CSS_SIZE * mmDpr;
    mmCtx.scale(mmDpr, mmDpr);

    S.minimapTransform = {
      xmin: S.bounds.min[0],
      xmax: S.bounds.max[0],
      ymin: -S.bounds.max[2],
      ymax: -S.bounds.min[2],
      scale: 1,
      offsetX: 12,
      offsetY: 12,
    };
    S.minimapRipple = null;

    D.elMinimapCanvas.addEventListener("mousemove", (ev) => {
      const rect = D.elMinimapCanvas.getBoundingClientRect();
      const mx = ((ev.clientX - rect.left) / Math.max(rect.width, 1)) * MM_CSS_SIZE;
      const my = ((ev.clientY - rect.top) / Math.max(rect.height, 1)) * MM_CSS_SIZE;
      const uv = minimapCanvasToUsm(mx, my, S.minimapTransform);
      D.elMinimapTooltip.textContent =
        "瞬移 (" + uv[0].toFixed(1) + ", " + uv[1].toFixed(1) + ")m";
      D.elMinimapTooltip.classList.remove("hidden");
    });

    D.elMinimapCanvas.addEventListener("mouseleave", () => {
      D.elMinimapTooltip.classList.add("hidden");
    });

    D.elMinimapCanvas.addEventListener("click", (ev) => {
      const rect = D.elMinimapCanvas.getBoundingClientRect();
      const mx = ((ev.clientX - rect.left) / Math.max(rect.width, 1)) * MM_CSS_SIZE;
      const my = ((ev.clientY - rect.top) / Math.max(rect.height, 1)) * MM_CSS_SIZE;
      const uv = minimapCanvasToUsm(mx, my, S.minimapTransform);

      const gltfX = uv[0];
      const gltfZ = -uv[1];
      const activeSt = S.stories[S.player.activeStoryIndex] || S.stories[0];
      const baseZ = activeSt ? activeSt.z_m : S.groundY;
      const floorY = S.slabGrid.findSupportY(gltfX, gltfZ, baseZ + 0.4, baseZ);
      const target = new THREE.Vector3(gltfX, floorY + WT.CONST.EYE_HEIGHT, gltfZ);
      WT.resolveHorizontalCollisions(target, floorY);

      S.minimapRipple = { x: mx, y: my, start: performance.now() * 0.001 };
      WT.startSmoothTeleport(target, null);
    });
  };

  function animate() {
    window.requestAnimationFrame(animate);

    const S = WT.state;
    const D = WT.dom;
    const T = WT.three;

    const now = performance.now();
    const dt = Math.min((now - S.lastFrameMs) * 0.001, 0.05);
    S.lastFrameMs = now;
    const timeSec = now * 0.001;

    if (S.hasEntered) {
      WT.stepMovement(dt);
    }

    WT.updateAvatar(dt, timeSec);
    WT.updateCameraTransform(dt);

    WT.animateBeacons(timeSec, dt);

    if (S.hasEntered) {
      WT.runCrosshairRaycast(false);
      WT.updateBeaconTargeting();
    }

    renderMinimap(timeSec);
    T.renderer.render(T.scene, T.camera);

    // Update coordinates & active story periodically
    if (now - S.lastStoryCheckMs > 120) {
      S.lastStoryCheckMs = now;
      const usmX = S.player.pos.x;
      const usmY = -S.player.pos.z;
      const usmZ = S.player.pos.y - WT.CONST.EYE_HEIGHT;
      D.elHudCoords.textContent =
        "X " + usmX.toFixed(1) + " · Y " + usmY.toFixed(1) + " · Z " + usmZ.toFixed(1) + " m";

      const detIdx = WT.detectStoryIndexFromY(usmZ);
      if (detIdx !== S.player.activeStoryIndex) {
        WT.updateActiveStoryUI(detIdx);
      }
    }

    // FPS counter
    S.fpsFrames += 1;
    S.fpsAccumMs += dt * 1000;
    if (S.fpsAccumMs >= 450) {
      const fps = Math.round((S.fpsFrames * 1000) / S.fpsAccumMs);
      D.elFps.textContent = String(fps);
      S.fpsFrames = 0;
      S.fpsAccumMs = 0;
    }
  }
  WT.animate = animate;

  function onGlbLoaded(gltf) {
    const S = WT.state;
    const D = WT.dom;
    const T = WT.three;
    const root = gltf.scene || (gltf.scenes && gltf.scenes[0]);
    if (!root) {
      D.elLoadingSubtitle.textContent = "错误：GLB 模型未包含有效场景。";
      return;
    }

    let triCount = 0;
    root.traverse((obj) => {
      if (!obj.isMesh) return;
      const nodeName = WT.resolveKnownNodeName(obj);
      obj.userData.structaiNodeName = nodeName;

      const geom = obj.geometry;
      if (geom) {
        const count = geom.index
          ? geom.index.count / 3
          : geom.attributes && geom.attributes.position
          ? geom.attributes.position.count / 3
          : 0;
        triCount += count;
      }

      if (nodeName) {
        S.namedMeshes[nodeName] = obj;
        S.originalMaterials[nodeName] = obj.material;
      }

      if (nodeName === "DC_Heatmap") {
        obj.visible = false;
        if (obj.material) {
          obj.material.vertexColors = true;
          obj.material.needsUpdate = true;
        }
      }

      S.pickableMeshes.push(obj);
    });

    S.totalModelTriangles = Math.round(triCount);

    WT.updateAdaptiveShadows();
    T.scene.add(root);

    // Disable heatmap button cleanly if no DC_Heatmap mesh exists
    if (!S.namedMeshes["DC_Heatmap"]) {
      D.elBtnModeHeatmap.disabled = true;
      D.elBtnModeHeatmap.title = "当前模型无分析应力比结果";
    }

    WT.applyViewMode("pbr", true);
    WT.applySceneAssetDisplayState("full", true);
    WT.loadSceneAssets(S.gltfLoader);
    WT.buildFloorElevatorUI();
    WT.buildInspectionBeacons();
    WT.buildInspectionListUI();
    WT.teleportToStory(0, true);
    WT.updateSpeedUI();

    // Update splash summary
    WT.updateSplashSummaryText();

    D.elLoadingOverlay.classList.add("hidden");
    D.elStartSplash.classList.remove("hidden");

    S.lastFrameMs = performance.now();
    animate();
  }
  WT.onGlbLoaded = onGlbLoaded;

  function onGlbError(err) {
    console.error("[StructAI Walkthrough] GLB load error:", err);
    WT.dom.elLoadingSubtitle.textContent =
      "模型加载失败：" + (err && err.message ? err.message : String(err));
  }
  WT.onGlbError = onGlbError;

  function initWalkthrough() {
    if (!WT.bootstrapScene()) return;

    const S = WT.state;
    const D = WT.dom;
    const cfg = WT.cfg;

    S.avatar = WT.createTwinTailAnimeAvatar();
    WT.initPhysicsAndCamera();
    WT.initInspectionAndHud();
    WT.initMinimap();

    S.lastFrameMs = performance.now();
    S.fpsFrames = 0;
    S.fpsAccumMs = 0;
    S.lastStoryCheckMs = 0;

    if (typeof THREE === "undefined" || typeof THREE.GLTFLoader === "undefined") {
      D.elLoadingSubtitle.textContent = "错误：Three.js 或 GLTFLoader 未正确加载。";
      return;
    }

    const loader = new THREE.GLTFLoader();
    S.gltfLoader = loader;

    if (cfg.glbBase64 && typeof cfg.glbBase64 === "string" && cfg.glbBase64.length > 0) {
      D.elLoadingSubtitle.textContent = "正在解码内置三维模型...";
      window.setTimeout(() => {
        try {
          const ab = WT.util.base64ToArrayBuffer(cfg.glbBase64);
          loader.parse(ab, "", onGlbLoaded, onGlbError);
        } catch (err) {
          onGlbError(err);
        }
      }, 20);
    } else if (cfg.glbUrl && typeof cfg.glbUrl === "string") {
      D.elLoadingSubtitle.textContent = "正在读取模型文件 " + cfg.glbUrl + " ...";
      loader.load(cfg.glbUrl, onGlbLoaded, undefined, onGlbError);
    } else {
      D.elLoadingSubtitle.textContent = "未提供有效的 glbBase64 或 glbUrl 配置。";
    }
  }
  WT.initWalkthrough = initWalkthrough;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initWalkthrough);
  } else {
    initWalkthrough();
  }
})(window.__STRUCTAI_WT__ = window.__STRUCTAI_WT__ || {});
