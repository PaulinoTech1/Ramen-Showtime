/* Ramen Showtime Studio — client bridge (Phase 0 & Phase 1).
 *
 * Connects the zero-build timeline editor to the local FastAPI Studio
 * backend when served over HTTP(S). Degrades gracefully to offline mode
 * when app/index.html is opened directly via file://.
 *
 * Accessibility: all badges and job states use explicit text labels,
 * border styles, and icons/prefixes—never red-vs-green hue alone.
 */

(function () {
  'use strict';

  if (typeof document === 'undefined' || typeof window === 'undefined') {
    return;
  }

  var core = window.RamenTimelineCore;
  var studio = {
    online: false,
    projectId: null,
    projects: [],
    uploadedFiles: {},
    history: null,
    suppressHistory: false,
    ws: null,
    autoSave: false,
    autoSaveTimer: 0
  };

  function $(id) {
    return document.getElementById(id);
  }

  function bridge() {
    return window.RamenAppBridge || null;
  }

  function snapshotProject() {
    var b = bridge();
    if (!b || !core) { return null; }
    return core.serializeProject(b.getProject());
  }

  /* ---- Undo / Redo ---- */

  function syncUndoButtons() {
    var btnUndo = $('btn-undo');
    var btnRedo = $('btn-redo');
    if (!btnUndo || !btnRedo || !studio.history) { return; }
    btnUndo.disabled = studio.history.past.length === 0;
    btnRedo.disabled = studio.history.future.length === 0;
  }

  function initHistory() {
    var snap = snapshotProject();
    if (!snap || !core.createHistory) { return; }
    studio.history = core.createHistory(snap, 60);
    syncUndoButtons();
  }

  function recordHistoryIfChanged() {
    if (studio.suppressHistory || !studio.history || !core.pushHistory) { return; }
    var snap = snapshotProject();
    if (!snap) { return; }
    var next = core.pushHistory(studio.history, snap);
    if (next !== studio.history) {
      studio.history = next;
      syncUndoButtons();
    }
  }

  function applySnapshot(snap, label) {
    var b = bridge();
    if (!b || !snap) { return; }
    studio.suppressHistory = true;
    try {
      b.restoreSnapshot(snap);
      b.setNotice(label);
    } finally {
      studio.suppressHistory = false;
      syncUndoButtons();
    }
  }

  function doUndo() {
    if (!studio.history || !core.undoHistory) { return; }
    var next = core.undoHistory(studio.history);
    if (next === studio.history) { return; }
    studio.history = next;
    applySnapshot(studio.history.present, 'Undid last edit.');
  }

  function doRedo() {
    if (!studio.history || !core.redoHistory) { return; }
    var next = core.redoHistory(studio.history);
    if (next === studio.history) { return; }
    studio.history = next;
    applySnapshot(studio.history.present, 'Redid edit.');
  }

  /* ---- Studio API helpers ---- */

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

  function setBadge(id, text, stateClass) {
    var node = $(id);
    if (!node) { return; }
    node.textContent = text;
    node.className = 'studio-badge ' + (stateClass || 'badge-neutral');
  }

  function renderToolchain(tc) {
    setBadge('badge-studio', 'STUDIO: ONLINE', 'badge-ready');
    setBadge(
      'badge-ffmpeg',
      tc.ffmpeg && tc.ffmpeg.available ? 'FFMPEG: READY' : 'FFMPEG: MISSING',
      tc.ffmpeg && tc.ffmpeg.available ? 'badge-ready' : 'badge-warn'
    );
    var gpuText = (tc.gpu && tc.gpu.available)
      ? ('GPU: ' + tc.gpu.name)
      : (tc.ps5killer_remote && tc.ps5killer_remote.configured ? 'GPU: PS5KILLER REMOTE' : 'GPU: NONE (CPU/VAL)');
    setBadge('badge-gpu', gpuText, (tc.gpu && tc.gpu.available) ? 'badge-ready' : 'badge-neutral');

    var pbrtText = 'PBRT: VALIDATE ONLY';
    var pbrtCls = 'badge-neutral';
    if (tc.pbrt && tc.pbrt.available) {
      pbrtText = tc.pbrt.gpu_support ? 'PBRT: GPU+OPTIX' : 'PBRT: CPU READY';
      pbrtCls = 'badge-ready';
    }
    setBadge('badge-pbrt', pbrtText, pbrtCls);

    var presetSel = $('render-preset');
    if (presetSel && Array.isArray(tc.export_presets)) {
      presetSel.innerHTML = '';
      tc.export_presets.forEach(function (p) {
        var opt = document.createElement('option');
        opt.value = p.id;
        opt.textContent = p.label;
        if (p.id === 'master_1080p') { opt.selected = true; }
        presetSel.appendChild(opt);
      });
    }
  }

  function refreshProjectList() {
    if (!studio.online) { return Promise.resolve(); }
    return apiFetch('/api/projects').then(function (data) {
      studio.projects = data.projects || [];
      var sel = $('studio-project-select');
      if (!sel) { return; }
      sel.innerHTML = '<option value="">-- Saved projects (' + studio.projects.length + ') --</option>';
      studio.projects.forEach(function (p) {
        var opt = document.createElement('option');
        opt.value = p.id;
        opt.textContent = p.title + ' (' + p.fps + ' fps)';
        if (p.id === studio.projectId) { opt.selected = true; }
        sel.appendChild(opt);
      });
    });
  }

  function ensureServerProject() {
    var snap = snapshotProject();
    if (!snap) { return Promise.reject(new Error('Editor not ready')); }
    var payload = { title: snap.title || 'Untitled', fps: snap.fps || 30, data: snap };
    if (studio.projectId) {
      return apiFetch('/api/projects/' + encodeURIComponent(studio.projectId), {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).then(function (res) {
        return res.project;
      });
    }
    return apiFetch('/api/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }).then(function (res) {
      studio.projectId = res.project.id;
      return refreshProjectList().then(function () { return res.project; });
    });
  }

  function syncLocalMediaToServer(projectId) {
    var b = bridge();
    if (!b || !b.getLocalFiles) { return Promise.resolve(); }
    var files = b.getLocalFiles();
    var chain = Promise.resolve();
    files.forEach(function (file) {
      var key = projectId + '::' + file.name + '::' + file.size;
      if (studio.uploadedFiles[key]) { return; }
      chain = chain.then(function () {
        var fd = new FormData();
        fd.append('file', file, file.name);
        return apiFetch('/api/projects/' + encodeURIComponent(projectId) + '/assets', {
          method: 'POST',
          body: fd
        }).then(function () {
          studio.uploadedFiles[key] = true;
        });
      });
    });
    return chain;
  }

  function saveToServer() {
    if (!studio.online) { return; }
    var b = bridge();
    ensureServerProject()
      .then(function (proj) {
        return syncLocalMediaToServer(proj.id).then(function () { return proj; });
      })
      .then(function (proj) {
        b.setNotice('Saved project "' + proj.title + '" to Studio server.');
        return refreshProjectList();
      })
      .catch(function (err) {
        b.setNotice('Save failed: ' + err.message);
      });
  }

  function loadFromServer(projectId) {
    if (!studio.online || !projectId) { return; }
    var b = bridge();
    apiFetch('/api/projects/' + encodeURIComponent(projectId))
      .then(function (res) {
        studio.projectId = res.project.id;
        studio.suppressHistory = true;
        b.restoreSnapshot(res.project.data);
        studio.suppressHistory = false;
        initHistory();
        var assets = res.assets || [];
        var fetches = assets.map(function (a) {
          return fetch('/api/assets/' + encodeURIComponent(a.id) + '/file')
            .then(function (r) { return r.blob(); })
            .then(function (blob) { return new File([blob], a.file_name, { type: blob.type }); });
        });
        return Promise.all(fetches).then(function (files) {
          if (files.length && b.importFileList) {
            b.importFileList(files);
          }
          b.setNotice('Loaded "' + res.project.title + '" (' + assets.length + ' server asset(s)).');
        });
      })
      .catch(function (err) {
        b.setNotice('Load failed: ' + err.message);
      });
  }

  function importRepoAudio() {
    if (!studio.online) { return; }
    var b = bridge();
    ensureServerProject()
      .then(function (proj) {
        return apiFetch('/api/projects/' + encodeURIComponent(proj.id) + '/import-repo-audio', {
          method: 'POST'
        });
      })
      .then(function (res) {
        var assets = res.assets || [];
        var fetches = assets.map(function (a) {
          return fetch('/api/assets/' + encodeURIComponent(a.id) + '/file')
            .then(function (r) { return r.blob(); })
            .then(function (blob) { return new File([blob], a.file_name, { type: blob.type }); });
        });
        return Promise.all(fetches).then(function (files) {
          if (files.length && b.importFileList) {
            b.importFileList(files);
          }
          b.setNotice('Imported ' + (res.imported || []).length + ' repo SFX file(s) from audio/.');
        });
      })
      .catch(function (err) {
        b.setNotice('Repo SFX import failed: ' + err.message);
      });
  }

  function startTimelineRender() {
    if (!studio.online) { return; }
    var b = bridge();
    var presetSel = $('render-preset');
    var preset = presetSel ? presetSel.value : 'master_1080p';
    var gradeSel = $('render-grade');
    var grade = gradeSel ? gradeSel.value : 'none';
    var loudnorm = !!($('render-loudnorm') && $('render-loudnorm').checked);
    var masterFade = parseFloat(($('render-master-fade') && $('render-master-fade').value) || '0') || 0;
    b.setNotice('Syncing project & queuing FFmpeg render (' + preset + ')...');
    ensureServerProject()
      .then(function (proj) {
        return syncLocalMediaToServer(proj.id).then(function () { return proj; });
      })
      .then(function (proj) {
        return apiFetch('/api/projects/' + encodeURIComponent(proj.id) + '/render', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ preset: preset, grade: grade, loudnorm: loudnorm, master_fade_sec: masterFade })
        });
      })
      .then(function (res) {
        upsertJobRow(res.job);
        b.setNotice('Render job queued: ' + res.job.id);
      })
      .catch(function (err) {
        b.setNotice('Render failed to start: ' + err.message);
      });
  }

  function startPbrtProof() {
    if (!studio.online) { return; }
    var b = bridge();
    ensureServerProject()
      .then(function (proj) {
        return apiFetch('/api/projects/' + encodeURIComponent(proj.id) + '/pbrt-proof', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ scene_name: 'cornell.json', spp: 16 })
        });
      })
      .then(function (res) {
        upsertJobRow(res.job);
        b.setNotice('PBRT proof check queued: ' + res.job.id);
      })
      .catch(function (err) {
        b.setNotice('PBRT check failed: ' + err.message);
      });
  }

  /* ---- Jobs list & WebSocket ---- */

  var jobsById = {};

  function upsertJobRow(job) {
    if (!job || !job.id) { return; }
    jobsById[job.id] = job;
    renderJobsList();
  }

  function renderJobsList() {
    var list = $('studio-jobs-list');
    if (!list) { return; }
    var items = Object.keys(jobsById).map(function (k) { return jobsById[k]; });
    items.sort(function (a, b) { return (b.created_at || '').localeCompare(a.created_at || ''); });
    if (!items.length) {
      list.innerHTML = '<li class="studio-job-empty">No render or validation jobs yet.</li>';
      return;
    }
    list.innerHTML = '';
    items.slice(0, 12).forEach(function (job) {
      var li = document.createElement('li');
      li.className = 'studio-job-item status-' + job.status;
      var pct = Math.round((job.progress || 0) * 100);
      var statusTag = '[' + String(job.status || '').toUpperCase() + ' ' + pct + '%]';
      var line = document.createElement('div');
      line.className = 'studio-job-head';
      line.textContent = statusTag + ' ' + job.kind + ' — ' + (job.message || '') + ' ';
      if (job.status === 'queued' || job.status === 'running') {
        var cancelBtn = document.createElement('button');
        cancelBtn.type = 'button';
        cancelBtn.textContent = 'Cancel';
        cancelBtn.addEventListener('click', function () {
          apiFetch('/api/jobs/' + encodeURIComponent(job.id) + '/cancel', { method: 'POST' })
            .then(function (r) { upsertJobRow(r.job); });
        });
        line.appendChild(cancelBtn);
      }
      li.appendChild(line);

      if (job.error) {
        var errEl = document.createElement('div');
        errEl.className = 'studio-job-error';
        errEl.textContent = 'ERROR: ' + job.error;
        li.appendChild(errEl);
      } else if (job.result) {
        var meta = document.createElement('div');
        meta.className = 'studio-job-meta';
        if (job.kind === 'timeline_render' && job.result.file_name) {
          meta.textContent = job.result.width + 'x' + job.result.height +
            ' | ' + Number(job.result.duration || 0).toFixed(2) + 's' +
            ' | Peak RMS: ' + job.result.peak_rms_db + ' dB ';
          var link = document.createElement('a');
          link.href = '/api/renders/' + encodeURIComponent(job.result.file_name);
          link.target = '_blank';
          link.rel = 'noopener';
          link.textContent = 'Open / Download MP4';
          meta.appendChild(link);
        } else if (job.kind === 'pbrt_proof') {
          meta.textContent = job.result.rendered
            ? ('Rendered ' + job.result.scene + ' on ' + job.result.device)
            : ('Validated ' + job.result.scene + ' (' + job.result.pbrt_lines + ' PBRT lines) — ' + (job.result.note || ''));
        }
        li.appendChild(meta);
      }
      list.appendChild(li);
    });
  }

  function connectJobsSocket() {
    var proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    var wsUrl = proto + '//' + window.location.host + '/ws/jobs';
    try {
      var ws = new WebSocket(wsUrl);
      studio.ws = ws;
      ws.onmessage = function (ev) {
        try {
          var msg = JSON.parse(ev.data);
          if (msg.type === 'snapshot' && Array.isArray(msg.jobs)) {
            msg.jobs.forEach(upsertJobRow);
          } else if (msg.type === 'job_update' && msg.job) {
            upsertJobRow(msg.job);
          }
        } catch (_e) { /* ignore malformed ws frame */ }
      };
    } catch (_e) { /* WebSocket unavailable */ }
  }

  /* ---- Bootstrap ---- */

  function boot() {
    initHistory();

    var btnUndo = $('btn-undo');
    var btnRedo = $('btn-redo');
    if (btnUndo) { btnUndo.addEventListener('click', doUndo); }
    if (btnRedo) { btnRedo.addEventListener('click', doRedo); }

    window.addEventListener('ramen:project-changed', recordHistoryIfChanged);
    document.addEventListener('keydown', function (e) {
      var mod = e.ctrlKey || e.metaKey;
      if (!mod) { return; }
      var tag = (e.target && e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea') { return; }
      if (e.key.toLowerCase() === 'z' && !e.shiftKey) {
        e.preventDefault();
        doUndo();
      } else if ((e.key.toLowerCase() === 'z' && e.shiftKey) || e.key.toLowerCase() === 'y') {
        e.preventDefault();
        doRedo();
      }
    });

    var btnSave = $('btn-studio-save');
    var selProj = $('studio-project-select');
    var btnRepoSfx = $('btn-import-repo-sfx');
    var btnRender = $('btn-render-mp4');
    var btnPbrt = $('btn-pbrt-proof');

    if (btnSave) { btnSave.addEventListener('click', saveToServer); }
    var btnClone = $('btn-studio-clone');
    if (btnClone) {
      btnClone.addEventListener('click', function () {
        if (!studio.online) { return; }
        ensureServerProject()
          .then(function (proj) { return apiFetch('/api/projects/' + encodeURIComponent(proj.id) + '/clone', { method: 'POST' }); })
          .then(function (res) {
            studio.projectId = res.project.id;
            bridge().setNotice('Cloned project as "' + res.project.title + '".');
            return refreshProjectList();
          })
          .catch(function (err) { bridge().setNotice('Clone failed: ' + err.message); });
      });
    }
    var btnAuto = $('btn-autosave');
    if (btnAuto) {
      btnAuto.addEventListener('click', function () {
        studio.autoSave = !studio.autoSave;
        btnAuto.setAttribute('aria-pressed', studio.autoSave ? 'true' : 'false');
        btnAuto.textContent = studio.autoSave ? 'Auto-Save: ON' : 'Auto-Save: OFF';
      });
    }
    window.addEventListener('ramen:project-changed', function () {
      if (!studio.online || !studio.autoSave || !studio.projectId) { return; }
      clearTimeout(studio.autoSaveTimer);
      studio.autoSaveTimer = setTimeout(saveToServer, 1200);
    });
    if (selProj) {
      selProj.addEventListener('change', function () {
        if (selProj.value) { loadFromServer(selProj.value); }
      });
    }
    if (btnRepoSfx) { btnRepoSfx.addEventListener('click', importRepoAudio); }
    if (btnRender) { btnRender.addEventListener('click', startTimelineRender); }
    if (btnPbrt) { btnPbrt.addEventListener('click', startPbrtProof); }

    if (window.location.protocol === 'file:') {
      setBadge('badge-studio', 'STUDIO: OFFLINE (FILE)', 'badge-neutral');
      return;
    }

    apiFetch('/api/toolchain')
      .then(function (tc) {
        studio.online = true;
        renderToolchain(tc);
        var panel = $('studio-panel');
        if (panel) { panel.hidden = false; }
        refreshProjectList();
        connectJobsSocket();
      })
      .catch(function () {
        setBadge('badge-studio', 'STUDIO: OFFLINE', 'badge-neutral');
      });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
