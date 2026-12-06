/* Ramen Showtime Studio — Prompt Director, 3D Previz Viewport & Asset Library UI (Phases 3-8).
 *
 * Classic script, zero build, zero CDN dependencies. Safe to load under Node.
 * Accessibility: never relies on red-vs-green hue alone; uses explicit text
 * labels and border styles.
 */

(function () {
  'use strict';

  if (typeof document === 'undefined' || typeof window === 'undefined') {
    return;
  }

  var state = {
    libraries: null,
    storyboard: null,
    activeShot: null,
    activePreview: null,
    previewFrame: 0,
    previewPlaying: false,
    previewRaf: 0,
    orbitYaw: 0,
    orbitPitch: 0,
    dragging: false,
    dragX: 0,
    dragY: 0
  };

  function $(id) {
    return document.getElementById(id);
  }

  function apiFetch(path, options) {
    return fetch(path, options || {}).then(function (res) {
      return res.json().then(function (body) {
        if (!res.ok) {
          throw new Error((body && body.detail) || ('HTTP ' + res.status));
        }
        return body;
      });
    });
  }

  function setStatus(msg) {
    var b = window.RamenAppBridge;
    if (b && b.setNotice) { b.setNotice(msg); }
    var el = $('director-status');
    if (el) { el.textContent = msg; }
  }

  /* ---- Tab switcher ---- */

  function switchTab(tabId) {
    var btns = document.querySelectorAll('.studio-tab-btn');
    btns.forEach(function (btn) {
      var active = btn.getAttribute('data-tab') === tabId;
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    var panes = document.querySelectorAll('.studio-tab-pane');
    panes.forEach(function (pane) {
      pane.hidden = pane.getAttribute('data-pane') !== tabId;
    });
    if (tabId === 'previz' && state.activePreview) {
      drawPreviewFrame(state.previewFrame);
    }
  }

  /* ---- Libraries ---- */

  function populateLibraries(lib) {
    state.libraries = lib;

    var tplSel = $('director-template');
    if (tplSel && Array.isArray(lib.prompt_templates)) {
      tplSel.innerHTML = '<option value="">-- Pick a cutscene prompt template --</option>';
      lib.prompt_templates.forEach(function (t) {
        var opt = document.createElement('option');
        opt.value = t.id;
        opt.textContent = t.title;
        tplSel.appendChild(opt);
      });
    }

    var gradeSel = $('render-grade');
    if (gradeSel && Array.isArray(lib.color_grades)) {
      gradeSel.innerHTML = '';
      lib.color_grades.forEach(function (g) {
        var opt = document.createElement('option');
        opt.value = g.id;
        opt.textContent = g.label;
        gradeSel.appendChild(opt);
      });
    }

    var rbSel = $('director-rulebook');
    if (rbSel && Array.isArray(lib.rulebooks)) {
      rbSel.innerHTML = '';
      lib.rulebooks.forEach(function (rb) {
        var opt = document.createElement('option');
        opt.value = rb.id;
        opt.textContent = rb.name;
        rbSel.appendChild(opt);
      });
    }

    var ladderSel = $('director-ladder');
    if (ladderSel && Array.isArray(lib.quality_ladders)) {
      ladderSel.innerHTML = '';
      lib.quality_ladders.forEach(function (l) {
        var opt = document.createElement('option');
        opt.value = l.id;
        opt.textContent = l.label;
        ladderSel.appendChild(opt);
      });
    }

    var matList = $('library-materials-list');
    if (matList && lib.materials) {
      matList.innerHTML = '';
      Object.keys(lib.materials).forEach(function (name) {
        var m = lib.materials[name];
        var li = document.createElement('li');
        li.textContent = name + ' [' + (m.type || 'legacy') + ']';
        matList.appendChild(li);
      });
    }

    var rigList = $('library-rigs-list');
    if (rigList && Array.isArray(lib.lighting_rigs)) {
      rigList.innerHTML = '';
      lib.lighting_rigs.forEach(function (r) {
        var li = document.createElement('li');
        li.textContent = r.name + ' — ' + r.mood;
        rigList.appendChild(li);
      });
    }

    var heroList = $('library-hero-list');
    if (heroList && Array.isArray(lib.hero_assets)) {
      heroList.innerHTML = '';
      lib.hero_assets.forEach(function (h) {
        var li = document.createElement('li');
        li.textContent = h.label;
        heroList.appendChild(li);
      });
    }

    var sfxList = $('library-sfx-list');
    if (sfxList && Array.isArray(lib.audio_library)) {
      sfxList.innerHTML = '';
      lib.audio_library.forEach(function (a) {
        var li = document.createElement('li');
        li.textContent = a.file_name + ' | ' + a.license;
        sfxList.appendChild(li);
      });
    }
  }

  /* ---- Storyboard UI ---- */

  function renderBudgetSummary() {
    var out = $('director-budget');
    if (!out || !state.storyboard || !state.storyboard.budgets) { return; }
    var ladderId = $('director-ladder') ? $('director-ladder').value : 'previz_3d_fast';
    var b = state.storyboard.budgets[ladderId];
    if (!b) { return; }
    var eta = b.est_hours_3090ti >= 1.0
      ? (b.est_hours_3090ti + ' hrs')
      : (b.est_minutes_3090ti >= 1.0 ? (b.est_minutes_3090ti + ' min') : (b.est_seconds_3090ti + ' sec'));
    out.textContent = 'BUDGET: ' + b.total_frames + ' frames | Est. RTX 3090 Ti: ~' + eta;
  }

  function renderStoryboard() {
    var container = $('storyboard-shots');
    var rulesEl = $('storyboard-rules');
    if (!container || !state.storyboard) { return; }

    if (rulesEl) {
      rulesEl.textContent = 'ACTIVE RULES (' + state.storyboard.rulebook_name + '): ' +
        (state.storyboard.constraints || []).join(' • ');
    }
    renderBudgetSummary();

    container.innerHTML = '';
    var camOpts = (state.libraries && state.libraries.camera_presets) || [];
    var rigOpts = (state.libraries && state.libraries.lighting_rigs) || [];

    (state.storyboard.shots || []).forEach(function (shot, idx) {
      var card = document.createElement('div');
      card.className = 'shot-card';

      var head = document.createElement('div');
      head.className = 'shot-card-head';
      head.textContent = 'SHOT ' + (idx + 1) + ' (' + shot.duration + 's @ ' + shot.fps + 'fps)';
      card.appendChild(head);

      var beatInput = document.createElement('input');
      beatInput.type = 'text';
      beatInput.className = 'shot-beat-input';
      beatInput.value = shot.beat;
      beatInput.addEventListener('change', function () {
        shot.beat = beatInput.value;
        shot.name = 'Shot ' + (idx + 1) + ': ' + shot.beat.slice(0, 42);
      });
      card.appendChild(beatInput);

      var row = document.createElement('div');
      row.className = 'shot-controls-row';

      var camSel = document.createElement('select');
      camOpts.forEach(function (c) {
        var o = document.createElement('option');
        o.value = c.id;
        o.textContent = 'Cam: ' + c.label;
        if (c.id === shot.camera_preset) { o.selected = true; }
        camSel.appendChild(o);
      });
      camSel.addEventListener('change', function () { shot.camera_preset = camSel.value; });
      row.appendChild(camSel);

      var rigSel = document.createElement('select');
      rigOpts.forEach(function (r) {
        var o = document.createElement('option');
        o.value = r.id;
        o.textContent = 'Light: ' + r.name;
        if (r.id === shot.lighting_rig) { o.selected = true; }
        rigSel.appendChild(o);
      });
      rigSel.addEventListener('change', function () { shot.lighting_rig = rigSel.value; });
      row.appendChild(rigSel);

      var durIn = document.createElement('input');
      durIn.type = 'number';
      durIn.min = '1';
      durIn.max = '30';
      durIn.step = '0.5';
      durIn.value = String(shot.duration);
      durIn.title = 'Shot duration (seconds)';
      durIn.addEventListener('change', function () {
        shot.duration = Math.max(1, parseFloat(durIn.value) || 3);
      });
      row.appendChild(durIn);

      var heroOpts = (state.libraries && state.libraries.hero_assets) || [];
      if (heroOpts.length) {
        var heroSel = document.createElement('select');
        heroOpts.forEach(function (h) {
          var o = document.createElement('option');
          o.value = h.id;
          o.textContent = 'Hero: ' + h.label;
          if (h.id === (shot.hero_asset || 'procedural_hero')) { o.selected = true; }
          heroSel.appendChild(o);
        });
        heroSel.addEventListener('change', function () { shot.hero_asset = heroSel.value; });
        row.appendChild(heroSel);
      }

      var matNames = Object.keys((state.libraries && state.libraries.materials) || {});
      var customMats = Object.keys((state.libraries && state.libraries.custom_materials) || {});
      var allMats = customMats.concat(matNames);
      if (allMats.length) {
        var matSel = document.createElement('select');
        var defOpt = document.createElement('option');
        defOpt.value = '';
        defOpt.textContent = 'Hero Mat: Auto';
        matSel.appendChild(defOpt);
        allMats.forEach(function (mn) {
          var o = document.createElement('option');
          o.value = mn;
          o.textContent = 'Mat: ' + mn;
          if (shot.hero_material === mn) { o.selected = true; }
          matSel.appendChild(o);
        });
        matSel.addEventListener('change', function () { shot.hero_material = matSel.value || null; });
        row.appendChild(matSel);
      }

      var btnUp = document.createElement('button');
      btnUp.type = 'button';
      btnUp.textContent = 'Up';
      btnUp.disabled = idx === 0;
      btnUp.addEventListener('click', function () {
        var arr = state.storyboard.shots;
        var tmp = arr[idx - 1]; arr[idx - 1] = arr[idx]; arr[idx] = tmp;
        renderStoryboard();
      });
      row.appendChild(btnUp);

      var btnDown = document.createElement('button');
      btnDown.type = 'button';
      btnDown.textContent = 'Down';
      btnDown.disabled = idx === state.storyboard.shots.length - 1;
      btnDown.addEventListener('click', function () {
        var arr = state.storyboard.shots;
        var tmp = arr[idx + 1]; arr[idx + 1] = arr[idx]; arr[idx] = tmp;
        renderStoryboard();
      });
      row.appendChild(btnDown);

      var btnDup = document.createElement('button');
      btnDup.type = 'button';
      btnDup.textContent = 'Dup';
      btnDup.addEventListener('click', function () {
        var copy = JSON.parse(JSON.stringify(shot));
        copy.id = 'shot-dup-' + Date.now().toString(36);
        state.storyboard.shots.splice(idx + 1, 0, copy);
        renderStoryboard();
      });
      row.appendChild(btnDup);

      var btnDel = document.createElement('button');
      btnDel.type = 'button';
      btnDel.textContent = 'Del';
      btnDel.disabled = state.storyboard.shots.length <= 1;
      btnDel.addEventListener('click', function () {
        state.storyboard.shots.splice(idx, 1);
        renderStoryboard();
      });
      row.appendChild(btnDel);

      var btnPrev = document.createElement('button');
      btnPrev.type = 'button';
      btnPrev.textContent = 'Compile & 3D Previz';
      btnPrev.addEventListener('click', function () { compileAndPreviewShot(shot); });
      row.appendChild(btnPrev);

      card.appendChild(row);

      var tags = document.createElement('div');
      tags.className = 'shot-meta';
      tags.textContent = 'FX: ' + (shot.fx_layers || []).join(', ') +
        ' | SFX: ' + ((shot.sfx_cues && shot.sfx_cues.length) ? shot.sfx_cues.join(', ') : 'none');
      card.appendChild(tags);

      container.appendChild(card);
    });

    ['btn-render-storyboard', 'btn-save-storyboard', 'btn-export-3090ti-bundle', 'btn-add-shot'].forEach(function (id) {
      var b = $(id);
      if (b) { b.disabled = false; }
    });
  }

  function handleGenerateStoryboard() {
    var promptEl = $('director-prompt');
    var prompt = promptEl ? promptEl.value.trim() : '';
    if (prompt.length < 3) {
      setStatus('Enter a scene prompt first.');
      return;
    }
    var rb = $('director-rulebook') ? $('director-rulebook').value : 'ramen_cutscene';
    var fps = parseInt(($('director-fps') && $('director-fps').value) || '24', 10);
    var dur = parseFloat(($('director-duration') && $('director-duration').value) || '9');

    setStatus('Generating storyboard & PBRT shot plan...');
    apiFetch('/api/director/storyboard', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ prompt: prompt, rulebook: rb, fps: fps, total_duration: dur })
    })
      .then(function (res) {
        state.storyboard = res.storyboard;
        renderStoryboard();
        setStatus('Storyboard ready: ' + state.storyboard.shots.length + ' shots planned.');
      })
      .catch(function (err) {
        setStatus('Storyboard generation failed: ' + err.message);
      });
  }

  function compileAndPreviewShot(shot) {
    var ladder = $('director-ladder') ? $('director-ladder').value : 'pbrt_prod_1080p';
    setStatus('Compiling & validating PBRT-v4 sequence for ' + shot.name + '...');
    apiFetch('/api/director/compile-shot', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ shot: shot, ladder: ladder })
    })
      .then(function (res) {
        var comp = res.compiled;
        state.activeShot = shot;
        state.activePreview = comp.preview;
        state.previewFrame = 0;
        var scrubber = $('previz-scrubber');
        if (scrubber) {
          scrubber.max = String(Math.max(1, comp.total_frames - 1));
          scrubber.value = '0';
        }
        var info = $('previz-validation-info');
        if (info) {
          info.textContent = 'PBRT-v4 SCHEMA v2 VALIDATED [PASS] | ' +
            comp.total_frames + ' frames | ' + comp.pbrt_lines_per_frame +
            ' PBRT lines/frame | Est. 3090 Ti: ~' + comp.budget.est_minutes_3090ti + ' min';
        }
        var pbrtPre = $('pbrt-code-preview');
        if (pbrtPre) { pbrtPre.textContent = comp.pbrt_sample || '(No PBRT sample available)'; }
        state.orbitYaw = 0; state.orbitPitch = 0;
        switchTab('previz');
        drawPreviewFrame(0);
        setStatus('Shot compiled & validated against scene_to_pbrt.py.');
      })
      .catch(function (err) {
        setStatus('Shot compile/validation failed: ' + err.message);
      });
  }

  function handleRenderStoryboard() {
    if (!state.storyboard) { return; }
    var ladder = $('director-ladder') ? $('director-ladder').value : 'previz_3d_fast';
    var title = 'Director Cut';
    var promptEl = $('director-prompt');
    if (promptEl && promptEl.value.trim()) {
      title = promptEl.value.trim().slice(0, 36);
    }

    setStatus('Creating project & queuing storyboard render (' + ladder + ')...');
    apiFetch('/api/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: title,
        fps: state.storyboard.fps || 24,
        data: { title: title, fps: state.storyboard.fps || 24, clips: [], markers: [] }
      })
    })
      .then(function (projRes) {
        var pid = projRes.project.id;
        return apiFetch('/api/projects/' + encodeURIComponent(pid) + '/render-storyboard', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            storyboard: state.storyboard,
            ladder: ladder,
            include_sfx: true
          })
        }).then(function (jobRes) {
          return { pid: pid, job: jobRes.job };
        });
      })
      .then(function (ctx) {
        setStatus('Storyboard render queued (' + ctx.job.id + '). Polling until assembled on timeline...');
        pollStoryboardJob(ctx.pid, ctx.job.id);
      })
      .catch(function (err) {
        setStatus('Storyboard render failed: ' + err.message);
      });
  }

  function pollStoryboardJob(projectId, jobId) {
    apiFetch('/api/jobs/' + encodeURIComponent(jobId))
      .then(function (res) {
        var job = res.job;
        if (job.status === 'done') {
          setStatus('Storyboard rendered & assembled! Loading into Timeline...');
          var sel = $('studio-project-select');
          if (sel) {
            var opt = document.createElement('option');
            opt.value = projectId;
            opt.textContent = 'Rendered Storyboard (' + projectId + ')';
            opt.selected = true;
            sel.appendChild(opt);
            sel.dispatchEvent(new Event('change'));
          }
          switchTab('timeline');
        } else if (job.status === 'failed') {
          setStatus('Storyboard render failed: ' + (job.error || 'Unknown error'));
        } else {
          var pct = Math.round((job.progress || 0) * 100);
          setStatus('[' + pct + '%] ' + (job.message || 'Rendering storyboard...'));
          setTimeout(function () { pollStoryboardJob(projectId, jobId); }, 600);
        }
      })
      .catch(function (err) {
        setStatus('Job poll error: ' + err.message);
      });
  }

  /* ---- Interactive HTML5 Canvas 3D Previz Viewport ---- */

  function evalCam(kfs, frame) {
    if (!kfs || !kfs.length) {
      return { position: [0, 1.3, -3.5], lookAt: [0, 0.9, 0], fov: 45 };
    }
    if (frame <= kfs[0].frame) { return kfs[0]; }
    var last = kfs[kfs.length - 1];
    if (frame >= last.frame) { return last; }
    var a = kfs[0], b = last;
    for (var i = 0; i < kfs.length - 1; i++) {
      if (kfs[i].frame <= frame && frame <= kfs[i + 1].frame) {
        a = kfs[i]; b = kfs[i + 1]; break;
      }
    }
    var u = (frame - a.frame) / Math.max(1, b.frame - a.frame);
    var t = u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2;
    return {
      position: [0, 1, 2].map(function (k) { return a.position[k] + (b.position[k] - a.position[k]) * t; }),
      lookAt: [0, 1, 2].map(function (k) { return a.lookAt[k] + (b.lookAt[k] - a.lookAt[k]) * t; }),
      fov: (a.fov || 45) + ((b.fov || 45) - (a.fov || 45)) * t
    };
  }

  function sub3(a, b) { return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]; }
  function cross3(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
  function dot3(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
  function norm3(a) { var m = Math.sqrt(dot3(a, a)) || 1; return [a[0] / m, a[1] / m, a[2] / m]; }

  function drawPreviewFrame(frame) {
    var canvas = $('previz-canvas');
    var p = state.activePreview;
    if (!canvas || !p) { return; }
    var ctx = canvas.getContext('2d');
    var w = canvas.width, h = canvas.height;
    var bg = p.bg_rgb || [14, 14, 18];
    var grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, 'rgb(' + (bg[0] + 18) + ',' + (bg[1] + 16) + ',' + (bg[2] + 24) + ')');
    grad.addColorStop(1, 'rgb(' + bg[0] + ',' + bg[1] + ',' + bg[2] + ')');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);

    var cam = evalCam(p.keyframes, frame);
    if (state.orbitYaw !== 0 || state.orbitPitch !== 0) {
      var rel = sub3(cam.position, cam.lookAt);
      var r = Math.sqrt(dot3(rel, rel)) || 3.0;
      var yaw = Math.atan2(rel[0], rel[2]) + state.orbitYaw;
      var pitch = Math.max(-1.2, Math.min(1.2, Math.asin(Math.max(-1, Math.min(1, rel[1] / r))) + state.orbitPitch));
      cam = {
        position: [
          cam.lookAt[0] + r * Math.cos(pitch) * Math.sin(yaw),
          cam.lookAt[1] + r * Math.sin(pitch),
          cam.lookAt[2] + r * Math.cos(pitch) * Math.cos(yaw)
        ],
        lookAt: cam.lookAt,
        fov: cam.fov
      };
    }
    var fwd = norm3(sub3(cam.lookAt, cam.position));
    var right = norm3(cross3(fwd, [0, 1, 0]));
    var up = cross3(right, fwd);
    var flen = (0.5 * h) / Math.tan(((cam.fov || 45) * Math.PI) / 360);
    var lightDir = norm3([-0.4, 0.8, -0.45]);

    var tris = [];
    (p.meshes || []).forEach(function (m) {
      var pos = m.positions || [];
      var idx = m.indices || [];
      var col = m.color || [180, 180, 180];
      for (var i = 0; i < idx.length; i += 3) {
        var p0 = pos[idx[i]], p1 = pos[idx[i + 1]], p2 = pos[idx[i + 2]];
        if (!p0 || !p1 || !p2) { continue; }
        var n = norm3(cross3(sub3(p1, p0), sub3(p2, p0)));
        var shade = Math.max(0.22, Math.abs(dot3(n, lightDir)));
        var proj = [];
        var zSum = 0;
        var ok = true;
        [p0, p1, p2].forEach(function (v) {
          var rel = sub3(v, cam.position);
          var cz = dot3(rel, fwd);
          if (cz <= 0.15) { ok = false; return; }
          proj.push([w * 0.5 + (dot3(rel, right) / cz) * flen, h * 0.5 - (dot3(rel, up) / cz) * flen]);
          zSum += cz;
        });
        if (ok) {
          tris.push({
            z: zSum / 3,
            pts: proj,
            fill: 'rgb(' + Math.min(255, Math.round(col[0] * shade + 12)) + ',' +
              Math.min(255, Math.round(col[1] * shade + 10)) + ',' +
              Math.min(255, Math.round(col[2] * shade + 14)) + ')'
          });
        }
      }
    });

    tris.sort(function (a, b) { return b.z - a.z; });
    tris.forEach(function (tr) {
      ctx.beginPath();
      ctx.moveTo(tr.pts[0][0], tr.pts[0][1]);
      ctx.lineTo(tr.pts[1][0], tr.pts[1][1]);
      ctx.lineTo(tr.pts[2][0], tr.pts[2][1]);
      ctx.closePath();
      ctx.fillStyle = tr.fill;
      ctx.fill();
      ctx.strokeStyle = 'rgba(255,255,255,0.08)';
      ctx.lineWidth = 0.7;
      ctx.stroke();
    });

    var readout = $('previz-frame-readout');
    if (readout) {
      readout.textContent = 'Frame ' + frame + ' / ' + Math.max(0, (p.total_frames || 1) - 1) +
        ' | FOV ' + Number(cam.fov || 45).toFixed(1) + '°';
    }
  }

  function togglePrevizPlay() {
    if (!state.activePreview) { return; }
    state.previewPlaying = !state.previewPlaying;
    var btn = $('btn-previz-play');
    if (btn) { btn.textContent = state.previewPlaying ? 'Pause Previz' : 'Play 3D Previz'; }
    if (!state.previewPlaying) {
      cancelAnimationFrame(state.previewRaf);
      return;
    }
    var lastTs = performance.now();
    var fps = state.activePreview.fps || 24;
    function tick(now) {
      if (!state.previewPlaying || !state.activePreview) { return; }
      if (now - lastTs >= 1000 / fps) {
        lastTs = now;
        state.previewFrame = (state.previewFrame + 1) % Math.max(1, state.activePreview.total_frames);
        var scrubber = $('previz-scrubber');
        if (scrubber) { scrubber.value = String(state.previewFrame); }
        drawPreviewFrame(state.previewFrame);
      }
      state.previewRaf = requestAnimationFrame(tick);
    }
    state.previewRaf = requestAnimationFrame(tick);
  }


  function applyCameraOverrides() {
    if (!state.activeShot) { return; }
    var fov = parseFloat(($('previz-fov') && $('previz-fov').value) || '42');
    var yOff = parseFloat(($('previz-cam-y') && $('previz-cam-y').value) || '0');
    var zOff = parseFloat(($('previz-cam-z') && $('previz-cam-z').value) || '0');
    state.activeShot.camera_overrides = { fov: fov, y_offset: yOff, z_offset: zOff };
    compileAndPreviewShot(state.activeShot);
  }

  function renderCurrentLookdevFrame() {
    if (!state.activeShot) {
      setStatus('Compile a shot first to run a single-frame Look-Dev render.');
      return;
    }
    var cap = $('lookdev-caption');
    if (cap) { cap.textContent = 'Rendering frame ' + state.previewFrame + '...'; }
    apiFetch('/api/director/render-frame', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ shot: state.activeShot, frame_index: state.previewFrame, spp: 32 })
    })
      .then(function (res) {
        var ld = res.lookdev;
        var img = $('previz-lookdev-img');
        if (img && ld && ld.url) {
          img.src = ld.url + '?t=' + Date.now();
          img.hidden = false;
        }
        if (cap) {
          cap.textContent = 'Frame ' + ld.frame + ' | Backend: ' + ld.backend + ' (' + ld.spp + ' spp)';
        }
        setStatus('Look-Dev frame rendered via ' + ld.backend + '.');
      })
      .catch(function (err) {
        if (cap) { cap.textContent = 'Look-Dev failed: ' + err.message; }
        setStatus('Look-Dev render failed: ' + err.message);
      });
  }

  function handleMeshUpload() {
    var inp = $('mesh-upload-input');
    var out = $('mesh-upload-status');
    if (!inp || !inp.files || !inp.files.length) {
      if (out) { out.textContent = 'Select a .obj or .ply file first.'; }
      return;
    }
    var file = inp.files[0];
    if (out) { out.textContent = 'Uploading & converting ' + file.name + '...'; }
    apiFetch('/api/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: 'Mesh Library', fps: 24, data: { title: 'Mesh Library', fps: 24, clips: [], markers: [] } })
    })
      .then(function (projRes) {
        var fd = new FormData();
        fd.append('file', file, file.name);
        return apiFetch('/api/projects/' + encodeURIComponent(projRes.project.id) + '/import-mesh', {
          method: 'POST',
          body: fd
        });
      })
      .then(function (res) {
        if (out) {
          var tris = res.mesh_info && res.mesh_info.triangles ? (' (' + res.mesh_info.triangles + ' tris)') : '';
          out.textContent = 'Imported PBRT-ready mesh: ' + res.asset.file_name + tris;
        }
      })
      .catch(function (err) {
        if (out) { out.textContent = 'Mesh import failed: ' + err.message; }
      });
  }


  function refreshTelemetry() {
    apiFetch('/api/telemetry')
      .then(function (res) {
        var t = res.telemetry;
        var el = $('badge-telemetry');
        if (!el || !t) { return; }
        if (t.gpu && t.gpu.available) {
          el.textContent = 'GPU: ' + Math.round(t.gpu.utilization_pct || 0) + '% | ' +
            Math.round(t.gpu.vram_used_mb || 0) + '/' + Math.round(t.gpu.vram_total_mb || 0) + 'MB | ' +
            Math.round(t.gpu.temp_c || 0) + 'C | DISK: ' + t.disk_free_gb + 'GB';
          el.className = 'studio-badge badge-ready';
        } else {
          el.textContent = 'CPU: ' + t.cpu_count + 'c | DISK FREE: ' + t.disk_free_gb + ' GB';
          el.className = 'studio-badge badge-neutral';
        }
      })
      .catch(function () {});
  }

  function runHardwareBenchmark() {
    setStatus('Running 1-frame Cornell hardware benchmark...');
    apiFetch('/api/telemetry/benchmark', { method: 'POST' })
      .then(function (res) {
        var b = res.benchmark;
        setStatus('Benchmark (' + b.device + '): ' + b.elapsed_sec + 's | Est. 1080p/1024spp: ~' + b.est_1080p_1024spp_sec + 's/frame.');
      })
      .catch(function (err) {
        setStatus('Benchmark failed: ' + err.message);
      });
  }

  function refreshSavedStoryboards() {
    apiFetch('/api/storyboards')
      .then(function (res) {
        var sel = $('saved-storyboards-select');
        if (!sel) { return; }
        var list = res.storyboards || [];
        sel.innerHTML = '<option value="">-- Saved storyboards (' + list.length + ') --</option>';
        list.forEach(function (item) {
          var opt = document.createElement('option');
          opt.value = item.id;
          opt.textContent = item.title;
          sel.appendChild(opt);
        });
      })
      .catch(function () {});
  }

  function handleSaveStoryboard() {
    if (!state.storyboard) { return; }
    var title = (state.storyboard.prompt || 'Saved Storyboard').slice(0, 48);
    apiFetch('/api/storyboards', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: title, prompt: state.storyboard.prompt || '', storyboard: state.storyboard })
    })
      .then(function () {
        setStatus('Saved storyboard "' + title + '" to Studio database.');
        refreshSavedStoryboards();
      })
      .catch(function (err) {
        setStatus('Save storyboard failed: ' + err.message);
      });
  }

  function handleLoadSavedStoryboard(id) {
    if (!id) { return; }
    apiFetch('/api/storyboards/' + encodeURIComponent(id))
      .then(function (res) {
        state.storyboard = res.storyboard;
        var pEl = $('director-prompt');
        if (pEl && res.prompt) { pEl.value = res.prompt; }
        renderStoryboard();
        setStatus('Loaded saved storyboard "' + res.title + '".');
      })
      .catch(function (err) {
        setStatus('Load storyboard failed: ' + err.message);
      });
  }

  function handleContactSheet() {
    if (!state.activeShot) {
      setStatus('Compile a shot first to generate a 5-frame contact sheet.');
      return;
    }
    setStatus('Generating 5-frame contact sheet filmstrip...');
    apiFetch('/api/director/contact-sheet', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ shot: state.activeShot, spp: 16 })
    })
      .then(function (res) {
        var cs = res.contact_sheet;
        var wrap = $('contact-sheet-wrap');
        var img = $('contact-sheet-img');
        var cap = $('contact-sheet-caption');
        if (wrap) { wrap.hidden = false; }
        if (img) { img.src = cs.url + '?t=' + Date.now(); }
        if (cap) { cap.textContent = '5-Frame Contact Sheet (frames ' + cs.frames.join(', ') + ' | ' + cs.backend + ')'; }
        setStatus('5-frame contact sheet ready.');
      })
      .catch(function (err) {
        setStatus('Contact sheet failed: ' + err.message);
      });
  }

  function handleExport3090TiBundle() {
    if (!state.storyboard) { return; }
    var ladder = $('director-ladder') ? $('director-ladder').value : 'pbrt_prod_1080p';
    setStatus('Compiling & packaging portable RTX 3090 Ti render bundle (' + ladder + ')...');
    apiFetch('/api/director/export-3090ti-bundle', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ storyboard: state.storyboard, ladder: ladder })
    })
      .then(function (res) {
        var b = res.bundle;
        setStatus('Bundle ready (' + b.shots + ' shots, ' + b.total_frames + ' frames) — downloading...');
        window.open(b.url, '_blank');
      })
      .catch(function (err) {
        setStatus('Bundle export failed: ' + err.message);
      });
  }

  function handleSaveCustomMaterial() {
    var name = ($('mat-name') && $('mat-name').value || '').trim();
    var type = ($('mat-type') && $('mat-type').value) || 'conductor';
    var hex = ($('mat-color') && $('mat-color').value) || '#f2c44d';
    var rough = parseFloat(($('mat-roughness') && $('mat-roughness').value) || '0.18');
    var out = $('mat-save-status');
    if (!name) {
      if (out) { out.textContent = 'Enter a material name first.'; }
      return;
    }
    var r = parseInt(hex.slice(1, 3), 16) / 255;
    var g = parseInt(hex.slice(3, 5), 16) / 255;
    var b = parseInt(hex.slice(5, 7), 16) / 255;
    apiFetch('/api/materials', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: name, type: type, reflectance: [r, g, b], roughness: rough })
    })
      .then(function (res) {
        if (out) { out.textContent = 'Saved custom PBRT material: ' + res.saved.name + ' [' + type + ']'; }
        var matList = $('library-materials-list');
        if (matList) {
          var li = document.createElement('li');
          li.textContent = res.saved.name + ' [' + type + '] (CUSTOM)';
          matList.prepend(li);
        }
      })
      .catch(function (err) {
        if (out) { out.textContent = 'Material save failed: ' + err.message; }
      });
  }

  /* ---- Bootstrap ---- */

  function boot() {
    document.querySelectorAll('.studio-tab-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        switchTab(btn.getAttribute('data-tab'));
      });
    });

    var btnGen = $('btn-generate-storyboard');
    if (btnGen) { btnGen.addEventListener('click', handleGenerateStoryboard); }

    var btnRenderSb = $('btn-render-storyboard');
    if (btnRenderSb) { btnRenderSb.addEventListener('click', handleRenderStoryboard); }

    var ladderSel = $('director-ladder');
    if (ladderSel) { ladderSel.addEventListener('change', renderBudgetSummary); }

    var scrubber = $('previz-scrubber');
    if (scrubber) {
      scrubber.addEventListener('input', function () {
        state.previewFrame = parseInt(scrubber.value, 10) || 0;
        drawPreviewFrame(state.previewFrame);
      });
    }

    var btnPrevPlay = $('btn-previz-play');
    if (btnPrevPlay) { btnPrevPlay.addEventListener('click', togglePrevizPlay); }

    [['previz-fov', 'previz-fov-val', '°'], ['previz-cam-y', 'previz-cam-y-val', ''], ['previz-cam-z', 'previz-cam-z-val', '']].forEach(function (cfg) {
      var sl = $(cfg[0]), val = $(cfg[1]);
      if (sl && val) {
        sl.addEventListener('input', function () { val.textContent = sl.value + cfg[2]; });
      }
    });
    var btnApplyCam = $('btn-apply-cam-overrides');
    if (btnApplyCam) { btnApplyCam.addEventListener('click', applyCameraOverrides); }
    var btnLookdev = $('btn-render-lookdev');
    if (btnLookdev) { btnLookdev.addEventListener('click', renderCurrentLookdevFrame); }
    var btnUploadMesh = $('btn-upload-mesh');
    if (btnUploadMesh) { btnUploadMesh.addEventListener('click', handleMeshUpload); }

    var tplSel = $('director-template');
    if (tplSel) {
      tplSel.addEventListener('change', function () {
        if (!tplSel.value || !state.libraries) { return; }
        var found = (state.libraries.prompt_templates || []).filter(function (t) { return t.id === tplSel.value; })[0];
        if (!found) { return; }
        if ($('director-prompt')) { $('director-prompt').value = found.prompt; }
        if ($('director-rulebook')) { $('director-rulebook').value = found.rulebook; }
        if ($('director-duration')) { $('director-duration').value = String(found.duration || 10); }
        setStatus('Loaded prompt template: ' + found.title);
      });
    }
    var btnSaveSb = $('btn-save-storyboard');
    if (btnSaveSb) { btnSaveSb.addEventListener('click', handleSaveStoryboard); }
    var selSavedSb = $('saved-storyboards-select');
    if (selSavedSb) { selSavedSb.addEventListener('change', function () { handleLoadSavedStoryboard(selSavedSb.value); }); }
    var btnSheet = $('btn-contact-sheet');
    if (btnSheet) { btnSheet.addEventListener('click', handleContactSheet); }
    var btnBundle = $('btn-export-3090ti-bundle');
    if (btnBundle) { btnBundle.addEventListener('click', handleExport3090TiBundle); }
    var btnSaveMat = $('btn-save-material');
    if (btnSaveMat) { btnSaveMat.addEventListener('click', handleSaveCustomMaterial); }
    var btnBench = $('btn-benchmark-hw');
    if (btnBench) { btnBench.addEventListener('click', runHardwareBenchmark); }
    var btnAddShot = $('btn-add-shot');
    if (btnAddShot) {
      btnAddShot.addEventListener('click', function () {
        if (!state.storyboard) { return; }
        var n = state.storyboard.shots.length + 1;
        state.storyboard.shots.push({
          id: 'shot-' + n + '-' + Date.now().toString(36),
          index: n,
          name: 'Shot ' + n + ': New Beat',
          beat: 'New cinematic beat',
          start: 0,
          duration: 3.0,
          fps: state.storyboard.fps || 24,
          camera_preset: 'dolly_in',
          lighting_rig: 'chiaroscuro_ramen_shop',
          hero_asset: 'golden_rooster_hero',
          fx_layers: ['ramen_shop_props'],
          motion_blur: true,
          focus_pull: true,
          sfx_cues: [],
          backend: 'pbrt_gpu'
        });
        renderStoryboard();
      });
    }
    var pCanvas = $('previz-canvas');
    if (pCanvas) {
      pCanvas.addEventListener('pointerdown', function (e) {
        state.dragging = true; state.dragX = e.clientX; state.dragY = e.clientY;
        pCanvas.setPointerCapture(e.pointerId);
      });
      pCanvas.addEventListener('pointermove', function (e) {
        if (!state.dragging || !state.activePreview) { return; }
        state.orbitYaw += (e.clientX - state.dragX) * 0.01;
        state.orbitPitch += (e.clientY - state.dragY) * 0.008;
        state.dragX = e.clientX; state.dragY = e.clientY;
        drawPreviewFrame(state.previewFrame);
      });
      pCanvas.addEventListener('pointerup', function () { state.dragging = false; });
    }

    if (window.location.protocol === 'file:') { return; }

    refreshTelemetry();
    setInterval(refreshTelemetry, 15000);
    refreshSavedStoryboards();
    apiFetch('/api/libraries')
      .then(populateLibraries)
      .catch(function () { /* offline mode */ });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
