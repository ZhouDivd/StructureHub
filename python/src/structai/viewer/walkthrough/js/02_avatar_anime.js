(function (WT) {
  "use strict";

  // ---------------------------------------------------------------------------
  // Procedural 3D Twin-Tail Anime Girl Avatar (100% Offline Three.js)
  // ---------------------------------------------------------------------------
  function createAnimeFaceTexture(closedEyes) {
    const c = document.createElement("canvas");
    c.width = 256;
    c.height = 256;
    const g = c.getContext("2d");

    // Warm porcelain anime skin base
    g.fillStyle = "#ffe6d6";
    g.fillRect(0, 0, 256, 256);

    // Subtle warm forehead & chin shading
    const skinGrad = g.createLinearGradient(0, 20, 0, 240);
    skinGrad.addColorStop(0, "rgba(255, 210, 190, 0.25)");
    skinGrad.addColorStop(0.55, "rgba(255, 230, 214, 0.0)");
    skinGrad.addColorStop(1, "rgba(244, 188, 168, 0.28)");
    g.fillStyle = skinGrad;
    g.fillRect(0, 0, 256, 256);

    // Rosy cheek blushes
    const drawBlush = (cx, cy) => {
      const bg = g.createRadialGradient(cx, cy, 2, cx, cy, 22);
      bg.addColorStop(0, "rgba(255, 130, 155, 0.42)");
      bg.addColorStop(1, "rgba(255, 130, 155, 0.0)");
      g.fillStyle = bg;
      g.beginPath();
      g.ellipse(cx, cy, 22, 13, 0, 0, Math.PI * 2);
      g.fill();
    };
    drawBlush(68, 166);
    drawBlush(188, 166);

    // Delicate eyebrows
    g.strokeStyle = "#d96b93";
    g.lineWidth = 3.2;
    g.lineCap = "round";
    g.beginPath();
    g.moveTo(64, 98);
    g.quadraticCurveTo(84, 90, 104, 96);
    g.moveTo(152, 96);
    g.quadraticCurveTo(172, 90, 192, 98);
    g.stroke();

    const drawEye = (cx, cy, isLeft) => {
      if (closedEyes) {
        g.strokeStyle = "#3b2338";
        g.lineWidth = 4.2;
        g.beginPath();
        g.moveTo(cx - 19, cy + 4);
        g.quadraticCurveTo(cx, cy - 10, cx + 19, cy + 4);
        g.stroke();
        // Cute outer lash tick
        const dir = isLeft ? -1 : 1;
        g.lineWidth = 2.5;
        g.beginPath();
        g.moveTo(cx + dir * 18, cy + 2);
        g.lineTo(cx + dir * 24, cy - 4);
        g.stroke();
        return;
      }

      // Sclera white
      g.fillStyle = "#ffffff";
      g.beginPath();
      g.ellipse(cx, cy, 21, 24, 0, 0, Math.PI * 2);
      g.fill();

      // Iris (gradient sakura-violet -> sky-cyan bottom)
      const irisGrad = g.createLinearGradient(cx, cy - 20, cx, cy + 22);
      irisGrad.addColorStop(0.0, "#3b2c68");
      irisGrad.addColorStop(0.5, "#7c4dff");
      irisGrad.addColorStop(0.88, "#f472b6");
      irisGrad.addColorStop(1.0, "#fbcfe8");
      g.fillStyle = irisGrad;
      g.beginPath();
      g.ellipse(cx, cy + 2, 15.5, 19.5, 0, 0, Math.PI * 2);
      g.fill();

      // Pupil
      g.fillStyle = "#1e1633";
      g.beginPath();
      g.ellipse(cx, cy + 3, 7.2, 9.5, 0, 0, Math.PI * 2);
      g.fill();

      // Twin bright catchlights
      g.fillStyle = "#ffffff";
      g.beginPath();
      g.ellipse(cx - 6, cy - 7, 5.2, 6.0, -0.25, 0, Math.PI * 2);
      g.fill();
      g.beginPath();
      g.arc(cx + 6.5, cy + 9, 2.8, 0, Math.PI * 2);
      g.fill();

      // Curved upper eyelash
      g.strokeStyle = "#2b1b30";
      g.lineWidth = 5.0;
      g.beginPath();
      g.moveTo(cx - 22, cy - 4);
      g.quadraticCurveTo(cx, cy - 26, cx + 22, cy - 4);
      g.stroke();

      // Subtle lower lash
      g.strokeStyle = "rgba(85, 55, 78, 0.45)";
      g.lineWidth = 2.0;
      g.beginPath();
      g.moveTo(cx - 12, cy + 22);
      g.quadraticCurveTo(cx, cy + 25, cx + 12, cy + 22);
      g.stroke();
    };

    drawEye(84, 130, true);
    drawEye(172, 130, false);

    // Tiny anime nose dot + gentle blush highlight
    g.fillStyle = "rgba(218, 145, 130, 0.55)";
    g.beginPath();
    g.arc(128, 162, 1.8, 0, Math.PI * 2);
    g.fill();

    // Cute warm smile
    g.strokeStyle = "#c96b6b";
    g.lineWidth = 3.0;
    g.beginPath();
    g.moveTo(116, 184);
    g.quadraticCurveTo(128, 193, 140, 184);
    g.stroke();

    const tex = new THREE.CanvasTexture(c);
    tex.encoding = THREE.sRGBEncoding;
    tex.needsUpdate = true;
    return tex;
  }

  function createTwinTailAnimeAvatar(targetScene) {
    const root = new THREE.Group();
    root.name = "TwinTailGirlAvatar";
    const shadowMeshes = [];

    function reg(mesh) {
      shadowMeshes.push(mesh);
      return mesh;
    }

    // Stylized anime PBR materials
    const skinMat = new THREE.MeshStandardMaterial({ color: 0xffe6d6, roughness: 0.68, metalness: 0.02 });
    const hairMat = new THREE.MeshStandardMaterial({ color: 0xff8fb1, roughness: 0.44, metalness: 0.06 });
    const hairTipMat = new THREE.MeshStandardMaterial({ color: 0xf4689a, roughness: 0.42, metalness: 0.08 });
    const ribbonMat = new THREE.MeshStandardMaterial({ color: 0x38bdf8, roughness: 0.34, metalness: 0.12 });
    const blouseMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.62, metalness: 0.02 });
    const navyMat = new THREE.MeshStandardMaterial({
      color: 0x1e3a5f,
      roughness: 0.65,
      metalness: 0.04,
      side: THREE.DoubleSide,
    });
    const sockMat = new THREE.MeshStandardMaterial({ color: 0xf1f5f9, roughness: 0.58, metalness: 0.02 });
    const shoeMat = new THREE.MeshStandardMaterial({ color: 0x3d261e, roughness: 0.38, metalness: 0.1 });

    const faceOpenTex = createAnimeFaceTexture(false);
    const faceBlinkTex = createAnimeFaceTexture(true);
    const faceMat = new THREE.MeshStandardMaterial({
      map: faceOpenTex,
      roughness: 0.62,
      metalness: 0.02,
    });

    // Hip Root Pivot (y = 0.78m)
    const hips = new THREE.Group();
    hips.position.y = 0.78;
    root.add(hips);

    // Modest navy shorts under skirt
    const shortsMesh = reg(new THREE.Mesh(new THREE.CylinderGeometry(0.118, 0.132, 0.15, 16), navyMat));
    shortsMesh.position.y = -0.02;
    hips.add(shortsMesh);

    // Torso (waist -> shoulders)
    const torso = new THREE.Group();
    hips.add(torso);

    const lowerWaist = reg(new THREE.Mesh(new THREE.CylinderGeometry(0.102, 0.115, 0.14, 16), blouseMat));
    lowerWaist.position.y = 0.09;
    torso.add(lowerWaist);

    const upperChest = reg(new THREE.Mesh(new THREE.CylinderGeometry(0.132, 0.102, 0.24, 16), blouseMat));
    upperChest.position.y = 0.27;
    torso.add(upperChest);

    const shoulderCap = reg(
      new THREE.Mesh(new THREE.SphereGeometry(0.132, 16, 12, 0, Math.PI * 2, 0, Math.PI * 0.55), blouseMat)
    );
    shoulderCap.position.y = 0.36;
    shoulderCap.scale.set(1.08, 0.55, 0.85);
    torso.add(shoulderCap);

    // Sailor collar + front V-plastron + sky-cyan ribbon bow
    const collarBack = reg(new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.022, 0.16), navyMat));
    collarBack.position.set(0, 0.39, 0.045);
    collarBack.rotation.x = 0.28;
    torso.add(collarBack);

    const collarStripe = new THREE.Mesh(new THREE.BoxGeometry(0.225, 0.025, 0.014), blouseMat);
    collarStripe.position.set(0, 0.37, 0.11);
    collarStripe.rotation.x = 0.28;
    torso.add(collarStripe);

    const tieKnot = reg(new THREE.Mesh(new THREE.SphereGeometry(0.025, 10, 8), ribbonMat));
    tieKnot.position.set(0, 0.33, -0.118);
    torso.add(tieKnot);

    const tieLeft = reg(new THREE.Mesh(new THREE.ConeGeometry(0.026, 0.09, 8), ribbonMat));
    tieLeft.position.set(-0.025, 0.285, -0.122);
    tieLeft.rotation.z = -0.35;
    tieLeft.rotation.x = -0.15;
    torso.add(tieLeft);

    const tieRight = reg(new THREE.Mesh(new THREE.ConeGeometry(0.026, 0.09, 8), ribbonMat));
    tieRight.position.set(0.025, 0.285, -0.122);
    tieRight.rotation.z = 0.35;
    tieRight.rotation.x = -0.15;
    torso.add(tieRight);

    // Navy pleated sailor skirt + crisp white hem stripe
    const skirt = new THREE.Group();
    skirt.position.y = 0.03;
    hips.add(skirt);

    const skirtGeo = new THREE.CylinderGeometry(0.115, 0.255, 0.28, 28, 3, true);
    const sPos = skirtGeo.attributes.position;
    for (let i = 0; i < sPos.count; i++) {
      const sx = sPos.getX(i);
      const sy = sPos.getY(i);
      const sz = sPos.getZ(i);
      const ang = Math.atan2(sz, sx);
      const pleat = Math.sin(ang * 14.0) * 0.011 * (0.14 - sy) * 3.5;
      const r = Math.hypot(sx, sz);
      if (r > 1e-4) {
        sPos.setX(i, sx + (sx / r) * pleat);
        sPos.setZ(i, sz + (sz / r) * pleat);
      }
    }
    skirtGeo.computeVertexNormals();
    const skirtMesh = reg(new THREE.Mesh(skirtGeo, navyMat));
    skirtMesh.position.y = -0.14;
    skirt.add(skirtMesh);

    const skirtStripe = new THREE.Mesh(
      new THREE.CylinderGeometry(0.242, 0.252, 0.022, 28, 1, true),
      blouseMat
    );
    skirtStripe.position.y = -0.258;
    skirt.add(skirtStripe);

    // Neck & Sculpted Head
    const neck = reg(new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.046, 0.09, 12), skinMat));
    neck.position.y = 0.43;
    torso.add(neck);

    const headPivot = new THREE.Group();
    headPivot.position.y = 0.46;
    torso.add(headPivot);

    const headCenterY = 0.165;
    const headCore = reg(new THREE.Mesh(new THREE.SphereGeometry(0.142, 24, 18), skinMat));
    headCore.position.y = headCenterY;
    headCore.scale.set(0.98, 1.04, 0.94);
    headPivot.add(headCore);

    // Front UV face patch oriented directly toward -Z
    const faceGeo = new THREE.SphereGeometry(
      0.1435,
      24,
      18,
      Math.PI * 0.26,
      Math.PI * 0.48,
      Math.PI * 0.20,
      Math.PI * 0.62
    );
    const faceMesh = new THREE.Mesh(faceGeo, faceMat);
    faceMesh.position.y = headCenterY;
    faceMesh.scale.set(0.98, 1.04, 0.94);
    faceMesh.rotation.y = Math.PI;
    headPivot.add(faceMesh);

    // Hair crown + back hair cap
    const hairCrown = reg(
      new THREE.Mesh(new THREE.SphereGeometry(0.153, 24, 18, 0, Math.PI * 2, 0, Math.PI * 0.62), hairMat)
    );
    hairCrown.position.set(0, headCenterY + 0.012, 0.008);
    hairCrown.scale.set(1.01, 1.05, 1.02);
    headPivot.add(hairCrown);

    const hairBack = reg(
      new THREE.Mesh(
        new THREE.SphereGeometry(0.154, 22, 16, -Math.PI * 0.15, Math.PI * 1.3, 0.25, Math.PI * 0.8),
        hairMat
      )
    );
    hairBack.position.set(0, headCenterY + 0.005, 0.012);
    headPivot.add(hairBack);

    // Sculpted front bangs framing forehead above eyes
    const bangOffsets = [
      [-0.085, 0.215, -0.128, 0.22, 0.18],
      [-0.042, 0.225, -0.140, 0.08, 0.12],
      [0.0, 0.228, -0.144, 0.0, 0.10],
      [0.042, 0.225, -0.140, -0.08, 0.12],
      [0.085, 0.215, -0.128, -0.22, 0.18],
    ];
    bangOffsets.forEach(([bx, by, bz, rz, rx]) => {
      const bang = reg(new THREE.Mesh(new THREE.ConeGeometry(0.036, 0.115, 8), hairMat));
      bang.position.set(bx, by, bz);
      bang.rotation.z = Math.PI + rz;
      bang.rotation.x = rx;
      bang.scale.set(1.0, 1.0, 0.55);
      headPivot.add(bang);
    });

    // Cute side cheek locks
    const cheekLocks = [];
    [-1, 1].forEach((side) => {
      const lockPivot = new THREE.Group();
      lockPivot.position.set(side * 0.132, headCenterY + 0.02, -0.045);
      const lockMesh = reg(new THREE.Mesh(new THREE.ConeGeometry(0.028, 0.21, 8), hairMat));
      lockMesh.position.y = -0.10;
      lockMesh.rotation.z = Math.PI + side * 0.08;
      lockMesh.scale.set(0.95, 1.0, 0.65);
      lockPivot.add(lockMesh);
      headPivot.add(lockPivot);
      cheekLocks.push(lockPivot);
    });

    // Flowing Twin-Tails (3-segment articulated LatheGeometry chains + cyan bows)
    function createTailLatheSegment(length, rTop, rBot) {
      const pts = [];
      const steps = 7;
      for (let i = 0; i <= steps; i++) {
        const t = i / steps;
        const r = rTop * (1 - t) + rBot * t + Math.sin(t * Math.PI) * 0.022;
        pts.push(new THREE.Vector2(Math.max(r, 0.004), -t * length));
      }
      return new THREE.LatheGeometry(pts, 12);
    }

    const upperTailGeo = createTailLatheSegment(0.28, 0.042, 0.056);
    const midTailGeo = createTailLatheSegment(0.27, 0.052, 0.038);
    const tipTailGeo = createTailLatheSegment(0.24, 0.036, 0.005);

    function buildTwinTailSide(side) {
      // Sky-cyan hair ribbon bow at attachment point
      const anchor = new THREE.Group();
      anchor.position.set(side * 0.142, headCenterY + 0.085, 0.035);
      headPivot.add(anchor);

      const bowBand = reg(new THREE.Mesh(new THREE.TorusGeometry(0.036, 0.012, 8, 16), ribbonMat));
      bowBand.rotation.y = side * 0.55;
      anchor.add(bowBand);

      const earL = reg(new THREE.Mesh(new THREE.ConeGeometry(0.025, 0.055, 8), ribbonMat));
      earL.position.set(side * 0.02, 0.025, -0.02);
      earL.rotation.z = side * -1.1;
      anchor.add(earL);

      const earR = reg(new THREE.Mesh(new THREE.ConeGeometry(0.025, 0.055, 8), ribbonMat));
      earR.position.set(side * 0.02, 0.025, 0.02);
      earR.rotation.z = side * -1.1;
      anchor.add(earR);

      // Segment 1 (upper)
      const seg1 = new THREE.Group();
      seg1.rotation.z = side * 0.34;
      seg1.rotation.x = 0.14;
      const m1 = reg(new THREE.Mesh(upperTailGeo, hairMat));
      seg1.add(m1);
      anchor.add(seg1);

      // Segment 2 (mid)
      const seg2 = new THREE.Group();
      seg2.position.y = -0.265;
      seg2.rotation.z = side * -0.14;
      const m2 = reg(new THREE.Mesh(midTailGeo, hairMat));
      seg2.add(m2);
      seg1.add(seg2);

      // Segment 3 (tapered tip)
      const seg3 = new THREE.Group();
      seg3.position.y = -0.255;
      seg3.rotation.z = side * -0.10;
      const m3 = reg(new THREE.Mesh(tipTailGeo, hairTipMat));
      seg3.add(m3);
      seg2.add(seg3);

      return { seg1, seg2, seg3 };
    }

    const leftTail = buildTwinTailSide(-1);
    const rightTail = buildTwinTailSide(1);

    // Articulated Arms
    function buildArm(side) {
      const shoulder = new THREE.Group();
      shoulder.position.set(side * 0.158, 0.37, 0.0);
      torso.add(shoulder);

      const sleeve = reg(new THREE.Mesh(new THREE.SphereGeometry(0.048, 12, 10), blouseMat));
      sleeve.scale.set(0.95, 1.15, 0.95);
      shoulder.add(sleeve);

      const upperArm = reg(new THREE.Mesh(new THREE.CylinderGeometry(0.033, 0.029, 0.21, 10), skinMat));
      upperArm.position.y = -0.115;
      shoulder.add(upperArm);

      const elbow = new THREE.Group();
      elbow.position.y = -0.22;
      shoulder.add(elbow);

      const foreArm = reg(new THREE.Mesh(new THREE.CylinderGeometry(0.028, 0.023, 0.20, 10), skinMat));
      foreArm.position.y = -0.10;
      elbow.add(foreArm);

      const hand = reg(new THREE.Mesh(new THREE.SphereGeometry(0.028, 10, 8), skinMat));
      hand.position.y = -0.21;
      elbow.add(hand);

      return { shoulder, elbow };
    }

    const leftArm = buildArm(-1);
    const rightArm = buildArm(1);

    // Articulated Legs + Knee-high White Socks + Mary-Jane Loafers
    function buildLeg(side) {
      const hip = new THREE.Group();
      hip.position.set(side * 0.072, 0.0, 0.0);
      hips.add(hip);

      const thigh = reg(new THREE.Mesh(new THREE.CylinderGeometry(0.053, 0.044, 0.35, 12), skinMat));
      thigh.position.y = -0.175;
      hip.add(thigh);

      const knee = new THREE.Group();
      knee.position.y = -0.35;
      hip.add(knee);

      const kneeJoint = reg(new THREE.Mesh(new THREE.SphereGeometry(0.044, 12, 10), skinMat));
      knee.add(kneeJoint);

      const sockTop = reg(new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.045, 0.02, 12), ribbonMat));
      sockTop.position.y = -0.05;
      knee.add(sockTop);

      const shin = reg(new THREE.Mesh(new THREE.CylinderGeometry(0.043, 0.032, 0.29, 12), sockMat));
      shin.position.y = -0.20;
      knee.add(shin);

      const shoe = reg(new THREE.Mesh(new THREE.BoxGeometry(0.082, 0.068, 0.165), shoeMat));
      shoe.position.set(0, -0.39, -0.03);
      knee.add(shoe);

      const toe = reg(new THREE.Mesh(new THREE.SphereGeometry(0.041, 10, 8), shoeMat));
      toe.position.set(0, -0.394, -0.105);
      toe.scale.set(1.0, 0.8, 1.0);
      knee.add(toe);

      return { hip, knee };
    }

    const leftLeg = buildLeg(-1);
    const rightLeg = buildLeg(1);

    const hostScene = targetScene || (WT.three && WT.three.scene);
    if (hostScene) {
      hostScene.add(root);
    }

    return {
      root,
      hips,
      torso,
      skirt,
      headPivot,
      faceMesh,
      faceOpenTex,
      faceBlinkTex,
      leftArm,
      rightArm,
      leftLeg,
      rightLeg,
      leftTail,
      rightTail,
      cheekLocks,
      shadowMeshes,
      blinkTimer: 2.8,
      blinkDur: 0,
      walkPhase: 0,
      tailPitch: 0.14,
      tailPitchVel: 0,
      tailRoll: 0,
      tailRollVel: 0,
      prevAvatarYaw: 0,
    };
  }

  function updateAvatar(dt, timeSec) {
    const avatar = WT.state.avatar;
    const player = WT.state.player;
    const clamp = WT.util.clamp;
    const angleLerp = WT.util.angleLerp;

    avatar.root.position.set(player.pos.x, player.pos.y - WT.CONST.EYE_HEIGHT, player.pos.z);

    // Periodic natural eye blinking
    if (avatar.blinkDur > 0) {
      avatar.blinkDur -= dt;
      if (avatar.blinkDur <= 0) {
        avatar.faceMesh.material.map = avatar.faceOpenTex;
        avatar.faceMesh.material.needsUpdate = true;
      }
    } else {
      avatar.blinkTimer -= dt;
      if (avatar.blinkTimer <= 0) {
        avatar.blinkTimer = 2.6 + Math.random() * 2.6;
        avatar.blinkDur = 0.13;
        avatar.faceMesh.material.map = avatar.faceBlinkTex;
        avatar.faceMesh.material.needsUpdate = true;
      }
    }

    if (!player.thirdPerson) {
      avatar.root.visible = false;
      avatar.prevAvatarYaw = player.avatarYaw;
      return;
    }
    avatar.root.visible = true;

    // Turn smoothly toward movement direction when walking/flying
    const speed = player.lastHorizSpeed;
    if (speed > 0.12) {
      const targetYaw = Math.atan2(-player.lastMoveX, -player.lastMoveZ);
      player.avatarYaw = angleLerp(player.avatarYaw, targetYaw, 1 - Math.exp(-12.0 * dt));
    } else {
      // Gentle idle follow if camera orbits past 70 deg
      let yawDiff = ((player.yaw - player.avatarYaw + Math.PI) % (Math.PI * 2)) - Math.PI;
      if (yawDiff < -Math.PI) yawDiff += Math.PI * 2;
      if (Math.abs(yawDiff) > 1.2) {
        player.avatarYaw = angleLerp(player.avatarYaw, player.yaw, 1 - Math.exp(-3.5 * dt));
      }
    }
    avatar.root.rotation.y = player.avatarYaw;

    let yawDelta = ((player.avatarYaw - avatar.prevAvatarYaw + Math.PI) % (Math.PI * 2)) - Math.PI;
    if (yawDelta < -Math.PI) yawDelta += Math.PI * 2;
    avatar.prevAvatarYaw = player.avatarYaw;
    const yawVel = dt > 1e-4 ? clamp(yawDelta / dt, -8, 8) : 0;

    const moveFactor = clamp(speed / 5.5, 0, 1.35);
    const isSprint = speed > player.speed * 1.35;
    const strideFreq = isSprint ? 13.5 : 8.8;
    if (moveFactor > 0.04) {
      avatar.walkPhase += dt * strideFreq * (0.45 + 0.65 * Math.min(moveFactor, 1.15));
    }

    const swing = Math.sin(avatar.walkPhase);
    const bounce = Math.abs(Math.cos(avatar.walkPhase));
    const idleBreath = Math.sin(timeSec * 2.4);

    let targetHipY = 0.78;
    let torsoPitch = 0;
    let skirtPitch = 0;
    let lHipX = 0;
    let rHipX = 0;
    let lKneeX = 0;
    let rKneeX = 0;
    let lArmX = 0;
    let rArmX = 0;
    let lElbowX = 0.12;
    let rElbowX = 0.12;
    let lArmZ = -0.11;
    let rArmZ = 0.11;

    if (player.flyMode) {
      // Graceful hovering flight pose
      targetHipY = 0.78 + Math.sin(timeSec * 3.2) * 0.04;
      torsoPitch = -0.18 - clamp(moveFactor * 0.25, 0, 0.32);
      lHipX = 0.22 + Math.sin(timeSec * 2.6) * 0.08;
      rHipX = 0.08 + Math.cos(timeSec * 2.6) * 0.08;
      lKneeX = -0.52;
      rKneeX = -0.28;
      lArmX = 0.35;
      rArmX = 0.35;
      lArmZ = -0.45 - Math.sin(timeSec * 3.2) * 0.06;
      rArmZ = 0.45 + Math.sin(timeSec * 3.2) * 0.06;
      lElbowX = 0.35;
      rElbowX = 0.35;
      skirtPitch = -0.16;
    } else if (!player.isGrounded) {
      // Mid-air jump pose
      torsoPitch = -0.08;
      lHipX = 0.48;
      rHipX = -0.25;
      lKneeX = -0.78;
      rKneeX = -0.42;
      lArmX = 0.75;
      rArmX = 0.55;
      lArmZ = -0.52;
      rArmZ = 0.52;
      lElbowX = 0.45;
      rElbowX = 0.45;
      skirtPitch = -0.18;
    } else if (moveFactor > 0.04) {
      // Energetic anime walk / sprint stride
      const legAmp = (isSprint ? 0.76 : 0.52) * Math.min(moveFactor, 1.15);
      const armAmp = (isSprint ? 0.85 : 0.55) * Math.min(moveFactor, 1.15);
      targetHipY = 0.78 + (bounce - 0.5) * (isSprint ? 0.065 : 0.036) * Math.min(moveFactor, 1.1);
      torsoPitch = -(isSprint ? 0.22 : 0.08) * Math.min(moveFactor, 1.1);
      lHipX = swing * legAmp;
      rHipX = -swing * legAmp;
      lKneeX = -Math.max(0, -swing) * (isSprint ? 1.15 : 0.72) * Math.min(moveFactor, 1.1) - 0.06;
      rKneeX = -Math.max(0, swing) * (isSprint ? 1.15 : 0.72) * Math.min(moveFactor, 1.1) - 0.06;
      lArmX = -swing * armAmp;
      rArmX = swing * armAmp;
      lElbowX = (isSprint ? 0.95 : 0.35) + Math.max(0, -swing) * 0.35;
      rElbowX = (isSprint ? 0.95 : 0.35) + Math.max(0, swing) * 0.35;
      lArmZ = -0.14;
      rArmZ = 0.14;
      skirtPitch = (isSprint ? -0.14 : -0.06) * Math.min(moveFactor, 1.0);
    } else {
      // Cute breathing idle pose
      targetHipY = 0.78 + idleBreath * 0.008;
      torsoPitch = idleBreath * 0.015;
      lArmZ = -0.10 - idleBreath * 0.015;
      rArmZ = 0.10 + idleBreath * 0.015;
    }

    const blend = 1 - Math.exp(-15.0 * dt);
    avatar.hips.position.y += (targetHipY - avatar.hips.position.y) * blend;
    avatar.torso.rotation.x += (torsoPitch - avatar.torso.rotation.x) * blend;
    avatar.skirt.rotation.x += (skirtPitch - avatar.skirt.rotation.x) * blend;
    avatar.skirt.rotation.z =
      moveFactor > 0.04 ? Math.cos(avatar.walkPhase) * 0.045 * Math.min(moveFactor, 1.0) : 0;

    // Head tracks gentle pitch & slight look-at tilt
    avatar.headPivot.rotation.x += (clamp(player.pitch * 0.35, -0.35, 0.35) - avatar.headPivot.rotation.x) * blend;
    avatar.headPivot.rotation.y += (clamp(yawDelta * 0.4, -0.25, 0.25) - avatar.headPivot.rotation.y) * blend;

    avatar.leftLeg.hip.rotation.x += (lHipX - avatar.leftLeg.hip.rotation.x) * blend;
    avatar.rightLeg.hip.rotation.x += (rHipX - avatar.rightLeg.hip.rotation.x) * blend;
    avatar.leftLeg.knee.rotation.x += (lKneeX - avatar.leftLeg.knee.rotation.x) * blend;
    avatar.rightLeg.knee.rotation.x += (rKneeX - avatar.rightLeg.knee.rotation.x) * blend;

    avatar.leftArm.shoulder.rotation.x += (lArmX - avatar.leftArm.shoulder.rotation.x) * blend;
    avatar.rightArm.shoulder.rotation.x += (rArmX - avatar.rightArm.shoulder.rotation.x) * blend;
    avatar.leftArm.shoulder.rotation.z += (lArmZ - avatar.leftArm.shoulder.rotation.z) * blend;
    avatar.rightArm.shoulder.rotation.z += (rArmZ - avatar.rightArm.shoulder.rotation.z) * blend;
    avatar.leftArm.elbow.rotation.x += (lElbowX - avatar.leftArm.elbow.rotation.x) * blend;
    avatar.rightArm.elbow.rotation.x += (rElbowX - avatar.rightArm.elbow.rotation.x) * blend;

    // Secondary damped spring physics for her iconic flowing twin-tails
    const windWave = Math.sin(timeSec * 3.1) * 0.055 + Math.sin(timeSec * 5.7) * 0.025;
    const strideWhip = moveFactor > 0.04 ? bounce * 0.14 * Math.min(moveFactor, 1.2) : 0;
    const targetTailPitch = clamp(
      0.15 + moveFactor * 0.52 - clamp(player.velY, -9, 9) * 0.055 + strideWhip + windWave,
      -0.25,
      1.15
    );
    const targetTailRoll = clamp(-yawVel * 0.085, -0.45, 0.45);

    const springK = 52.0;
    const dampC = 9.2;
    avatar.tailPitchVel += ((targetTailPitch - avatar.tailPitch) * springK - avatar.tailPitchVel * dampC) * dt;
    avatar.tailPitch += avatar.tailPitchVel * dt;
    avatar.tailRollVel += ((targetTailRoll - avatar.tailRoll) * springK - avatar.tailRollVel * dampC) * dt;
    avatar.tailRoll += avatar.tailRollVel * dt;

    const sideSwayL = Math.sin(timeSec * 2.9 + 0.4) * 0.045;
    const sideSwayR = Math.sin(timeSec * 2.9 + 1.9) * 0.045;

    // Segment 1 -> 2 -> 3 cascading whip delay
    avatar.leftTail.seg1.rotation.x = avatar.tailPitch;
    avatar.leftTail.seg1.rotation.z = -0.34 - avatar.tailRoll - sideSwayL - moveFactor * 0.12;
    avatar.leftTail.seg2.rotation.x = avatar.tailPitch * 0.48 + Math.sin(timeSec * 4.4) * (0.04 + moveFactor * 0.09);
    avatar.leftTail.seg2.rotation.z = 0.14 - avatar.tailRoll * 0.55;
    avatar.leftTail.seg3.rotation.x = avatar.tailPitch * 0.35 + Math.cos(timeSec * 5.2) * (0.05 + moveFactor * 0.11);
    avatar.leftTail.seg3.rotation.z = 0.12 - avatar.tailRoll * 0.35;

    avatar.rightTail.seg1.rotation.x = avatar.tailPitch;
    avatar.rightTail.seg1.rotation.z = 0.34 - avatar.tailRoll + sideSwayR + moveFactor * 0.12;
    avatar.rightTail.seg2.rotation.x = avatar.tailPitch * 0.48 + Math.sin(timeSec * 4.4 + 0.7) * (0.04 + moveFactor * 0.09);
    avatar.rightTail.seg2.rotation.z = -0.14 - avatar.tailRoll * 0.55;
    avatar.rightTail.seg3.rotation.x = avatar.tailPitch * 0.35 + Math.cos(timeSec * 5.2 + 0.9) * (0.05 + moveFactor * 0.11);
    avatar.rightTail.seg3.rotation.z = -0.12 - avatar.tailRoll * 0.35;

    // Soft cheek lock breeze flutter
    avatar.cheekLocks[0].rotation.x = 0.06 + moveFactor * 0.18 + Math.sin(timeSec * 3.5) * 0.03;
    avatar.cheekLocks[1].rotation.x = 0.06 + moveFactor * 0.18 + Math.cos(timeSec * 3.5) * 0.03;
  }

  WT.createAnimeFaceTexture = createAnimeFaceTexture;
  WT.createTwinTailAnimeAvatar = createTwinTailAnimeAvatar;
  WT.updateAvatar = updateAvatar;
})(window.__STRUCTAI_WT__ = window.__STRUCTAI_WT__ || {});
