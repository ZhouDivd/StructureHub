(function (WT) {
  "use strict";

  // ---------------------------------------------------------------------------
  // Inspection Mini-Game & Raycast Entity Inspector
  // ---------------------------------------------------------------------------
  let _camFwd = null;
  let _toBeacon = null;

  function spawnShockwave(pos) {
    const geo = new THREE.RingGeometry(0.18, 0.34, 28);
    const mat = new THREE.MeshBasicMaterial({
      color: 0x10b981,
      transparent: true,
      opacity: 0.9,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.rotation.x = -Math.PI / 2;
    mesh.position.copy(pos);
    WT.three.scene.add(mesh);
    WT.state.shockwaves.push({ mesh, age: 0, maxAge: 0.65 });
  }
  WT.spawnShockwave = spawnShockwave;

  function buildInspectionBeacons() {
    const S = WT.state;
    const inspectionState = S.inspectionState;
    const coreGeo = new THREE.SphereGeometry(0.28, 18, 14);
    const ringGeo = new THREE.TorusGeometry(0.55, 0.055, 10, 28);
    const pillarGeo = new THREE.CylinderGeometry(0.04, 0.12, 2.2, 12, 1, true);
    const hitGeo = new THREE.SphereGeometry(0.95, 10, 8);
    const hitMat = new THREE.MeshBasicMaterial({ visible: false });

    S.inspectionTargets.forEach((target, idx) => {
      const g = new THREE.Group();
      const p = target.pos_yup || [S.centerX, S.centerY, S.centerZ];
      g.position.set(p[0], p[1], p[2]);

      const coreMat = new THREE.MeshBasicMaterial({
        color: 0xf59e0b,
        transparent: true,
        opacity: 0.95,
      });
      const coreMesh = new THREE.Mesh(coreGeo, coreMat);
      g.add(coreMesh);

      const ringMat = new THREE.MeshBasicMaterial({
        color: 0xfbbf24,
        transparent: true,
        opacity: 0.85,
      });
      const ringMesh = new THREE.Mesh(ringGeo, ringMat);
      ringMesh.rotation.x = Math.PI / 2;
      g.add(ringMesh);

      const pillarMat = new THREE.MeshBasicMaterial({
        color: 0xf59e0b,
        transparent: true,
        opacity: 0.28,
        side: THREE.DoubleSide,
        depthWrite: false,
      });
      const pillarMesh = new THREE.Mesh(pillarGeo, pillarMat);
      pillarMesh.position.y = 1.1;
      g.add(pillarMesh);

      const hitSphere = new THREE.Mesh(hitGeo, hitMat);
      hitSphere.userData.beaconIdx = idx;
      g.add(hitSphere);

      inspectionState.beaconsGroup.add(g);
      inspectionState.beaconEntries.push({
        target: target,
        idx: idx,
        group: g,
        coreMat: coreMat,
        ringMesh: ringMesh,
        ringMat: ringMat,
        pillarMat: pillarMat,
        hitSphere: hitSphere,
        pulsePhase: idx * 0.7,
      });
    });
  }
  WT.buildInspectionBeacons = buildInspectionBeacons;

  function updateInspectionUI() {
    const S = WT.state;
    const D = WT.dom;
    const inspectionState = S.inspectionState;
    const total = S.inspectionTargets.length;
    const done = inspectionState.checked.size;
    D.elInspectionProgressText.textContent = "已巡检 " + done + " / " + total;
    D.elInspectionProgressText.classList.toggle("complete", total > 0 && done >= total);
    D.elInspectionProgressBar.style.width =
      total > 0 ? ((done / total) * 100).toFixed(1) + "%" : "0%";

    inspectionState.listRowEls.forEach((rowInfo) => {
      const isChecked = inspectionState.checked.has(rowInfo.idx);
      rowInfo.el.classList.toggle("checked", isChecked);
      rowInfo.iconEl.textContent = isChecked ? "✓" : String(rowInfo.idx + 1);
    });
  }
  WT.updateInspectionUI = updateInspectionUI;

  function buildInspectionListUI() {
    const S = WT.state;
    const D = WT.dom;
    const escapeHtml = WT.util.escapeHtml;
    const inspectionState = S.inspectionState;

    D.elInspectionList.innerHTML = "";
    inspectionState.listRowEls = [];

    if (S.inspectionTargets.length === 0) {
      D.elInspectionList.innerHTML =
        '<div style="padding:12px 6px;color:#94a3b8;text-align:center;font-size:12px;">当前模型暂无预设巡检目标</div>';
      return;
    }

    S.inspectionTargets.forEach((t, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "inspect-item";
      btn.innerHTML =
        '<span class="inspect-check-icon">' +
        (idx + 1) +
        "</span>" +
        '<div class="inspect-item-body">' +
        '<div class="inspect-item-title">' +
        escapeHtml(t.label || t.entity_key) +
        "</div>" +
        '<div class="inspect-item-sub">' +
        '<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' +
        escapeHtml(t.reason || "重点结构构件") +
        "</span>" +
        '<span class="inspect-dist">--</span>' +
        "</div>" +
        "</div>";

      btn.addEventListener("click", () => {
        navigateToBeacon(idx);
      });

      D.elInspectionList.appendChild(btn);
      inspectionState.listRowEls.push({
        idx: idx,
        el: btn,
        iconEl: btn.querySelector(".inspect-check-icon"),
        distEl: btn.querySelector(".inspect-dist"),
      });
    });

    updateInspectionUI();
  }
  WT.buildInspectionListUI = buildInspectionListUI;

  function navigateToBeacon(idx) {
    const S = WT.state;
    const EYE_HEIGHT = WT.CONST.EYE_HEIGHT;
    const t = S.inspectionTargets[idx];
    if (!t || !t.pos_yup) return;
    const bPos = new THREE.Vector3(t.pos_yup[0], t.pos_yup[1], t.pos_yup[2]);

    // Pick a clear vantage point ~4.2m away from the beacon toward building center (or +Z fallback)
    let dirX = S.centerX - bPos.x;
    let dirZ = S.centerZ - bPos.z;
    const dLen = Math.hypot(dirX, dirZ);
    if (dLen > 0.2) {
      dirX /= dLen;
      dirZ /= dLen;
    } else {
      dirX = 0.707;
      dirZ = 0.707;
    }

    const vantage = new THREE.Vector3(
      bPos.x + dirX * 4.2,
      Math.max(bPos.y, S.groundY + EYE_HEIGHT),
      bPos.z + dirZ * 4.2
    );
    const nearStoryIdx = WT.detectStoryIndexFromY(bPos.y - 0.5);
    if (!S.player.flyMode && S.stories[nearStoryIdx]) {
      const floorY = S.slabGrid.findSupportY(
        vantage.x,
        vantage.z,
        S.stories[nearStoryIdx].z_m + 0.3,
        S.stories[nearStoryIdx].z_m
      );
      vantage.y = floorY + EYE_HEIGHT;
    }
    WT.resolveHorizontalCollisions(vantage, vantage.y - EYE_HEIGHT);
    WT.startSmoothTeleport(vantage, bPos);
    WT.updateActiveStoryUI(WT.detectStoryIndexFromY(vantage.y - EYE_HEIGHT));
    WT.showToast("已导航至巡检点：" + (t.label || t.entity_key));
  }
  WT.navigateToBeacon = navigateToBeacon;

  function markBeaconInspected(idx) {
    const S = WT.state;
    const D = WT.dom;
    const inspectionState = S.inspectionState;
    if (idx < 0 || idx >= S.inspectionTargets.length) return false;
    if (inspectionState.checked.has(idx)) return false;

    inspectionState.checked.add(idx);
    const entry = inspectionState.beaconEntries[idx];
    if (entry) {
      entry.coreMat.color.setHex(0x10b981);
      entry.ringMat.color.setHex(0x34d399);
      entry.pillarMat.color.setHex(0x10b981);
      entry.pillarMat.opacity = 0.16;
      spawnShockwave(entry.group.position);
    }

    const t = S.inspectionTargets[idx];
    const allDone =
      S.inspectionTargets.length > 0 &&
      inspectionState.checked.size >= S.inspectionTargets.length;

    WT.util.playScanChime(allDone);
    updateInspectionUI();
    WT.showToast("✓ 巡检确认：" + (t.label || t.entity_key), "success");

    // Also display the detailed entity card if available
    if (t.entity_key && S.entities[t.entity_key]) {
      showPinnedDetailCard(t.entity_key);
    }

    if (allDone && !inspectionState.completedModalShown) {
      inspectionState.completedModalShown = true;
      if (document.pointerLockElement === D.elCanvas) {
        try {
          document.exitPointerLock();
        } catch (_) {}
      }
      openCompletionModal();
    }
    return true;
  }
  WT.markBeaconInspected = markBeaconInspected;

  function openCompletionModal() {
    const S = WT.state;
    const D = WT.dom;
    const escapeHtml = WT.util.escapeHtml;
    const elapsedSec = Math.max(
      1,
      Math.round((performance.now() - S.inspectionState.startTimeMs) / 1000)
    );
    const mins = Math.floor(elapsedSec / 60);
    const secs = elapsedSec % 60;
    const timeStr = mins > 0 ? mins + " 分 " + secs + " 秒" : secs + " 秒";
    D.elModalSummaryText.textContent =
      "已完成全部 " +
      S.inspectionTargets.length +
      " 处重点构件隐患核查，用时 " +
      timeStr +
      "。";

    D.elModalTargetList.innerHTML = "";
    S.inspectionTargets.forEach((t, idx) => {
      const row = document.createElement("div");
      row.className = "modal-target-row";
      row.innerHTML =
        "<span>✓ " +
        (idx + 1) +
        ". " +
        escapeHtml(t.label || t.entity_key) +
        '</span><span style="color:#a7f3d0;font-family:var(--font-mono);font-size:11px;">' +
        escapeHtml(t.reason || "") +
        "</span>";
      D.elModalTargetList.appendChild(row);
    });

    D.elCompleteModal.classList.remove("hidden");
  }
  WT.openCompletionModal = openCompletionModal;

  function exportInspectionReportTxt() {
    const S = WT.state;
    const now = new Date();
    const pad2 = (n) => (n < 10 ? "0" + n : String(n));
    const stamp =
      now.getFullYear() +
      "-" +
      pad2(now.getMonth() + 1) +
      "-" +
      pad2(now.getDate()) +
      " " +
      pad2(now.getHours()) +
      ":" +
      pad2(now.getMinutes()) +
      ":" +
      pad2(now.getSeconds());

    const lines = [
      "========================================================",
      "StructAI 建筑结构三维漫游 — 隐患巡检清单",
      "========================================================",
      "工程项目: " + S.projectName,
      "导出时间: " + stamp,
      "巡检进度: " + S.inspectionState.checked.size + " / " + S.inspectionTargets.length,
      "--------------------------------------------------------",
    ];

    S.inspectionTargets.forEach((t, idx) => {
      const done = S.inspectionState.checked.has(idx);
      const ent = S.entities[t.entity_key] || {};
      const p = t.pos_yup || [0, 0, 0];
      // Convert glTF Y-up back to USM Z-up for engineering report
      const usmX = p[0].toFixed(2);
      const usmY = (-p[2]).toFixed(2);
      const usmZ = p[1].toFixed(2);
      lines.push(
        (done ? "[已巡检] " : "[待巡检] ") +
          (idx + 1) +
          ". " +
          (t.label || t.entity_key) +
          " | 原因: " +
          (t.reason || "-")
      );
      lines.push(
        "         楼层: " +
          (ent.story || "-") +
          " | 材料: " +
          (ent.material || "-") +
          " | 坐标(USM): (" +
          usmX +
          ", " +
          usmY +
          ", " +
          usmZ +
          ") m"
      );
    });
    lines.push("========================================================");

    const content = lines.join("\r\n");
    try {
      const blob = new Blob(["\uFEFF" + content], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "StructAI_巡检清单_" + now.getTime() + ".txt";
      document.body.appendChild(a);
      a.click();
      window.setTimeout(() => {
        a.remove();
        URL.revokeObjectURL(url);
      }, 250);
      WT.showToast("已导出隐患巡检清单 (.txt)", "success");
    } catch (err) {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(content).catch(() => {});
        WT.showToast("已复制巡检清单至剪贴板", "success");
      } else {
        WT.showToast("导出失败：" + err, "warn");
      }
    }
  }
  WT.exportInspectionReportTxt = exportInspectionReportTxt;

  function toggleInspectionMode(forceState) {
    const S = WT.state;
    const D = WT.dom;
    const inspectionState = S.inspectionState;
    const next = typeof forceState === "boolean" ? forceState : !inspectionState.active;
    inspectionState.active = next;
    inspectionState.beaconsGroup.visible = next;
    D.elHudInspection.classList.toggle("hidden", !next);
    D.elBtnToggleInspection.classList.toggle("active", next);

    if (next) {
      if (!inspectionState.startTimeMs) {
        inspectionState.startTimeMs = performance.now();
      }
      WT.showToast("隐患巡检模式已开启：靠近信标并按 [E] 扫描确认", "warn");
    } else {
      D.elBeaconPrompt.classList.add("hidden");
      D.elCrosshair.classList.remove("beacon-locked");
      WT.showToast("已关闭隐患巡检模式");
    }
  }
  WT.toggleInspectionMode = toggleInspectionMode;

  function formatEntityBadge(ent) {
    const parts = [ent.id || "--", WT.util.roleDisplayName(ent.role)];
    if (ent.section) parts.push(ent.section);
    if (ent.material) parts.push(ent.material);
    if (ent.thickness_mm != null) parts.push("t=" + ent.thickness_mm + "mm");
    if (ent.dc != null) {
      parts.push("D/C=" + Number(ent.dc).toFixed(2));
    } else if (ent.rebar_label) {
      parts.push(ent.rebar_label);
    }
    return parts.join(" · ");
  }
  WT.formatEntityBadge = formatEntityBadge;

  function showPinnedDetailCard(entityKey) {
    const S = WT.state;
    const D = WT.dom;
    const { roleDisplayName, escapeHtml, dcColorCss, clamp } = WT.util;
    const ent = S.entities[entityKey];
    if (!ent) return;

    D.elDetailRolePill.textContent = roleDisplayName(ent.role);
    D.elDetailId.textContent = ent.id || entityKey;

    const rows = [
      ["构件类型", roleDisplayName(ent.role)],
      ["所在楼层", ent.story || "--"],
      ["截面规格", ent.section || "--"],
    ];
    if (ent.material) {
      rows.push(["结构材料", ent.material]);
    } else if (ent.thickness_mm != null) {
      rows.push(["板/墙厚度", ent.thickness_mm + " mm"]);
    } else {
      rows.push(["结构材料", "--"]);
    }
    if (ent.rebar_label) {
      rows.push(["配筋参考", ent.rebar_label]);
    }

    D.elDetailGrid.innerHTML = rows
      .map(
        (pair) =>
          '<div class="detail-kv"><span class="detail-k">' +
          escapeHtml(pair[0]) +
          '</span><span class="detail-v">' +
          escapeHtml(pair[1]) +
          "</span></div>"
      )
      .join("");

    if (ent.dc != null) {
      const dcNum = Number(ent.dc);
      D.elDetailDcWrap.classList.remove("hidden");
      D.elDetailDcVal.textContent = dcNum.toFixed(3);
      D.elDetailDcVal.style.color = dcColorCss(dcNum);
      D.elDetailDcBarFill.style.width = clamp((dcNum / 1.2) * 100, 2, 100).toFixed(1) + "%";
      D.elDetailDcBarFill.style.background = dcColorCss(dcNum);
    } else {
      D.elDetailDcWrap.classList.add("hidden");
    }

    D.elDetailCard.classList.remove("hidden");
  }
  WT.showPinnedDetailCard = showPinnedDetailCard;

  function updateBeaconTargeting() {
    const S = WT.state;
    const D = WT.dom;
    const camera = WT.three.camera;
    const BEACON_SCAN_DIST = WT.CONST.BEACON_SCAN_DIST;
    const inspectionState = S.inspectionState;

    inspectionState.lockedBeaconIdx = -1;
    inspectionState.lockedBeaconDist = Infinity;

    if (!inspectionState.active || inspectionState.beaconEntries.length === 0) {
      D.elBeaconPrompt.classList.add("hidden");
      D.elBtnScanTarget.disabled = true;
      D.elCrosshair.classList.remove("beacon-locked");
      return;
    }

    camera.getWorldDirection(_camFwd);
    let bestIdx = -1;
    let bestScore = Infinity;
    let bestDist = Infinity;

    // 1. Direct raycast against beacon hit spheres (super fast, <= 12 spheres)
    S.raycaster.setFromCamera(S.centerNDC, camera);
    const hitSpheres = inspectionState.beaconEntries
      .filter((e) => !inspectionState.checked.has(e.idx))
      .map((e) => e.hitSphere);
    if (hitSpheres.length > 0) {
      const bHits = S.raycaster.intersectObjects(hitSpheres, false);
      if (bHits.length > 0 && bHits[0].distance <= BEACON_SCAN_DIST) {
        bestIdx = bHits[0].object.userData.beaconIdx;
        bestDist = bHits[0].distance;
      }
    }

    // 2. Generous aim cone fallback (~11 degrees) within 12m + update sidebar distances
    for (let i = 0; i < inspectionState.beaconEntries.length; i++) {
      const entry = inspectionState.beaconEntries[i];
      const dist = S.player.pos.distanceTo(entry.group.position);
      const rowInfo = inspectionState.listRowEls[i];
      const checked = inspectionState.checked.has(i);
      if (rowInfo) {
        rowInfo.distEl.textContent = checked ? "已核查" : dist.toFixed(1) + "m";
        rowInfo.el.classList.toggle("in-range", !checked && dist <= BEACON_SCAN_DIST);
      }
      if (checked || dist > BEACON_SCAN_DIST) continue;

      if (bestIdx === -1) {
        _toBeacon.subVectors(entry.group.position, S.player.pos).normalize();
        const dot = _camFwd.dot(_toBeacon);
        if (dot > 0.978) {
          const anglePenalty = (1 - dot) * 40 + dist * 0.05;
          if (anglePenalty < bestScore) {
            bestScore = anglePenalty;
            bestIdx = i;
            bestDist = dist;
          }
        }
      }
    }

    // 3. Also allow scanning if crosshair directly hits the target entity itself within 12m
    if (bestIdx === -1 && S.hoveredEntityKey) {
      for (let i = 0; i < inspectionState.beaconEntries.length; i++) {
        if (inspectionState.checked.has(i)) continue;
        const entry = inspectionState.beaconEntries[i];
        if (entry.target.entity_key === S.hoveredEntityKey) {
          const dist = S.player.pos.distanceTo(entry.group.position);
          if (dist <= BEACON_SCAN_DIST) {
            bestIdx = i;
            bestDist = dist;
            break;
          }
        }
      }
    }

    inspectionState.lockedBeaconIdx = bestIdx;
    inspectionState.lockedBeaconDist = bestDist;

    if (bestIdx !== -1) {
      const t = S.inspectionTargets[bestIdx];
      D.elBeaconPromptText.textContent =
        "已锁定 " +
        (t.label || t.entity_key) +
        " (" +
        bestDist.toFixed(1) +
        "m) — 按 [E] 扫描确认";
      D.elBeaconPrompt.classList.remove("hidden");
      D.elBtnScanTarget.disabled = false;
      D.elCrosshair.classList.add("beacon-locked");
    } else {
      D.elBeaconPrompt.classList.add("hidden");
      D.elBtnScanTarget.disabled = true;
      D.elCrosshair.classList.remove("beacon-locked");
    }
  }
  WT.updateBeaconTargeting = updateBeaconTargeting;

  function runCrosshairRaycast(forceNow) {
    const S = WT.state;
    const D = WT.dom;
    const T = WT.three;
    const now = performance.now();
    if (!forceNow && now - S.lastRaycastMs < S.adaptiveRaycastInterval) {
      return;
    }
    S.lastRaycastMs = now;

    const visibleMeshes = S.pickableMeshes.filter((m) => m.visible);
    const allowSceneAssetPick =
      S.sceneAssetDisplayState === "full" &&
      S.currentViewMode === "pbr" &&
      T.sceneAssetsGroup.visible &&
      S.sceneAssetPickableMeshes.length > 0;
    const visibleSceneMeshes = allowSceneAssetPick
      ? S.sceneAssetPickableMeshes.filter((m) => m.visible)
      : [];
    if (visibleMeshes.length === 0 && visibleSceneMeshes.length === 0) return;

    const t0 = performance.now();
    S.raycaster.setFromCamera(S.centerNDC, T.camera);
    const hits = visibleMeshes.length > 0 ? S.raycaster.intersectObjects(visibleMeshes, false) : [];
    const sceneHits =
      visibleSceneMeshes.length > 0
        ? S.raycaster.intersectObjects(visibleSceneMeshes, false)
        : [];
    const elapsed = performance.now() - t0;

    // Adaptively throttle if model has massive triangle counts so 60fps stays smooth
    if (elapsed > 10) {
      S.adaptiveRaycastInterval = WT.util.clamp(Math.round(elapsed * 6.5), 110, 340);
    } else {
      S.adaptiveRaycastInterval = 80;
    }

    const structHit = hits.length > 0 ? hits[0] : null;
    const sceneHit = sceneHits.length > 0 ? sceneHits[0] : null;

    let foundKey = null;
    let hitSceneAssetName = null;
    if (structHit && (!sceneHit || structHit.distance <= sceneHit.distance)) {
      const nodeName = structHit.object.userData.structaiNodeName || structHit.object.name;
      const ranges = S.triRanges[nodeName];
      foundKey = WT.util.binarySearchTriRange(ranges, structHit.faceIndex);
    } else if (sceneHit) {
      hitSceneAssetName = sceneHit.object.userData.sceneAssetName || "建筑表皮";
    }

    S.hoveredEntityKey = foundKey;
    if (foundKey && S.entities[foundKey]) {
      const ent = S.entities[foundKey];
      D.elInspectBadgeTag.textContent = WT.util.roleDisplayName(ent.role);
      D.elInspectBadgeText.textContent = formatEntityBadge(ent);
      if (D.elInspectBadgeHint) D.elInspectBadgeHint.textContent = "[E] / 右键 固定详情";
      D.elInspectBadge.classList.remove("hidden");
      D.elCrosshair.classList.add("targeting");
    } else if (hitSceneAssetName) {
      D.elInspectBadgeTag.textContent = "建筑场景";
      D.elInspectBadgeText.textContent = hitSceneAssetName;
      if (D.elInspectBadgeHint) D.elInspectBadgeHint.textContent = "[B] 切换建筑表皮";
      D.elInspectBadge.classList.remove("hidden");
      D.elCrosshair.classList.add("targeting");
    } else {
      D.elInspectBadge.classList.add("hidden");
      D.elCrosshair.classList.remove("targeting");
    }
  }
  WT.runCrosshairRaycast = runCrosshairRaycast;

  function performPrimaryInspectAction() {
    const S = WT.state;
    runCrosshairRaycast(true);
    updateBeaconTargeting();

    if (S.inspectionState.active && S.inspectionState.lockedBeaconIdx !== -1) {
      markBeaconInspected(S.inspectionState.lockedBeaconIdx);
      return true;
    }
    if (S.hoveredEntityKey && S.entities[S.hoveredEntityKey]) {
      showPinnedDetailCard(S.hoveredEntityKey);
      return true;
    }
    return false;
  }
  WT.performPrimaryInspectAction = performPrimaryInspectAction;

  function animateBeacons(timeSec, dt) {
    const S = WT.state;
    const inspectionState = S.inspectionState;
    const shockwaves = S.shockwaves;

    if (inspectionState.active) {
      for (let i = 0; i < inspectionState.beaconEntries.length; i++) {
        const e = inspectionState.beaconEntries[i];
        const checked = inspectionState.checked.has(i);
        const s = checked ? 0.88 : 1.0 + 0.2 * Math.sin(timeSec * 3.8 + e.pulsePhase);
        e.ringMesh.scale.set(s, s, s);
        e.ringMesh.rotation.z = timeSec * (checked ? 0.4 : 1.6) + e.pulsePhase;
      }
    }

    for (let i = shockwaves.length - 1; i >= 0; i--) {
      const sw = shockwaves[i];
      sw.age += dt;
      const frac = sw.age / sw.maxAge;
      if (frac >= 1) {
        WT.three.scene.remove(sw.mesh);
        sw.mesh.geometry.dispose();
        sw.mesh.material.dispose();
        shockwaves.splice(i, 1);
      } else {
        const sc = 1 + frac * 6.5;
        sw.mesh.scale.set(sc, sc, 1);
        sw.mesh.material.opacity = 0.85 * (1 - frac);
      }
    }
  }
  WT.animateBeacons = animateBeacons;

  WT.initInspectionAndHud = function initInspectionAndHud() {
    const S = WT.state;
    const D = WT.dom;

    _camFwd = new THREE.Vector3();
    _toBeacon = new THREE.Vector3();

    const inspectionState = {
      active: false,
      checked: new Set(),
      startTimeMs: 0,
      completedModalShown: false,
      beaconsGroup: new THREE.Group(),
      beaconEntries: [], // { target, idx, group, coreMat, ringMesh, ringMat, pillarMat, hitSphere, pulsePhase }
      lockedBeaconIdx: -1,
      lockedBeaconDist: Infinity,
      listRowEls: [],
    };
    inspectionState.beaconsGroup.visible = false;
    WT.three.scene.add(inspectionState.beaconsGroup);
    S.inspectionState = inspectionState;
    S.shockwaves = [];

    const raycaster = new THREE.Raycaster();
    raycaster.far = Math.min(Math.max(S.modelSpan * 2.2, 80), 220);
    S.raycaster = raycaster;
    S.centerNDC = new THREE.Vector2(0, 0);
    S.hoveredEntityKey = null;
    S.lastRaycastMs = 0;
    S.adaptiveRaycastInterval = 80;

    // Inspection & Detail HUD Button Listeners
    D.elBtnToggleInspection.addEventListener("click", () => toggleInspectionMode());
    D.elBtnCloseDetail.addEventListener("click", () => D.elDetailCard.classList.add("hidden"));
    D.elBeaconPrompt.addEventListener("click", () => {
      if (S.inspectionState.lockedBeaconIdx !== -1) {
        markBeaconInspected(S.inspectionState.lockedBeaconIdx);
      }
    });
    D.elBtnScanTarget.addEventListener("click", () => {
      if (S.inspectionState.lockedBeaconIdx !== -1) {
        markBeaconInspected(S.inspectionState.lockedBeaconIdx);
      }
    });
    D.elBtnExportReport.addEventListener("click", exportInspectionReportTxt);
    D.elBtnModalExport.addEventListener("click", exportInspectionReportTxt);
    D.elBtnModalClose.addEventListener("click", () => D.elCompleteModal.classList.add("hidden"));
  };
})(window.__STRUCTAI_WT__ = window.__STRUCTAI_WT__ || {});
