(function (WT) {
  "use strict";

  // ---------------------------------------------------------------------------
  // Player State, Physics, Teleport, Camera & Input Handling
  // ---------------------------------------------------------------------------
  let _moveVec = null;
  let _fwdXZ = null;
  let _rightXZ = null;
  let _camPivot = null;
  let _camBackDir = null;
  let _camRightDir = null;
  let _camDesired = null;

  function resolveHorizontalCollisions(posVec, feetY) {
    const CONST = WT.CONST;
    const clamp = WT.util.clamp;
    const colliderGrid = WT.state.colliderGrid;

    const yLow = feetY + 0.12;
    const yHigh = feetY + CONST.PLAYER_HEIGHT;
    const r = CONST.PLAYER_RADIUS;
    const r2 = r * r;

    for (let iter = 0; iter < 2; iter++) {
      colliderGrid.forEachNear(posVec.x, posVec.z, r + 0.05, (box) => {
        // Vertical overlap check: box = [x0, x1, y0, y1, z0, z1]
        if (box[3] < yLow || box[2] > yHigh) return;

        const qx = clamp(posVec.x, box[0], box[1]);
        const qz = clamp(posVec.z, box[4], box[5]);
        const dx = posVec.x - qx;
        const dz = posVec.z - qz;
        const d2 = dx * dx + dz * dz;

        if (d2 >= r2) return;

        if (d2 > 1e-10) {
          const dist = Math.sqrt(d2);
          const push = r - dist + 0.001;
          posVec.x += (dx / dist) * push;
          posVec.z += (dz / dist) * push;
        } else {
          // Player center is inside the AABB: push out along nearest edge
          const penLeft = Math.abs(posVec.x - box[0]);
          const penRight = Math.abs(box[1] - posVec.x);
          const penFront = Math.abs(posVec.z - box[4]);
          const penBack = Math.abs(box[5] - posVec.z);
          const minPen = Math.min(penLeft, penRight, penFront, penBack);
          if (minPen === penLeft) posVec.x = box[0] - r - 0.002;
          else if (minPen === penRight) posVec.x = box[1] + r + 0.002;
          else if (minPen === penFront) posVec.z = box[4] - r - 0.002;
          else posVec.z = box[5] + r + 0.002;
        }
      });
    }
  }
  WT.resolveHorizontalCollisions = resolveHorizontalCollisions;

  function detectStoryIndexFromY(feetY) {
    const stories = WT.state.stories;
    let bestIdx = 0;
    let bestDist = Infinity;
    for (let i = 0; i < stories.length; i++) {
      const z = stories[i].z_m;
      const diff = feetY - z;
      // Prefer stories at or just below feet
      const score = diff >= -0.6 ? Math.abs(diff) : Math.abs(diff) + 4.0;
      if (score < bestDist) {
        bestDist = score;
        bestIdx = i;
      }
    }
    return bestIdx;
  }
  WT.detectStoryIndexFromY = detectStoryIndexFromY;

  function updateActiveStoryUI(idx) {
    const S = WT.state;
    const D = WT.dom;
    if (idx < 0 || idx >= S.stories.length) return;
    S.player.activeStoryIndex = idx;
    const st = S.stories[idx];
    D.elCurrentStoryBadge.textContent = st.name + " · " + st.z_m.toFixed(1) + "m";
    D.elMinimapStoryLabel.textContent = st.name;

    const btns = D.elElevatorList.querySelectorAll(".floor-btn");
    btns.forEach((b) => {
      const bIdx = Number(b.getAttribute("data-story-index"));
      b.classList.toggle("active", bIdx === idx);
    });
  }
  WT.updateActiveStoryUI = updateActiveStoryUI;

  function startSmoothTeleport(targetPos, lookAtPos) {
    const S = WT.state;
    const smoothMove = S.smoothMove;
    const player = S.player;
    const clamp = WT.util.clamp;

    smoothMove.active = true;
    smoothMove.startPos.copy(player.pos);
    smoothMove.endPos.copy(targetPos);
    smoothMove.elapsed = 0;
    smoothMove.duration = 0.3;
    player.velY = 0;

    if (lookAtPos) {
      const dx = lookAtPos.x - targetPos.x;
      const dy = lookAtPos.y - targetPos.y;
      const dz = lookAtPos.z - targetPos.z;
      const horiz = Math.hypot(dx, dz);
      smoothMove.startYaw = player.yaw;
      smoothMove.startPitch = player.pitch;
      smoothMove.endYaw = Math.atan2(-dx, -dz);
      smoothMove.endPitch = clamp(Math.atan2(dy, Math.max(horiz, 0.001)), -1.35, 1.35);
      smoothMove.rotateCamera = true;
    } else {
      smoothMove.rotateCamera = false;
    }
  }
  WT.startSmoothTeleport = startSmoothTeleport;

  function teleportToStory(storyIndex, instant) {
    const S = WT.state;
    const clamp = WT.util.clamp;
    const EYE_HEIGHT = WT.CONST.EYE_HEIGHT;

    const idx = clamp(storyIndex, 0, S.stories.length - 1);
    const st = S.stories[idx];
    const sp = st.spawn_yup || [S.centerX, st.z_m + EYE_HEIGHT, S.centerZ];
    const target = new THREE.Vector3(sp[0], sp[1], sp[2]);
    resolveHorizontalCollisions(target, target.y - EYE_HEIGHT);

    const dx = S.centerX - target.x;
    const dz = S.centerZ - target.z;
    const lookTarget =
      Math.hypot(dx, dz) > 0.6
        ? new THREE.Vector3(S.centerX, target.y - 0.1, S.centerZ)
        : new THREE.Vector3(target.x, target.y, target.z - 5.0);

    if (instant) {
      S.player.pos.copy(target);
      S.player.velY = 0;
      const ddx = lookTarget.x - target.x;
      const ddz = lookTarget.z - target.z;
      S.player.yaw = Math.atan2(-ddx, -ddz);
      S.player.avatarYaw = S.player.yaw;
      S.player.pitch = -0.05;
      S.smoothMove.active = false;
    } else {
      startSmoothTeleport(target, null);
    }
    updateActiveStoryUI(idx);
  }
  WT.teleportToStory = teleportToStory;

  function buildFloorElevatorUI() {
    const S = WT.state;
    const D = WT.dom;
    const escapeHtml = WT.util.escapeHtml;

    D.elElevatorCount.textContent = S.stories.length + " 层";
    D.elElevatorList.innerHTML = "";
    // Render highest floor at top like a real building elevator
    for (let i = S.stories.length - 1; i >= 0; i--) {
      const st = S.stories[i];
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "floor-btn";
      btn.setAttribute("data-story-index", String(i));
      const elevSign = st.z_m > 0.01 ? "+" : "";
      btn.innerHTML =
        '<span class="floor-name">' +
        escapeHtml(st.name) +
        '</span><span class="floor-elev">' +
        elevSign +
        st.z_m.toFixed(1) +
        "m</span>";
      btn.addEventListener("click", () => {
        teleportToStory(i, false);
        WT.showToast("已传送至楼层：" + st.name);
      });
      D.elElevatorList.appendChild(btn);
    }
  }
  WT.buildFloorElevatorUI = buildFloorElevatorUI;

  function updateSpeedUI() {
    WT.dom.elSpeed.textContent = WT.state.player.speed.toFixed(1) + " m/s";
  }
  WT.updateSpeedUI = updateSpeedUI;

  function adjustSpeed(delta) {
    const player = WT.state.player;
    player.speed = WT.util.clamp(
      Math.round((player.speed + delta) * 2) / 2,
      WT.CONST.MIN_SPEED,
      WT.CONST.MAX_SPEED
    );
    updateSpeedUI();
  }
  WT.adjustSpeed = adjustSpeed;

  function toggleFlyMode(forceVal) {
    const player = WT.state.player;
    const elMoveMode = WT.dom.elMoveMode;
    player.flyMode = typeof forceVal === "boolean" ? forceVal : !player.flyMode;
    player.velY = 0;
    elMoveMode.textContent = player.flyMode ? "自由飞行" : "贴地行走";
    elMoveMode.classList.toggle("accent-cyan", !player.flyMode);
    elMoveMode.classList.toggle("accent-amber", player.flyMode);
    WT.showToast(
      player.flyMode ? "已切换至：自由飞行模式 (Space/E上升 · C下降)" : "已切换至：贴地行走模式"
    );
  }
  WT.toggleFlyMode = toggleFlyMode;

  function updateCameraViewUI() {
    const player = WT.state.player;
    const avatar = WT.state.avatar;
    const elCameraMode = WT.dom.elCameraMode;
    if (elCameraMode) {
      elCameraMode.textContent = player.thirdPerson ? "第三人称" : "第一人称";
      elCameraMode.classList.toggle("accent-pink", player.thirdPerson);
      elCameraMode.classList.toggle("accent-cyan", !player.thirdPerson);
    }
    if (avatar) {
      avatar.root.visible = player.thirdPerson;
    }
  }
  WT.updateCameraViewUI = updateCameraViewUI;

  function toggleCameraView(forceThirdPerson) {
    const player = WT.state.player;
    player.thirdPerson =
      typeof forceThirdPerson === "boolean" ? forceThirdPerson : !player.thirdPerson;
    updateCameraViewUI();
    WT.showToast(
      player.thirdPerson ? "已切换至：第三人称视角 (双马尾少女)" : "已切换至：第一人称视角"
    );
  }
  WT.toggleCameraView = toggleCameraView;

  function requestCanvasPointerLock() {
    const elCanvas = WT.dom.elCanvas;
    if (!elCanvas.requestPointerLock) return;
    try {
      const res = elCanvas.requestPointerLock();
      if (res && typeof res.catch === "function") {
        res.catch(() => {
          // Gracefully fall back to drag-look (e.g. inside QWebEngineView)
        });
      }
    } catch (_) {
      // Fallback drag-look already active
    }
  }
  WT.requestCanvasPointerLock = requestCanvasPointerLock;

  function enterWalkthrough() {
    WT.state.hasEntered = true;
    WT.dom.elStartSplash.classList.add("hidden");
    requestCanvasPointerLock();
  }
  WT.enterWalkthrough = enterWalkthrough;

  function stepMovement(dt) {
    const S = WT.state;
    const CONST = WT.CONST;
    const clamp = WT.util.clamp;
    const angleLerp = WT.util.angleLerp;
    const keys = S.keys;
    const player = S.player;
    const smoothMove = S.smoothMove;

    // Cancel smooth teleport if user starts walking/flying manually
    const manualInput =
      keys.KeyW ||
      keys.KeyS ||
      keys.KeyA ||
      keys.KeyD ||
      keys.ArrowUp ||
      keys.ArrowDown ||
      keys.ArrowLeft ||
      keys.ArrowRight;

    if (smoothMove.active) {
      if (manualInput) {
        smoothMove.active = false;
      } else {
        smoothMove.elapsed += dt;
        const u = clamp(smoothMove.elapsed / smoothMove.duration, 0, 1);
        const ease = 1 - Math.pow(1 - u, 3);
        player.pos.lerpVectors(smoothMove.startPos, smoothMove.endPos, ease);
        if (smoothMove.rotateCamera) {
          player.yaw = angleLerp(smoothMove.startYaw, smoothMove.endYaw, ease);
          player.pitch =
            smoothMove.startPitch + (smoothMove.endPitch - smoothMove.startPitch) * ease;
        }
        player.lastMoveX = 0;
        player.lastMoveZ = 0;
        player.lastHorizSpeed = 0;
        if (u >= 1) {
          smoothMove.active = false;
        }
        return;
      }
    }

    const prevX = player.pos.x;
    const prevZ = player.pos.z;

    const fwdInput = (keys.KeyW || keys.ArrowUp ? 1 : 0) - (keys.KeyS || keys.ArrowDown ? 1 : 0);
    const sideInput = (keys.KeyD || keys.ArrowRight ? 1 : 0) - (keys.KeyA || keys.ArrowLeft ? 1 : 0);
    const sprint = keys.ShiftLeft || keys.ShiftRight ? CONST.SPRINT_MULTIPLIER : 1.0;
    const curSpeed = player.speed * sprint;

    _fwdXZ.set(-Math.sin(player.yaw), 0, -Math.cos(player.yaw));
    _rightXZ.set(Math.cos(player.yaw), 0, -Math.sin(player.yaw));

    _moveVec.set(0, 0, 0);
    if (fwdInput !== 0) _moveVec.addScaledVector(_fwdXZ, fwdInput);
    if (sideInput !== 0) _moveVec.addScaledVector(_rightXZ, sideInput);
    if (_moveVec.lengthSq() > 1e-6) {
      _moveVec.normalize().multiplyScalar(curSpeed * dt);
    }

    if (player.flyMode) {
      const upInput =
        (keys.Space || keys.KeyE ? 1 : 0) -
        (keys.KeyC || keys.ControlLeft || keys.ControlRight ? 1 : 0);
      player.pos.x += _moveVec.x;
      player.pos.z += _moveVec.z;
      player.pos.y += upInput * curSpeed * 0.85 * dt;
      player.pos.y = Math.max(player.pos.y, S.groundPlaneY + 0.35);
    } else {
      // Sub-step horizontal movement to prevent tunneling through thin shear walls
      const horizDist = Math.hypot(_moveVec.x, _moveVec.z);
      const steps = Math.max(1, Math.ceil(horizDist / 0.22));
      const stepX = _moveVec.x / steps;
      const stepZ = _moveVec.z / steps;

      let feetY = player.pos.y - CONST.EYE_HEIGHT;
      for (let s = 0; s < steps; s++) {
        player.pos.x += stepX;
        player.pos.z += stepZ;
        resolveHorizontalCollisions(player.pos, feetY);
      }

      const supportY = S.slabGrid.findSupportY(player.pos.x, player.pos.z, feetY, S.groundY);
      player.velY += CONST.GRAVITY * dt;
      feetY += player.velY * dt;

      if (feetY <= supportY) {
        feetY = supportY;
        player.velY = 0;
        player.isGrounded = true;
      } else {
        player.isGrounded = false;
      }
      player.pos.y = feetY + CONST.EYE_HEIGHT;
    }

    const ddx = player.pos.x - prevX;
    const ddz = player.pos.z - prevZ;
    player.lastMoveX = ddx;
    player.lastMoveZ = ddz;
    player.lastHorizSpeed = dt > 1e-5 ? Math.hypot(ddx, ddz) / dt : 0;
  }
  WT.stepMovement = stepMovement;

  function updateCameraTransform(dt) {
    const S = WT.state;
    const T = WT.three;
    const CONST = WT.CONST;
    const player = S.player;
    const camera = T.camera;
    const skyDome = T.skyDome;

    if (!player.thirdPerson) {
      camera.position.copy(player.pos);
      camera.rotation.y = player.yaw;
      camera.rotation.x = player.pitch;
      skyDome.position.copy(player.pos);
      return;
    }

    // Over-the-shoulder third-person spring-arm camera with collider clipping pull-in
    _camPivot.set(player.pos.x, player.pos.y - 0.14, player.pos.z);

    const cosPitch = Math.cos(player.pitch);
    const sinPitch = Math.sin(player.pitch);
    const sinYaw = Math.sin(player.yaw);
    const cosYaw = Math.cos(player.yaw);

    // Camera looks along (-sinYaw*cosPitch, sinPitch, -cosYaw*cosPitch)
    // Back direction is the opposite:
    _camBackDir.set(sinYaw * cosPitch, -sinPitch, cosYaw * cosPitch);
    _camRightDir.set(cosYaw, 0, -sinYaw);

    let targetDist = CONST.THIRD_PERSON_DIST;
    const samples = 7;
    for (let i = 1; i <= samples; i++) {
      const d = (CONST.THIRD_PERSON_DIST * i) / samples;
      const frac = d / CONST.THIRD_PERSON_DIST;
      const sx = _camPivot.x + _camBackDir.x * d + _camRightDir.x * CONST.THIRD_PERSON_RIGHT * frac;
      const sy = _camPivot.y + _camBackDir.y * d + CONST.THIRD_PERSON_UP * frac;
      const sz = _camPivot.z + _camBackDir.z * d + _camRightDir.z * CONST.THIRD_PERSON_RIGHT * frac;

      if (sy < S.groundPlaneY + 0.25) {
        targetDist = Math.min(targetDist, Math.max(CONST.THIRD_PERSON_MIN_DIST, d - 0.15));
        break;
      }

      let blocked = false;
      S.colliderGrid.forEachNear(sx, sz, 0.28, (box) => {
        if (blocked) return;
        if (
          sx >= box[0] - 0.22 &&
          sx <= box[1] + 0.22 &&
          sy >= box[2] - 0.10 &&
          sy <= box[3] + 0.10 &&
          sz >= box[4] - 0.22 &&
          sz <= box[5] + 0.22
        ) {
          blocked = true;
        }
      });
      if (blocked) {
        targetDist = Math.min(targetDist, Math.max(CONST.THIRD_PERSON_MIN_DIST, d - 0.25));
        break;
      }
    }

    const camFollowRate = targetDist < player.camDistCurrent ? 22.0 : 9.0;
    player.camDistCurrent += (targetDist - player.camDistCurrent) * (1 - Math.exp(-camFollowRate * dt));

    const shoulderFrac = player.camDistCurrent / CONST.THIRD_PERSON_DIST;
    _camDesired.set(
      _camPivot.x + _camBackDir.x * player.camDistCurrent + _camRightDir.x * CONST.THIRD_PERSON_RIGHT * shoulderFrac,
      Math.max(
        S.groundPlaneY + 0.25,
        _camPivot.y + _camBackDir.y * player.camDistCurrent + CONST.THIRD_PERSON_UP * shoulderFrac
      ),
      _camPivot.z + _camBackDir.z * player.camDistCurrent + _camRightDir.z * CONST.THIRD_PERSON_RIGHT * shoulderFrac
    );

    camera.position.copy(_camDesired);
    camera.rotation.y = player.yaw;
    camera.rotation.x = player.pitch;
    skyDome.position.copy(_camDesired);
  }
  WT.updateCameraTransform = updateCameraTransform;

  WT.initPhysicsAndCamera = function initPhysicsAndCamera() {
    const S = WT.state;
    const D = WT.dom;
    const T = WT.three;
    const CONST = WT.CONST;
    const clamp = WT.util.clamp;

    _moveVec = new THREE.Vector3();
    _fwdXZ = new THREE.Vector3();
    _rightXZ = new THREE.Vector3();
    _camPivot = new THREE.Vector3();
    _camBackDir = new THREE.Vector3();
    _camRightDir = new THREE.Vector3();
    _camDesired = new THREE.Vector3();

    const player = {
      pos: new THREE.Vector3(0, S.groundY + CONST.EYE_HEIGHT, 0),
      velY: 0,
      yaw: 0,
      avatarYaw: 0,
      pitch: 0,
      flyMode: false,
      thirdPerson: true,
      camDistCurrent: CONST.THIRD_PERSON_DIST,
      isGrounded: true,
      speed: 6.0,
      activeStoryIndex: 0,
      lastMoveX: 0,
      lastMoveZ: 0,
      lastHorizSpeed: 0,
    };
    S.player = player;

    if (S.avatar) {
      S.avatar.root.visible = player.thirdPerson;
    }

    S.smoothMove = {
      active: false,
      startPos: new THREE.Vector3(),
      endPos: new THREE.Vector3(),
      startYaw: 0,
      endYaw: 0,
      startPitch: 0,
      endPitch: 0,
      rotateCamera: false,
      elapsed: 0,
      duration: 0.3,
    };

    S.keys = {};
    S.isPointerLocked = false;
    S.isDraggingLook = false;
    S.dragStartX = 0;
    S.dragStartY = 0;
    S.dragLastX = 0;
    S.dragLastY = 0;
    S.dragMovedDist = 0;
    S.keyEDownAt = 0;
    S.keyEHandledOnDown = false;
    S.hasEntered = false;

    updateCameraViewUI();

    D.elBtnEnter.addEventListener("click", (ev) => {
      ev.stopPropagation();
      enterWalkthrough();
    });

    D.elStartSplash.addEventListener("click", (ev) => {
      if (ev.target === D.elStartSplash) {
        enterWalkthrough();
      }
    });

    document.addEventListener("pointerlockchange", () => {
      S.isPointerLocked = document.pointerLockElement === D.elCanvas;
      D.elCanvas.classList.toggle("pointer-locked", S.isPointerLocked);
      if (S.isPointerLocked) {
        S.isDraggingLook = false;
        D.elCanvas.classList.remove("dragging");
      }
    });

    document.addEventListener("mousemove", (ev) => {
      if (S.isPointerLocked) {
        const sensitivity = 0.0021;
        player.yaw -= ev.movementX * sensitivity;
        player.pitch = clamp(player.pitch - ev.movementY * sensitivity, -1.48, 1.48);
        return;
      }
      if (S.isDraggingLook) {
        const dx = ev.clientX - S.dragLastX;
        const dy = ev.clientY - S.dragLastY;
        S.dragLastX = ev.clientX;
        S.dragLastY = ev.clientY;
        S.dragMovedDist += Math.hypot(dx, dy);
        const dragSensitivity = 0.0042;
        player.yaw -= dx * dragSensitivity;
        player.pitch = clamp(player.pitch - dy * dragSensitivity, -1.48, 1.48);
      }
    });

    D.elCanvas.addEventListener("mousedown", (ev) => {
      if (!S.hasEntered) return;
      if (ev.button === 0 && !S.isPointerLocked) {
        S.isDraggingLook = true;
        S.dragStartX = ev.clientX;
        S.dragStartY = ev.clientY;
        S.dragLastX = ev.clientX;
        S.dragLastY = ev.clientY;
        S.dragMovedDist = 0;
        D.elCanvas.classList.add("dragging");
      } else if (ev.button === 2) {
        ev.preventDefault();
        WT.performPrimaryInspectAction();
      }
    });

    window.addEventListener("mouseup", (ev) => {
      if (ev.button === 0 && S.isDraggingLook) {
        S.isDraggingLook = false;
        D.elCanvas.classList.remove("dragging");
        // Short stationary click on canvas attempts PointerLock
        const moved = Math.hypot(ev.clientX - S.dragStartX, ev.clientY - S.dragStartY);
        if (moved < 4 && S.dragMovedDist < 5 && ev.target === D.elCanvas && S.hasEntered) {
          requestCanvasPointerLock();
        }
      }
    });

    D.elCanvas.addEventListener("contextmenu", (ev) => {
      ev.preventDefault();
    });

    D.elCanvas.addEventListener(
      "wheel",
      (ev) => {
        if (!S.hasEntered) return;
        ev.preventDefault();
        const step = ev.deltaY < 0 ? 1.5 : -1.5;
        adjustSpeed(step);
      },
      { passive: false }
    );

    window.addEventListener("keydown", (ev) => {
      if (ev.target && (ev.target.tagName === "INPUT" || ev.target.tagName === "TEXTAREA")) {
        return;
      }
      const code = ev.code;

      if (!S.hasEntered && (code === "Enter" || code === "Space")) {
        if (!D.elStartSplash.classList.contains("hidden")) {
          ev.preventDefault();
          enterWalkthrough();
          return;
        }
      }

      if (
        code === "Space" ||
        code === "ArrowUp" ||
        code === "ArrowDown" ||
        code === "ArrowLeft" ||
        code === "ArrowRight"
      ) {
        ev.preventDefault();
      }

      const wasDown = !!S.keys[code];
      S.keys[code] = true;

      if (wasDown) return;

      if (code === "KeyF") {
        toggleFlyMode();
      } else if (code === "KeyV") {
        toggleCameraView();
      } else if (code === "Digit1") {
        WT.applyViewMode("pbr");
      } else if (code === "Digit2") {
        WT.applyViewMode("heatmap");
      } else if (code === "Digit3") {
        WT.applyViewMode("xray");
      } else if (code === "KeyB") {
        WT.cycleSceneAssetDisplayState();
      } else if (code === "KeyG") {
        WT.toggleInspectionMode();
      } else if (code === "Space" && !player.flyMode && player.isGrounded) {
        player.velY = CONST.JUMP_VELOCITY;
        player.isGrounded = false;
      } else if (code === "KeyE") {
        S.keyEDownAt = performance.now();
        S.keyEHandledOnDown = false;
        // Immediate scan when aiming at an in-range beacon (in both Walk & Fly modes)
        if (S.inspectionState.active && S.inspectionState.lockedBeaconIdx !== -1) {
          WT.markBeaconInspected(S.inspectionState.lockedBeaconIdx);
          S.keyEHandledOnDown = true;
        } else if (!player.flyMode) {
          WT.performPrimaryInspectAction();
          S.keyEHandledOnDown = true;
        }
      } else if (code === "Escape") {
        if (!D.elCompleteModal.classList.contains("hidden")) {
          D.elCompleteModal.classList.add("hidden");
        } else if (!D.elDetailCard.classList.contains("hidden")) {
          D.elDetailCard.classList.add("hidden");
        }
      }
    });

    window.addEventListener("keyup", (ev) => {
      const code = ev.code;
      S.keys[code] = false;
      // In Fly mode, quick tap on E pins detail card while hold ascends
      if (code === "KeyE" && player.flyMode && !S.keyEHandledOnDown) {
        if (performance.now() - S.keyEDownAt < 240) {
          WT.performPrimaryInspectAction();
        }
      }
    });

    window.addEventListener("blur", () => {
      Object.keys(S.keys).forEach((k) => {
        S.keys[k] = false;
      });
      S.isDraggingLook = false;
      D.elCanvas.classList.remove("dragging");
    });

    // Core Movement & Render-Mode HUD Button Listeners
    D.elBtnToggleFly.addEventListener("click", () => toggleFlyMode());
    if (D.elBtnToggleView) {
      D.elBtnToggleView.addEventListener("click", () => toggleCameraView());
    }
    D.elBtnSpeedDown.addEventListener("click", () => adjustSpeed(-1.5));
    D.elBtnSpeedUp.addEventListener("click", () => adjustSpeed(1.5));
    if (D.elBtnToggleSceneAssets) {
      D.elBtnToggleSceneAssets.addEventListener("click", () => WT.cycleSceneAssetDisplayState());
    }
    document.querySelectorAll(".mode-btn[data-view-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        WT.applyViewMode(btn.getAttribute("data-view-mode"));
      });
    });

    // Resize Handler
    window.addEventListener("resize", () => {
      const w = window.innerWidth;
      const h = Math.max(window.innerHeight, 1);
      T.camera.aspect = w / h;
      T.camera.updateProjectionMatrix();
      T.renderer.setSize(w, h, false);
    });
  };
})(window.__STRUCTAI_WT__ = window.__STRUCTAI_WT__ || {});
