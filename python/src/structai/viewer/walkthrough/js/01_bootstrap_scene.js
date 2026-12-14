(function (WT) {
  "use strict";

  const CONST = {
    EYE_HEIGHT: 1.65,
    THIRD_PERSON_DIST: 3.35,
    THIRD_PERSON_RIGHT: 0.28,
    THIRD_PERSON_UP: 0.16,
    THIRD_PERSON_MIN_DIST: 0.72,
    PLAYER_RADIUS: 0.32,
    PLAYER_HEIGHT: 1.75,
    GRAVITY: -18.0,
    JUMP_VELOCITY: 6.5,
    MAX_STEP_UP: 0.45,
    SPRINT_MULTIPLIER: 2.2,
    MIN_SPEED: 2.0,
    MAX_SPEED: 35.0,
    SHADOW_TRI_THRESHOLD: 180000,
    BEACON_SCAN_DIST: 12.0,
    ROLE_LABELS: {
      column: "柱",
      beam: "梁",
      brace: "支撑",
      slab: "楼板",
      wall: "剪力墙",
      roof: "屋面板",
      truss: "桁架",
      purlin: "檩条",
    },
    FRAME_NODE_NAMES: ["Steel_Members", "Concrete_Members", "Other_Members"],
    AREA_NODE_NAMES: ["Concrete_Slabs", "Concrete_Walls"],
  };
  WT.CONST = CONST;

  // ---------------------------------------------------------------------------
  // Utility Helpers
  // ---------------------------------------------------------------------------
  function clamp(v, lo, hi) {
    return v < lo ? lo : v > hi ? hi : v;
  }

  function escapeHtml(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function base64ToArrayBuffer(b64) {
    const clean = b64.replace(/\s+/g, "");
    const bin = window.atob(clean);
    const len = bin.length;
    const bytes = new Uint8Array(len);
    for (let i = 0; i < len; i++) {
      bytes[i] = bin.charCodeAt(i);
    }
    return bytes.buffer;
  }

  function roleDisplayName(role) {
    if (!role) return "构件";
    const key = String(role).trim().toLowerCase();
    return CONST.ROLE_LABELS[key] || role;
  }

  function dcColorCss(dc) {
    if (dc == null || Number.isNaN(dc)) return "#94a3b8";
    if (dc <= 0.55) return "#22c55e";
    if (dc <= 0.85) return "#eab308";
    if (dc <= 1.0) return "#f97316";
    return "#ef4444";
  }

  function playScanChime(isComplete) {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const notes = isComplete ? [523.25, 659.25, 783.99, 1046.5] : [659.25, 880.0];
      const now = ctx.currentTime;
      notes.forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.001, now + idx * 0.08);
        gain.gain.exponentialRampToValueAtTime(0.09, now + idx * 0.08 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.08 + 0.22);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now + idx * 0.08);
        osc.stop(now + idx * 0.08 + 0.24);
      });
      window.setTimeout(() => {
        try {
          ctx.close();
        } catch (_) {}
      }, 900);
    } catch (_) {
      // Audio is optional; ignore autoplay restrictions.
    }
  }

  function binarySearchTriRange(ranges, faceIndex) {
    if (!ranges || ranges.length === 0 || faceIndex == null || faceIndex < 0) {
      return null;
    }
    let lo = 0;
    let hi = ranges.length - 1;
    while (lo <= hi) {
      const mid = (lo + hi) >>> 1;
      const entry = ranges[mid];
      const start = entry[0];
      const count = entry[1];
      if (faceIndex < start) {
        hi = mid - 1;
      } else if (faceIndex >= start + count) {
        lo = mid + 1;
      } else {
        return entry[2];
      }
    }
    return null;
  }

  function angleLerp(a, b, t) {
    let diff = ((b - a + Math.PI) % (Math.PI * 2)) - Math.PI;
    if (diff < -Math.PI) diff += Math.PI * 2;
    return a + diff * t;
  }

  WT.util = {
    clamp,
    escapeHtml,
    base64ToArrayBuffer,
    roleDisplayName,
    dcColorCss,
    playScanChime,
    binarySearchTriRange,
    angleLerp,
  };

  // ---------------------------------------------------------------------------
  // Spatial Hash Grid for Fast AABB Collision (O(1) query, zero GC per frame)
  // ---------------------------------------------------------------------------
  class SpatialGrid2D {
    constructor(cellSize) {
      this.cellSize = cellSize || 4.0;
      this.cells = new Map();
      this.items = [];
      this.stamps = new Int32Array(0);
      this.querySeq = 0;
    }

    build(aabbs, pad) {
      this.cells.clear();
      this.items = aabbs || [];
      this.stamps = new Int32Array(this.items.length);
      const cs = this.cellSize;
      const p = pad || 0;
      for (let i = 0; i < this.items.length; i++) {
        const b = this.items[i];
        // Collider format: [x0, x1, y0, y1, z0, z1]
        const cx0 = Math.floor((b[0] - p) / cs);
        const cx1 = Math.floor((b[1] + p) / cs);
        const cz0 = Math.floor((b[4] - p) / cs);
        const cz1 = Math.floor((b[5] + p) / cs);
        for (let cx = cx0; cx <= cx1; cx++) {
          for (let cz = cz0; cz <= cz1; cz++) {
            const key = cx + "," + cz;
            let bucket = this.cells.get(key);
            if (!bucket) {
              bucket = [];
              this.cells.set(key, bucket);
            }
            bucket.push(i);
          }
        }
      }
    }

    forEachNear(x, z, radius, callback) {
      if (this.items.length === 0) return;
      this.querySeq += 1;
      if (this.querySeq > 1e9) {
        this.stamps.fill(0);
        this.querySeq = 1;
      }
      const seq = this.querySeq;
      const cs = this.cellSize;
      const cx0 = Math.floor((x - radius) / cs);
      const cx1 = Math.floor((x + radius) / cs);
      const cz0 = Math.floor((z - radius) / cs);
      const cz1 = Math.floor((z + radius) / cs);
      for (let cx = cx0; cx <= cx1; cx++) {
        for (let cz = cz0; cz <= cz1; cz++) {
          const bucket = this.cells.get(cx + "," + cz);
          if (!bucket) continue;
          for (let k = 0; k < bucket.length; k++) {
            const idx = bucket[k];
            if (this.stamps[idx] === seq) continue;
            this.stamps[idx] = seq;
            callback(this.items[idx]);
          }
        }
      }
    }
  }

  class SlabGrid2D {
    constructor(cellSize) {
      this.cellSize = cellSize || 8.0;
      this.cells = new Map();
      this.items = [];
      this.stamps = new Int32Array(0);
      this.querySeq = 0;
    }

    build(slabs) {
      this.cells.clear();
      this.items = slabs || [];
      this.stamps = new Int32Array(this.items.length);
      const cs = this.cellSize;
      for (let i = 0; i < this.items.length; i++) {
        // Slab format: [x0, x1, z0, z1, y_top]
        const s = this.items[i];
        const cx0 = Math.floor((s[0] - 0.2) / cs);
        const cx1 = Math.floor((s[1] + 0.2) / cs);
        const cz0 = Math.floor((s[2] - 0.2) / cs);
        const cz1 = Math.floor((s[3] + 0.2) / cs);
        for (let cx = cx0; cx <= cx1; cx++) {
          for (let cz = cz0; cz <= cz1; cz++) {
            const key = cx + "," + cz;
            let bucket = this.cells.get(key);
            if (!bucket) {
              bucket = [];
              this.cells.set(key, bucket);
            }
            bucket.push(i);
          }
        }
      }
    }

    findSupportY(x, z, feetY, fallbackGroundY) {
      let bestY = fallbackGroundY;
      if (this.items.length === 0) return bestY;
      this.querySeq += 1;
      if (this.querySeq > 1e9) {
        this.stamps.fill(0);
        this.querySeq = 1;
      }
      const seq = this.querySeq;
      const cs = this.cellSize;
      const cx = Math.floor(x / cs);
      const cz = Math.floor(z / cs);
      const bucket = this.cells.get(cx + "," + cz);
      if (!bucket) return bestY;
      const margin = 0.16;
      const maxReachY = feetY + CONST.MAX_STEP_UP;
      for (let k = 0; k < bucket.length; k++) {
        const idx = bucket[k];
        if (this.stamps[idx] === seq) continue;
        this.stamps[idx] = seq;
        const s = this.items[idx];
        if (x >= s[0] - margin && x <= s[1] + margin && z >= s[2] - margin && z <= s[3] + margin) {
          const yTop = s[4];
          if (yTop <= maxReachY && yTop > bestY) {
            bestY = yTop;
          }
        }
      }
      return bestY;
    }
  }

  WT.SpatialGrid2D = SpatialGrid2D;
  WT.SlabGrid2D = SlabGrid2D;

  // ---------------------------------------------------------------------------
  // Shared Namespace Holders
  // ---------------------------------------------------------------------------
  WT.dom = WT.dom || {};
  WT.three = WT.three || {};
  WT.state = WT.state || {};

  function showToast(message, variant) {
    const div = document.createElement("div");
    div.className = "toast" + (variant ? " toast-" + variant : "");
    div.textContent = message;
    WT.dom.elToastContainer.appendChild(div);
    window.setTimeout(() => {
      div.style.transition = "opacity 0.25s ease, transform 0.25s ease";
      div.style.opacity = "0";
      div.style.transform = "translateY(-6px)";
      window.setTimeout(() => div.remove(), 260);
    }, 2400);
  }
  WT.showToast = showToast;

  function applyMaterialOpacityForState(record, state) {
    for (let i = 0; i < record.materials.length; i++) {
      const info = record.materials[i];
      const mat = info.mat;
      if (!mat) continue;
      if (state === "xray") {
        const xrayOpacity = clamp(info.origOpacity * info.cfgOpacity * 0.3, 0.04, 0.35);
        mat.opacity = xrayOpacity;
        mat.transparent = true;
        mat.depthWrite = false;
      } else {
        const effOpacity = clamp(info.origOpacity * info.cfgOpacity, 0.05, 1.0);
        const isTrans = info.cfgOpacity < 0.99 || info.origTransparent || effOpacity < 0.99;
        mat.opacity = effOpacity;
        mat.transparent = isTrans;
        mat.depthWrite = isTrans ? false : info.origDepthWrite;
      }
      mat.needsUpdate = true;
    }
  }
  WT.applyMaterialOpacityForState = applyMaterialOpacityForState;

  function updateSceneAssetsButtonUI() {
    const D = WT.dom;
    const S = WT.state;
    if (!D.elBtnToggleSceneAssets) return;
    if (S.sceneAssetsCfg.length === 0) {
      D.elBtnToggleSceneAssets.classList.add("hidden");
      return;
    }
    D.elBtnToggleSceneAssets.classList.remove(
      "hidden",
      "active",
      "state-full",
      "state-xray",
      "state-hidden"
    );
    if (S.sceneAssetDisplayState === "full") {
      D.elBtnToggleSceneAssets.classList.add("active", "state-full");
      if (D.elSceneAssetsStateTag) D.elSceneAssetsStateTag.textContent = "实景";
    } else if (S.sceneAssetDisplayState === "xray") {
      D.elBtnToggleSceneAssets.classList.add("active", "state-xray");
      if (D.elSceneAssetsStateTag) D.elSceneAssetsStateTag.textContent = "半透";
    } else {
      D.elBtnToggleSceneAssets.classList.add("state-hidden");
      if (D.elSceneAssetsStateTag) D.elSceneAssetsStateTag.textContent = "隐藏";
    }
  }
  WT.updateSceneAssetsButtonUI = updateSceneAssetsButtonUI;

  function applySceneAssetDisplayState(state, silent) {
    const S = WT.state;
    S.sceneAssetDisplayState = state;
    WT.three.sceneAssetsGroup.visible = state !== "hidden";
    if (state !== "hidden") {
      for (let i = 0; i < S.sceneAssetRecords.length; i++) {
        applyMaterialOpacityForState(S.sceneAssetRecords[i], state);
      }
    }
    updateSceneAssetsButtonUI();

    if (!silent) {
      if (state === "full") {
        showToast("建筑场景：实景显示");
      } else if (state === "xray") {
        showToast("建筑场景：半透 X 光 (30%)", "warn");
      } else {
        showToast("建筑场景：已隐藏 (纯结构视图)");
      }
    }
  }
  WT.applySceneAssetDisplayState = applySceneAssetDisplayState;

  function cycleSceneAssetDisplayState() {
    const S = WT.state;
    if (S.sceneAssetsCfg.length === 0) {
      showToast("当前模型未附加建筑场景资产");
      return;
    }
    const nextMap = {
      full: "xray",
      xray: "hidden",
      hidden: "full",
    };
    applySceneAssetDisplayState(nextMap[S.sceneAssetDisplayState] || "full", false);
  }
  WT.cycleSceneAssetDisplayState = cycleSceneAssetDisplayState;

  function updateAdaptiveShadows() {
    const S = WT.state;
    const T = WT.three;
    const totalTris = S.totalModelTriangles + S.totalSceneAssetTriangles;
    const enableShadows = totalTris < CONST.SHADOW_TRI_THRESHOLD;
    S.shadowsEnabled = enableShadows;
    T.renderer.shadowMap.enabled = enableShadows;
    T.sunLight.castShadow = enableShadows;
    T.groundMesh.receiveShadow = enableShadows;

    if (enableShadows) {
      T.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
      const halfExtent = Math.max(S.spanX, S.spanZ, S.spanY) * 0.85 + 8;
      T.sunLight.shadow.camera.left = -halfExtent;
      T.sunLight.shadow.camera.right = halfExtent;
      T.sunLight.shadow.camera.top = halfExtent;
      T.sunLight.shadow.camera.bottom = -halfExtent;
      T.sunLight.shadow.camera.near = 1;
      T.sunLight.shadow.camera.far = S.sunDist * 3.2 + halfExtent;
      T.sunLight.shadow.mapSize.set(2048, 2048);
      T.sunLight.shadow.bias = -0.0004;
      T.sunLight.shadow.normalBias = 0.025;
      T.sunLight.shadow.camera.updateProjectionMatrix();

      S.pickableMeshes.forEach((mesh) => {
        const isHeatmap = mesh.userData.structaiNodeName === "DC_Heatmap";
        mesh.castShadow = !isHeatmap;
        mesh.receiveShadow = !isHeatmap;
      });
      S.sceneAssetRecords.forEach((rec) => {
        rec.meshes.forEach((mInfo) => {
          mInfo.mesh.castShadow = !mInfo.isTranslucent;
          mInfo.mesh.receiveShadow = true;
        });
      });
      if (S.avatar && S.avatar.shadowMeshes) {
        S.avatar.shadowMeshes.forEach((m) => {
          m.castShadow = true;
          m.receiveShadow = true;
        });
      }
    } else {
      S.pickableMeshes.forEach((mesh) => {
        mesh.castShadow = false;
        mesh.receiveShadow = false;
      });
      S.sceneAssetRecords.forEach((rec) => {
        rec.meshes.forEach((mInfo) => {
          mInfo.mesh.castShadow = false;
          mInfo.mesh.receiveShadow = false;
        });
      });
      if (S.avatar && S.avatar.shadowMeshes) {
        S.avatar.shadowMeshes.forEach((m) => {
          m.castShadow = false;
          m.receiveShadow = false;
        });
      }
    }
  }
  WT.updateAdaptiveShadows = updateAdaptiveShadows;

  function updateSplashSummaryText() {
    const S = WT.state;
    const entityCount = Object.keys(S.entities).length;
    const totalTris = S.totalModelTriangles + S.totalSceneAssetTriangles;
    const shadowLabel = S.shadowsEnabled ? "软阴影已开启" : "大模型高性能模式";
    const scenePart =
      S.sceneAssetsCfg.length > 0 ? " · " + S.sceneAssetsCfg.length + " 建筑场景" : "";
    WT.dom.elSplashMeta.textContent =
      S.stories.length +
      " 层 · " +
      entityCount.toLocaleString() +
      " 构件 · " +
      totalTris.toLocaleString() +
      " 三角面" +
      scenePart +
      " · " +
      shadowLabel;
  }
  WT.updateSplashSummaryText = updateSplashSummaryText;

  function loadSceneAssets(gltfLoader) {
    const S = WT.state;
    const T = WT.three;
    updateSceneAssetsButtonUI();
    if (S.sceneAssetsCfg.length === 0) return;

    S.sceneAssetsCfg.forEach((entry, idx) => {
      if (!entry) return;
      const cfgOpacity = clamp(
        entry.opacity != null && !Number.isNaN(Number(entry.opacity))
          ? Number(entry.opacity)
          : 1.0,
        0.05,
        1.0
      );
      const assetName = String(entry.name || entry.id || "建筑场景");
      const assetId = String(entry.id || "asset_" + idx);

      function onAssetLoaded(gltf) {
        const gltfRoot = gltf && (gltf.scene || (gltf.scenes && gltf.scenes[0]));
        if (!gltfRoot) return;

        const off =
          Array.isArray(entry.offset_xyz) && entry.offset_xyz.length >= 3
            ? entry.offset_xyz
            : [0, 0, 0];
        const ox = Number(off[0]) || 0;
        const oy = Number(off[1]) || 0;
        const oz = Number(off[2]) || 0;
        const rotDeg = Number(entry.rotation_z_deg) || 0;
        const scRaw = Number(entry.scale);
        const sc = Number.isFinite(scRaw) && scRaw > 0 ? scRaw : 1.0;

        const assetRoot = new THREE.Group();
        assetRoot.name = "SceneAsset_" + assetId;
        assetRoot.position.set(ox, oz, -oy);
        assetRoot.rotation.y = (rotDeg * Math.PI) / 180;
        assetRoot.scale.setScalar(sc);
        assetRoot.add(gltfRoot);

        const record = {
          cfg: entry,
          root: assetRoot,
          meshes: [],
          materials: [],
        };

        let assetTris = 0;
        gltfRoot.traverse((obj) => {
          if (!obj.isMesh) return;
          obj.userData.isSceneAsset = true;
          obj.userData.sceneAssetId = assetId;
          obj.userData.sceneAssetName = assetName;
          obj.userData.sceneAssetCategory = String(entry.category || "");

          const geom = obj.geometry;
          if (geom) {
            const count = geom.index
              ? geom.index.count / 3
              : geom.attributes && geom.attributes.position
              ? geom.attributes.position.count / 3
              : 0;
            assetTris += count;
          }

          let isTranslucentMesh = cfgOpacity < 0.99;
          if (Array.isArray(obj.material)) {
            const clonedList = obj.material.map((m) => (m && m.clone ? m.clone() : m));
            obj.material = clonedList;
            clonedList.forEach((mat) => {
              if (!mat) return;
              const origOpacity = typeof mat.opacity === "number" ? mat.opacity : 1.0;
              const origTransparent = !!mat.transparent || origOpacity < 0.99;
              const origDepthWrite = mat.depthWrite !== false;
              if (origTransparent) isTranslucentMesh = true;
              record.materials.push({
                mat: mat,
                origOpacity: origOpacity,
                origTransparent: origTransparent,
                origDepthWrite: origDepthWrite,
                cfgOpacity: cfgOpacity,
              });
            });
          } else if (obj.material) {
            const mat = obj.material.clone ? obj.material.clone() : obj.material;
            obj.material = mat;
            const origOpacity = typeof mat.opacity === "number" ? mat.opacity : 1.0;
            const origTransparent = !!mat.transparent || origOpacity < 0.99;
            const origDepthWrite = mat.depthWrite !== false;
            if (origTransparent) isTranslucentMesh = true;
            record.materials.push({
              mat: mat,
              origOpacity: origOpacity,
              origTransparent: origTransparent,
              origDepthWrite: origDepthWrite,
              cfgOpacity: cfgOpacity,
            });
          }

          record.meshes.push({
            mesh: obj,
            isTranslucent: isTranslucentMesh,
          });
          S.sceneAssetPickableMeshes.push(obj);
        });

        T.sceneAssetsGroup.add(assetRoot);
        S.sceneAssetRecords.push(record);
        S.totalSceneAssetTriangles += Math.round(assetTris);
        applyMaterialOpacityForState(record, S.sceneAssetDisplayState);
        updateAdaptiveShadows();
        updateSplashSummaryText();
      }

      function onAssetError(err) {
        console.warn("[StructAI Walkthrough] Scene asset load error (" + assetName + "):", err);
      }

      if (entry.glbBase64 && typeof entry.glbBase64 === "string" && entry.glbBase64.length > 0) {
        try {
          const ab = base64ToArrayBuffer(entry.glbBase64);
          gltfLoader.parse(ab, "", onAssetLoaded, onAssetError);
        } catch (err) {
          onAssetError(err);
        }
      } else if (entry.glbUrl && typeof entry.glbUrl === "string") {
        gltfLoader.load(entry.glbUrl, onAssetLoaded, undefined, onAssetError);
      }
    });
  }
  WT.loadSceneAssets = loadSceneAssets;

  function resolveKnownNodeName(obj) {
    const triRanges = WT.state.triRanges;
    const known = Object.keys(triRanges);
    let cur = obj;
    while (cur) {
      if (cur.name) {
        if (triRanges[cur.name] || known.indexOf(cur.name) !== -1) {
          return cur.name;
        }
        // Handle GLTFLoader unique-name suffixing if any
        for (let i = 0; i < known.length; i++) {
          if (cur.name === known[i] || cur.name.indexOf(known[i] + "_") === 0) {
            return known[i];
          }
        }
        if (
          CONST.FRAME_NODE_NAMES.indexOf(cur.name) !== -1 ||
          CONST.AREA_NODE_NAMES.indexOf(cur.name) !== -1 ||
          cur.name === "DC_Heatmap"
        ) {
          return cur.name;
        }
      }
      cur = cur.parent;
    }
    return obj.name || "";
  }
  WT.resolveKnownNodeName = resolveKnownNodeName;

  function applyViewMode(mode, silent) {
    const S = WT.state;
    const T = WT.three;
    if (mode === "heatmap" && !S.namedMeshes["DC_Heatmap"]) {
      if (!silent) {
        showToast("当前模型暂无分析结果，无法显示应力比热力图", "warn");
      }
      return;
    }
    S.currentViewMode = mode;

    const modeButtons = document.querySelectorAll(".mode-btn[data-view-mode]");
    modeButtons.forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-view-mode") === mode);
    });

    const dcMesh = S.namedMeshes["DC_Heatmap"];
    if (mode === "pbr") {
      CONST.FRAME_NODE_NAMES.forEach((n) => {
        const m = S.namedMeshes[n];
        if (m) {
          m.visible = true;
          m.material = S.originalMaterials[n];
        }
      });
      CONST.AREA_NODE_NAMES.forEach((n) => {
        const m = S.namedMeshes[n];
        if (m) {
          m.visible = true;
          m.material = S.originalMaterials[n];
        }
      });
      if (dcMesh) dcMesh.visible = false;
    } else if (mode === "heatmap") {
      CONST.FRAME_NODE_NAMES.forEach((n) => {
        const m = S.namedMeshes[n];
        if (m) m.visible = false;
      });
      CONST.AREA_NODE_NAMES.forEach((n) => {
        const m = S.namedMeshes[n];
        if (m) {
          m.visible = true;
          m.material = T.translucentAreaMat;
        }
      });
      if (dcMesh) {
        dcMesh.visible = true;
        dcMesh.material = S.originalMaterials["DC_Heatmap"];
      }
    } else if (mode === "xray") {
      CONST.FRAME_NODE_NAMES.forEach((n) => {
        const m = S.namedMeshes[n];
        if (m) {
          m.visible = true;
          m.material = T.xrayMaterials[n] || T.xrayMaterials.Other_Members;
        }
      });
      CONST.AREA_NODE_NAMES.forEach((n) => {
        const m = S.namedMeshes[n];
        if (m) {
          m.visible = true;
          m.material = T.xrayMaterials[n] || T.translucentAreaMat;
        }
      });
      if (dcMesh) dcMesh.visible = false;
    }

    if (!silent) {
      const labels = {
        pbr: "已切换至：真实 PBR 材质视图",
        heatmap: "已切换至：应力比 D/C 热力图视图",
        xray: "已切换至：透视线框视图",
      };
      showToast(labels[mode] || mode);
    }
  }
  WT.applyViewMode = applyViewMode;

  // ---------------------------------------------------------------------------
  // Bootstrap Config, DOM, Spatial Grids & Three.js Scene
  // ---------------------------------------------------------------------------
  WT.bootstrapScene = function bootstrapScene() {
    const cfg = window.__STRUCTAI_WALKTHROUGH_CONFIG__ || {};
    const payload = cfg.payload || {};
    const sceneAssetsCfg = Array.isArray(cfg.sceneAssets) ? cfg.sceneAssets : [];
    const stories =
      Array.isArray(payload.stories) && payload.stories.length > 0
        ? payload.stories
        : [{ name: "Ground", z_m: 0.0, spawn_yup: [0, CONST.EYE_HEIGHT, 0] }];
    const bounds = payload.bounds_yup || { min: [-20, 0, -20], max: [20, 12, 20] };
    const entities = payload.entities || {};
    const triRanges = payload.tri_ranges || {};
    const inspectionTargets = Array.isArray(payload.inspection_targets)
      ? payload.inspection_targets
      : [];
    const minimapStories = (payload.minimap && payload.minimap.stories) || {};

    const spanX = Math.max(bounds.max[0] - bounds.min[0], 10);
    const spanY = Math.max(bounds.max[1] - bounds.min[1], 6);
    const spanZ = Math.max(bounds.max[2] - bounds.min[2], 10);
    const modelSpan = Math.max(Math.hypot(spanX, spanZ), spanY, 15);
    const centerX = 0.5 * (bounds.min[0] + bounds.max[0]);
    const centerY = 0.5 * (bounds.min[1] + bounds.max[1]);
    const centerZ = 0.5 * (bounds.min[2] + bounds.max[2]);
    const groundY = bounds.min[1];
    const groundPlaneY = bounds.min[1] - 0.05;
    const sunDist = Math.max(modelSpan * 1.4, 45);
    const projectName = payload.project || "StructAI 建筑结构模型";

    WT.cfg = cfg;

    // DOM Elements
    const D = WT.dom;
    D.elCanvas = document.getElementById("webgl-canvas");
    D.elLoadingOverlay = document.getElementById("loading-overlay");
    D.elLoadingSubtitle = document.getElementById("loading-subtitle");
    D.elStartSplash = document.getElementById("start-splash");
    D.elSplashTitle = document.getElementById("splash-project-title");
    D.elSplashMeta = document.getElementById("splash-meta");
    D.elBtnEnter = document.getElementById("btn-enter-walkthrough");
    D.elCrosshair = document.getElementById("crosshair");
    D.elProjectTitle = document.getElementById("project-title");
    D.elCurrentStoryBadge = document.getElementById("current-story-badge");
    D.elFps = document.getElementById("hud-fps");
    D.elMoveMode = document.getElementById("hud-move-mode");
    D.elBtnToggleFly = document.getElementById("btn-toggle-fly");
    D.elCameraMode = document.getElementById("hud-camera-mode");
    D.elBtnToggleView = document.getElementById("btn-toggle-view");
    D.elSpeed = document.getElementById("hud-speed");
    D.elBtnSpeedDown = document.getElementById("btn-speed-down");
    D.elBtnSpeedUp = document.getElementById("btn-speed-up");
    D.elBtnModeHeatmap = document.getElementById("btn-mode-heatmap");
    D.elBtnToggleInspection = document.getElementById("btn-toggle-inspection");
    D.elBtnToggleSceneAssets = document.getElementById("btn-toggle-scene-assets");
    D.elSceneAssetsStateTag = document.getElementById("scene-assets-state-tag");
    D.elElevatorCount = document.getElementById("elevator-count");
    D.elElevatorList = document.getElementById("elevator-list");
    D.elMinimapCanvas = document.getElementById("minimap-canvas");
    D.elMinimapStoryLabel = document.getElementById("minimap-story-label");
    D.elMinimapTooltip = document.getElementById("minimap-tooltip");
    D.elHudCoords = document.getElementById("hud-coords");
    D.elHudInspection = document.getElementById("hud-inspection");
    D.elInspectionProgressText = document.getElementById("inspection-progress-text");
    D.elInspectionProgressBar = document.getElementById("inspection-progress-bar");
    D.elInspectionList = document.getElementById("inspection-list");
    D.elBtnScanTarget = document.getElementById("btn-scan-target");
    D.elBtnExportReport = document.getElementById("btn-export-report");
    D.elBeaconPrompt = document.getElementById("beacon-prompt");
    D.elBeaconPromptText = document.getElementById("beacon-prompt-text");
    D.elInspectBadge = document.getElementById("inspect-badge");
    D.elInspectBadgeTag = document.getElementById("inspect-badge-tag");
    D.elInspectBadgeText = document.getElementById("inspect-badge-text");
    D.elInspectBadgeHint = document.getElementById("inspect-badge-hint");
    D.elDetailCard = document.getElementById("inspect-detail-card");
    D.elDetailRolePill = document.getElementById("detail-role-pill");
    D.elDetailId = document.getElementById("detail-id");
    D.elDetailGrid = document.getElementById("detail-grid");
    D.elDetailDcWrap = document.getElementById("detail-dc-wrap");
    D.elDetailDcVal = document.getElementById("detail-dc-val");
    D.elDetailDcBarFill = document.getElementById("detail-dc-bar-fill");
    D.elBtnCloseDetail = document.getElementById("btn-close-detail");
    D.elToastContainer = document.getElementById("toast-container");
    D.elCompleteModal = document.getElementById("inspection-complete-modal");
    D.elModalSummaryText = document.getElementById("modal-summary-text");
    D.elModalTargetList = document.getElementById("modal-target-list");
    D.elBtnModalExport = document.getElementById("btn-modal-export");
    D.elBtnModalClose = document.getElementById("btn-modal-close");

    // Set project title
    document.title = projectName + " · 三维交互漫游";
    D.elProjectTitle.textContent = projectName;
    D.elSplashTitle.textContent = projectName;

    if (typeof THREE === "undefined") {
      D.elLoadingSubtitle.textContent = "错误：Three.js 或 GLTFLoader 未正确加载。";
      return false;
    }

    // Spatial Grids
    const colliderGrid = new SpatialGrid2D(4.0);
    colliderGrid.build(payload.colliders || [], CONST.PLAYER_RADIUS + 0.05);

    const slabGrid = new SlabGrid2D(8.0);
    slabGrid.build(payload.slab_floors || []);

    // State initialization
    const S = WT.state;
    S.payload = payload;
    S.sceneAssetsCfg = sceneAssetsCfg;
    S.stories = stories;
    S.bounds = bounds;
    S.entities = entities;
    S.triRanges = triRanges;
    S.inspectionTargets = inspectionTargets;
    S.minimapStories = minimapStories;
    S.spanX = spanX;
    S.spanY = spanY;
    S.spanZ = spanZ;
    S.modelSpan = modelSpan;
    S.centerX = centerX;
    S.centerY = centerY;
    S.centerZ = centerZ;
    S.groundY = groundY;
    S.groundPlaneY = groundPlaneY;
    S.sunDist = sunDist;
    S.projectName = projectName;
    S.colliderGrid = colliderGrid;
    S.slabGrid = slabGrid;

    S.namedMeshes = {};
    S.originalMaterials = {};
    S.pickableMeshes = [];
    S.sceneAssetRecords = [];
    S.sceneAssetPickableMeshes = [];
    S.currentViewMode = "pbr";
    S.sceneAssetDisplayState = "full"; // "full" | "xray" | "hidden"
    S.totalModelTriangles = 0;
    S.totalSceneAssetTriangles = 0;
    S.shadowsEnabled = false;

    // Three.js Renderer, Scene, Sky Dome, Ground, Lights
    const renderer = new THREE.WebGLRenderer({
      canvas: D.elCanvas,
      antialias: true,
      powerPreference: "high-performance",
    });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(window.innerWidth, window.innerHeight, false);
    renderer.outputEncoding = THREE.sRGBEncoding;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.06;

    const scene = new THREE.Scene();
    const fogDensity = clamp(0.18 / Math.max(modelSpan, 30), 0.00055, 0.0038);
    scene.fog = new THREE.FogExp2(0xdde8f4, fogDensity);

    const camera = new THREE.PerspectiveCamera(
      68,
      window.innerWidth / Math.max(window.innerHeight, 1),
      0.08,
      Math.max(modelSpan * 16, 1200)
    );
    camera.rotation.order = "YXZ";

    // Procedural Gradient Sky Dome
    const skyRadius = Math.max(modelSpan * 8, 650);
    const skyGeo = new THREE.SphereGeometry(skyRadius, 32, 20);
    const skyMat = new THREE.ShaderMaterial({
      side: THREE.BackSide,
      depthWrite: false,
      fog: false,
      uniforms: {
        topColor: { value: new THREE.Color(0x2864a8) },
        midColor: { value: new THREE.Color(0x88bce8) },
        horizonColor: { value: new THREE.Color(0xeaf0f6) },
        bottomColor: { value: new THREE.Color(0xc5d0dc) },
      },
      vertexShader: [
        "varying vec3 vLocalPos;",
        "void main() {",
        "  vLocalPos = normalize(position);",
        "  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);",
        "}",
      ].join("\n"),
      fragmentShader: [
        "uniform vec3 topColor;",
        "uniform vec3 midColor;",
        "uniform vec3 horizonColor;",
        "uniform vec3 bottomColor;",
        "varying vec3 vLocalPos;",
        "void main() {",
        "  float h = vLocalPos.y;",
        "  vec3 col;",
        "  if (h >= 0.0) {",
        "    vec3 lower = mix(horizonColor, midColor, smoothstep(0.0, 0.28, h));",
        "    col = mix(lower, topColor, smoothstep(0.22, 0.85, h));",
        "  } else {",
        "    col = mix(horizonColor, bottomColor, smoothstep(0.0, -0.35, h));",
        "  }",
        "  gl_FragColor = vec4(col, 1.0);",
        "}",
      ].join("\n"),
    });
    const skyDome = new THREE.Mesh(skyGeo, skyMat);
    skyDome.frustumCulled = false;
    scene.add(skyDome);

    // Subtle Ground Plane & Architectural Grid below bounds_yup.min[1] - 0.05
    const groundSize = Math.max(modelSpan * 7, 320);
    const groundMesh = new THREE.Mesh(
      new THREE.PlaneGeometry(groundSize, groundSize),
      new THREE.MeshStandardMaterial({
        color: 0xd8e0e8,
        roughness: 0.94,
        metalness: 0.0,
      })
    );
    groundMesh.rotation.x = -Math.PI / 2;
    groundMesh.position.set(centerX, groundPlaneY, centerZ);
    groundMesh.receiveShadow = true;
    scene.add(groundMesh);

    const gridExtent = Math.ceil((Math.max(spanX, spanZ, 30) * 1.9) / 10) * 10;
    const gridSpacing = modelSpan > 120 ? 5 : 2;
    const gridDivisions = Math.max(10, Math.min(180, Math.round(gridExtent / gridSpacing)));
    const gridHelper = new THREE.GridHelper(gridExtent, gridDivisions, 0x94a3b8, 0xc4cfdc);
    gridHelper.position.set(centerX, groundPlaneY + 0.012, centerZ);
    if (gridHelper.material) {
      gridHelper.material.transparent = true;
      gridHelper.material.opacity = 0.55;
    }
    scene.add(gridHelper);

    // Three-Point Architectural Lighting
    const hemiLight = new THREE.HemisphereLight(0xdbeafe, 0x8b98a9, 0.72);
    hemiLight.position.set(0, 1, 0);
    scene.add(hemiLight);

    const sunLight = new THREE.DirectionalLight(0xfff5e4, 1.12);
    sunLight.position.set(
      centerX + sunDist * 0.65,
      centerY + sunDist * 1.15,
      centerZ + sunDist * 0.52
    );
    sunLight.target.position.set(centerX, centerY, centerZ);
    scene.add(sunLight);
    scene.add(sunLight.target);

    const rimLight = new THREE.DirectionalLight(0xbfe0ff, 0.42);
    rimLight.position.set(
      centerX - sunDist * 0.75,
      centerY + sunDist * 0.65,
      centerZ - sunDist * 0.7
    );
    scene.add(rimLight);

    // Architectural Scene Assets Group & View-Mode Materials
    const sceneAssetsGroup = new THREE.Group();
    sceneAssetsGroup.name = "SceneAssetsGroup";
    scene.add(sceneAssetsGroup);

    const translucentAreaMat = new THREE.MeshStandardMaterial({
      color: 0x94a3b8,
      roughness: 0.75,
      metalness: 0.0,
      transparent: true,
      opacity: 0.22,
      depthWrite: false,
      side: THREE.DoubleSide,
    });

    const xrayMaterials = {
      Steel_Members: new THREE.MeshBasicMaterial({
        color: 0x38bdf8,
        wireframe: true,
        transparent: true,
        opacity: 0.78,
      }),
      Concrete_Members: new THREE.MeshBasicMaterial({
        color: 0xe2e8f0,
        wireframe: true,
        transparent: true,
        opacity: 0.62,
      }),
      Other_Members: new THREE.MeshBasicMaterial({
        color: 0x94a3b8,
        wireframe: true,
        transparent: true,
        opacity: 0.62,
      }),
      Concrete_Slabs: new THREE.MeshBasicMaterial({
        color: 0x64748b,
        transparent: true,
        opacity: 0.14,
        depthWrite: false,
        side: THREE.DoubleSide,
      }),
      Concrete_Walls: new THREE.MeshBasicMaterial({
        color: 0x7dd3fc,
        wireframe: true,
        transparent: true,
        opacity: 0.32,
        depthWrite: false,
      }),
    };

    const T = WT.three;
    T.renderer = renderer;
    T.scene = scene;
    T.camera = camera;
    T.skyDome = skyDome;
    T.groundMesh = groundMesh;
    T.gridHelper = gridHelper;
    T.hemiLight = hemiLight;
    T.sunLight = sunLight;
    T.rimLight = rimLight;
    T.sceneAssetsGroup = sceneAssetsGroup;
    T.translucentAreaMat = translucentAreaMat;
    T.xrayMaterials = xrayMaterials;

    return true;
  };
})(window.__STRUCTAI_WT__ = window.__STRUCTAI_WT__ || {});
