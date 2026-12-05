/* Ramen Show time - application wiring.
 *
 * Classic script, no modules, no network, no dependencies. All
 * timeline math lives in timeline-core.js; this file only touches
 * the DOM, media elements, and the WebAudio graph.
 *
 * The file is safe to load under node with no DOM: it returns early
 * before touching document, so a smoke load proves the top level
 * throws nothing. */

(function () {
  'use strict';

  var core = (typeof RamenTimelineCore !== 'undefined') ? RamenTimelineCore : null;

  /* Node smoke-load guard: nothing below runs without a DOM. */
  if (typeof document === 'undefined' || typeof window === 'undefined') {
    return;
  }

  var VIDEO_EXTS = ['mp4', 'mov', 'webm', 'm4v', 'ogv'];
  var AUDIO_EXTS = ['mp3', 'wav', 'ogg', 'oga', 'flac', 'm4a', 'aac'];
  var MIN_TOTAL_SECONDS = 30;
  var END_PADDING_SECONDS = 10;

  var uidCounter = 0;
  function uid(prefix) {
    uidCounter += 1;
    return prefix + '-' + Date.now().toString(36) + '-' + uidCounter;
  }

  function clamp(v, lo, hi) {
    if (v < lo) { return lo; }
    if (v > hi) { return hi; }
    return v;
  }

  /* ---------- state ---------- */

  var state = {
    project: null,
    selectedId: null,
    playhead: 0,
    pxPerSec: 40,
    snapOn: true,
    playing: false,
    media: {},
    mediaOrder: [],
    activeVideoId: null,
    activeVideoUrl: null,
    localFiles: []
  };

  var audio = {
    ctx: null,
    master: null,
    splitter: null,
    analyserL: null,
    analyserR: null,
    videoSource: null,
    videoGain: null,
    videoPan: null,
    scheduled: [],
    clockPerf: 0,
    clockTime: 0,
    rafId: 0
  };

  /* ---------- DOM refs (filled in init) ---------- */

  var el = {};

  function $(id) {
    return document.getElementById(id);
  }

  function setNotice(text) {
    el.notice.textContent = text;
  }

  function fps() {
    return state.project.fps;
  }

  function findClip(id) {
    if (!id) { return null; }
    var found = null;
    state.project.clips.forEach(function (c) {
      if (c.id === id) { found = c; }
    });
    return found;
  }

  function updateClip(id, fn) {
    for (var i = 0; i < state.project.clips.length; i++) {
      if (state.project.clips[i].id === id) {
        state.project.clips[i] = fn(state.project.clips[i]);
        return;
      }
    }
  }

  function snapOptionsFor(clip) {
    return {
      fps: fps(),
      playhead: state.playhead,
      markers: state.project.markers.map(function (m) { return m.time; }),
      edges: core.neighborEdges(state.project, clip.track, clip.id),
      threshold: clamp(8 / state.pxPerSec, 0.05, 0.5)
    };
  }

  function timelineTotal() {
    return Math.max(core.projectDuration(state.project) + END_PADDING_SECONDS,
      MIN_TOTAL_SECONDS);
  }

  /* ---------- rendering ---------- */

  function renderAll() {
    renderTransport();
    window.dispatchEvent(new CustomEvent('ramen:project-changed'));
    renderTimeline();
    renderInspector();
  }

  function renderTransport() {
    el.playheadReadout.textContent = core.formatTimecode(state.playhead, fps());
    el.durationReadout.textContent = '/ ' + core.formatTimecode(core.projectDuration(state.project), fps());
    el.monitorTc.textContent = core.formatTimecode(state.playhead, fps());
    el.btnPlay.innerHTML = state.playing ? '&#10074;&#10074; Pause' : '&#9654; Play';
    el.fpsSelect.value = String(fps());
    el.zoomSlider.value = String(state.pxPerSec);
    el.zoomReadout.textContent = state.pxPerSec + ' px/s';
    el.btnSnap.textContent = state.snapOn ? 'Snap: ON' : 'Snap: OFF';
    el.btnSnap.setAttribute('aria-pressed', state.snapOn ? 'true' : 'false');
    el.projectTitle.value = state.project.title;
  }

  function drawRuler(widthPx, totalSeconds) {
    var canvas = el.rulerCanvas;
    if (canvas.width !== widthPx) { canvas.width = widthPx; }
    canvas.height = 30;
    var ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, widthPx, 30);
    ctx.fillStyle = '#d7d9de';
    ctx.strokeStyle = '#6b6e79';
    ctx.font = '10px ui-monospace, Consolas, monospace';
    var labelEvery = state.pxPerSec >= 34 ? 1 : 5;
    var showFrames = state.pxPerSec >= 60;
    var s, x;
    if (showFrames) {
      ctx.strokeStyle = '#44464f';
      var frames = Math.floor(totalSeconds * fps());
      for (var f = 0; f <= frames; f++) {
        x = Math.round((f / fps()) * state.pxPerSec) + 0.5;
        ctx.beginPath();
        ctx.moveTo(x, 22);
        ctx.lineTo(x, 30);
        ctx.stroke();
      }
      ctx.strokeStyle = '#6b6e79';
    }
    for (s = 0; s <= Math.floor(totalSeconds); s++) {
      x = Math.round(s * state.pxPerSec) + 0.5;
      ctx.beginPath();
      ctx.moveTo(x, 12);
      ctx.lineTo(x, 30);
      ctx.stroke();
      if (s % labelEvery === 0) {
        var label = state.pxPerSec >= 34
          ? core.formatTimecode(s, fps()).slice(0, 8)
          : Math.floor(s / 60) + ':' + (s % 60 < 10 ? '0' : '') + (s % 60);
        ctx.fillText(label, x + 3, 10);
      }
    }
  }

  function makeTag(text) {
    var tag = document.createElement('span');
    tag.className = 'clip-tag';
    tag.textContent = text;
    return tag;
  }

  function buildClipElement(clip, waveCanvases) {
    var element = document.createElement('div');
    element.className = 'clip ' + (clip.kind === 'video'
      ? 'clip-video'
      : (clip.track === 'A2' ? 'clip-a2' : 'clip-audio'));
    if (clip.placeholder) { element.classList.add('clip-placeholder'); }
    if (clip.muted) { element.classList.add('clip-muted'); }
    if (clip.solo) { element.classList.add('clip-solo'); }
    if (clip.id === state.selectedId) { element.classList.add('clip-selected'); }
    element.style.left = (clip.start * state.pxPerSec) + 'px';
    element.style.width = Math.max(6, core.clipDuration(clip) * state.pxPerSec) + 'px';
    element.tabIndex = 0;
    element.setAttribute('role', 'button');
    element.setAttribute('aria-label', clip.name + ', track ' + clip.track +
      ', starts at ' + core.formatTimecode(clip.start, fps()) +
      (clip.placeholder ? ', placeholder, no media' : '') +
      (clip.muted ? ', muted' : '') + (clip.solo ? ', solo' : ''));
    element.dataset.clipId = clip.id;

    var media = (!clip.placeholder && clip.mediaId) ? state.media[clip.mediaId] : null;
    if (clip.kind === 'audio' && media && media.peaks) {
      var wave = document.createElement('canvas');
      wave.className = 'clip-waveform';
      element.appendChild(wave);
      waveCanvases.push({ canvas: wave, clip: clip, media: media });
    }

    var label = document.createElement('div');
    label.className = 'clip-label';
    label.textContent = clip.name;
    element.appendChild(label);

    var tags = document.createElement('div');
    tags.className = 'clip-tags';
    if (clip.placeholder) { tags.appendChild(makeTag('PLACEHOLDER')); }
    if (clip.muted) { tags.appendChild(makeTag('MUTED')); }
    if (clip.solo) { tags.appendChild(makeTag('SOLO')); }
    element.appendChild(tags);

    var handleLeft = document.createElement('div');
    handleLeft.className = 'trim-handle trim-handle-left';
    handleLeft.title = 'Trim start';
    element.appendChild(handleLeft);

    var handleRight = document.createElement('div');
    handleRight.className = 'trim-handle trim-handle-right';
    handleRight.title = 'Trim end';
    element.appendChild(handleRight);

    element.addEventListener('pointerdown', function (e) {
      onClipPointerDown(e, clip, element);
    });
    handleLeft.addEventListener('pointerdown', function (e) {
      onTrimPointerDown(e, clip, element, 'left');
    });
    handleRight.addEventListener('pointerdown', function (e) {
      onTrimPointerDown(e, clip, element, 'right');
    });
    element.addEventListener('keydown', function (e) {
      onClipKeyDown(e, clip);
    });
    return element;
  }

  function drawWaveform(canvas, clip, media) {
    var w = canvas.clientWidth;
    var h = canvas.clientHeight;
    if (!w || !h) { return; }
    if (canvas.width !== w) { canvas.width = w; }
    if (canvas.height !== h) { canvas.height = h; }
    var ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = 'rgba(255, 255, 255, 0.85)';
    var dur = core.clipDuration(clip);
    var mid = h / 2;
    for (var x = 0; x < w; x++) {
      var t = clip.in + (x / w) * dur;
      var idx = Math.floor((t / media.duration) * media.peaks.length);
      idx = clamp(idx, 0, media.peaks.length - 1);
      var barH = Math.max(1, media.peaks[idx] * (h - 8));
      ctx.fillRect(x, mid - barH / 2, 1, barH);
    }
  }

  function renderTimeline() {
    var total = timelineTotal();
    var widthPx = Math.ceil(total * state.pxPerSec);
    el.lanesInner.style.width = widthPx + 'px';
    el.rulerInner.style.width = widthPx + 'px';
    drawRuler(widthPx, total);

    /* Markers. */
    while (el.markersLayer.firstChild) {
      el.markersLayer.removeChild(el.markersLayer.firstChild);
    }
    state.project.markers.forEach(function (marker) {
      var mEl = document.createElement('div');
      mEl.className = 'marker';
      mEl.style.left = (marker.time * state.pxPerSec) + 'px';
      mEl.title = 'Marker at ' + core.formatTimecode(marker.time, fps()) + ' - click to jump';
      var sym = document.createElement('span');
      sym.className = 'marker-symbol';
      sym.textContent = '\u25C6';
      mEl.appendChild(sym);
      var del = document.createElement('button');
      del.type = 'button';
      del.className = 'marker-delete';
      del.textContent = '\u00D7';
      del.title = 'Delete marker';
      del.setAttribute('aria-label', 'Delete marker at ' + core.formatTimecode(marker.time, fps()));
      del.addEventListener('click', function (e) {
        e.stopPropagation();
        deleteMarker(marker.id);
      });
      mEl.appendChild(del);
      mEl.addEventListener('click', function () {
        seek(marker.time);
      });
      el.markersLayer.appendChild(mEl);
    });

    /* Clips. */
    var waveCanvases = [];
    ['V1', 'A1', 'A2'].forEach(function (track) {
      var lane = el.lanes[track];
      while (lane.firstChild) { lane.removeChild(lane.firstChild); }
      state.project.clips.forEach(function (clip) {
        if (clip.track !== track) { return; }
        lane.appendChild(buildClipElement(clip, waveCanvases));
      });
    });
    waveCanvases.forEach(function (entry) {
      drawWaveform(entry.canvas, entry.clip, entry.media);
    });

    updatePlayheadUI();
  }

  function updatePlayheadUI() {
    var x = state.playhead * state.pxPerSec;
    el.rulerPlayhead.style.left = x + 'px';
    el.lanesPlayhead.style.left = x + 'px';
    el.playheadReadout.textContent = core.formatTimecode(state.playhead, fps());
    el.monitorTc.textContent = core.formatTimecode(state.playhead, fps());
    if (state.playing) {
      var viewLeft = el.lanesScroll.scrollLeft;
      var viewRight = viewLeft + el.lanesScroll.clientWidth;
      if (x < viewLeft || x > viewRight - 40) {
        el.lanesScroll.scrollLeft = Math.max(0, x - 100);
      }
    }
  }

  function renderInspector() {
    var clip = findClip(state.selectedId);
    if (!clip) {
      el.inspectorForm.hidden = true;
      el.inspectorEmpty.hidden = false;
      return;
    }
    el.inspectorForm.hidden = false;
    el.inspectorEmpty.hidden = true;

    el.inspName.textContent = clip.name + '  [' + clip.kind + ' / ' + clip.track + ']';
    var media = (!clip.placeholder && clip.mediaId) ? state.media[clip.mediaId] : null;
    if (clip.placeholder) {
      el.inspMedia.textContent = 'PLACEHOLDER \u2014 no media linked' +
        (clip.fileName ? ' (expects "' + clip.fileName + '")' : '');
    } else if (media) {
      el.inspMedia.textContent = 'Linked: ' + media.name +
        ' (' + core.formatSeconds(media.duration) + 's)';
    } else {
      el.inspMedia.textContent = 'Media missing \u2014 re-import the file to re-link.';
    }

    el.inspTrack.value = clip.track;
    el.inspTrack.disabled = clip.kind === 'video';
    el.inspStart.value = core.formatSeconds(clip.start);
    el.inspStartTc.textContent = core.formatTimecode(clip.start, fps());
    el.inspIn.value = core.formatSeconds(clip.in);
    el.inspOut.value = core.formatSeconds(clip.out);
    el.inspDuration.textContent = core.formatSeconds(core.clipDuration(clip)) + 's (' +
      core.formatTimecode(core.clipDuration(clip), fps()) + ')';
    el.inspGain.value = String(clip.gainDb);
    el.inspGainNum.value = String(clip.gainDb);
    el.inspFadeIn.value = String(clip.fadeIn);
    el.inspFadeOut.value = String(clip.fadeOut);
    el.inspPan.value = String(clip.pan);
    updatePanReadout(clip.pan);
    el.inspOffset.value = String(clip.offsetMs);
    el.btnMute.textContent = clip.muted ? 'Mute: ON' : 'Mute: OFF';
    el.btnMute.setAttribute('aria-pressed', clip.muted ? 'true' : 'false');
    el.btnSolo.textContent = clip.solo ? 'Solo: ON' : 'Solo: OFF';
    el.btnSolo.setAttribute('aria-pressed', clip.solo ? 'true' : 'false');

    var canNormalize = clip.kind === 'audio' && media && !!media.buffer;
    el.btnNormalize.disabled = !canNormalize;
    if (clip.kind !== 'audio') {
      el.inspNote.textContent = 'Normalize needs decoded audio; video clips use the gain controls.';
    } else if (!media || !media.buffer) {
      el.inspNote.textContent = 'Normalize needs linked audio media. Import the file first.';
    } else {
      el.inspNote.textContent = '';
    }
  }

  function updatePanReadout(pan) {
    var where = pan < -0.01 ? 'left' : (pan > 0.01 ? 'right' : 'center');
    el.inspPanReadout.textContent = pan.toFixed(2) + ' (' + where + ')';
  }

  function renderBin() {
    while (el.binList.firstChild) {
      el.binList.removeChild(el.binList.firstChild);
    }
    state.mediaOrder.forEach(function (mediaId) {
      var media = state.media[mediaId];
      if (!media) { return; }
      var item = document.createElement('li');
      item.className = 'bin-item';
      item.draggable = true;
      item.title = 'Drag onto a timeline track, or use Insert at playhead.';
      var kind = document.createElement('span');
      kind.className = 'bin-item-kind';
      kind.textContent = media.kind === 'video' ? 'VIDEO' : 'AUDIO';
      item.appendChild(kind);
      var name = document.createElement('span');
      name.className = 'bin-item-name';
      name.textContent = media.name + '  (' + core.formatSeconds(media.duration) + 's)';
      item.appendChild(name);
      var insert = document.createElement('button');
      insert.type = 'button';
      insert.textContent = 'Insert at playhead';
      insert.addEventListener('click', function () {
        insertMediaAtPlayhead(media);
      });
      item.appendChild(insert);
      item.addEventListener('dragstart', function (e) {
        e.dataTransfer.setData('text/media-id', media.id);
        e.dataTransfer.effectAllowed = 'copy';
      });
      el.binList.appendChild(item);
    });
  }

  /* ---------- selection and edits ---------- */

  function selectClip(id) {
    if (state.selectedId === id) { return; }
    state.selectedId = id;
    renderTimeline();
    renderInspector();
  }

  /* Selection without rebuilding the timeline: used when a drag is
   * about to start on an element that must stay in the document
   * (rebuilding would detach it and break pointer capture). */
  function selectClipLight(id, element) {
    if (state.selectedId === id) { return; }
    state.selectedId = id;
    var prev = el.lanesInner.querySelector('.clip-selected');
    if (prev) { prev.classList.remove('clip-selected'); }
    if (element) { element.classList.add('clip-selected'); }
    renderInspector();
  }

  function focusClip(id) {
    var element = el.lanesInner.querySelector('[data-clip-id="' + id + '"]');
    if (element) { element.focus(); }
  }

  function deleteClip(id) {
    var clip = findClip(id);
    if (!clip) { return; }
    state.project.clips = state.project.clips.filter(function (c) { return c.id !== id; });
    if (state.selectedId === id) { state.selectedId = null; }

    window.RamenAppBridge = {
      getProject: function () { return state.project; },
      getLocalFiles: function () { return state.localFiles.slice(); },
      importFileList: function (files) { importFiles(files); },
      setNotice: setNotice,
      restoreSnapshot: function (snap) {
        var parsed = core.parseProject(snap);
        if (!parsed.project) { return; }
        /* Re-link clips to already-loaded browser media by fileName */
        parsed.project.clips.forEach(function (c) {
          if (!c.fileName) { return; }
          state.mediaOrder.forEach(function (mid) {
            var m = state.media[mid];
            if (m && m.fileName === c.fileName) {
              c.mediaId = m.id;
              c.placeholder = false;
            }
          });
        });
        state.project = parsed.project;
        el.projectTitle.value = state.project.title;
        el.fpsSelect.value = String(state.project.fps);
        state.selectedId = null;
        renderAll();
        syncVideo();
      }
    };

    renderAll();
    syncVideo();
    setNotice('Deleted "' + clip.name + '".');
  }

  function deleteMarker(id) {
    state.project.markers = state.project.markers.filter(function (m) { return m.id !== id; });
    renderTimeline();
  }

  function splitAtPlayhead() {
    var t = state.playhead;
    var selected = findClip(state.selectedId);
    var targets = [];
    if (selected && t > selected.start && t < core.clipEnd(selected)) {
      targets = [selected];
    } else {
      targets = state.project.clips.filter(function (c) {
        return t > c.start && t < core.clipEnd(c);
      });
    }
    if (!targets.length) {
      setNotice('Split: no clip under the playhead.');
      return;
    }
    var newClips = [];
    var newSelected = null;
    state.project.clips.forEach(function (c) {
      if (targets.indexOf(c) >= 0) {
        var parts = core.splitClip(c, t, uid('clip'));
        newClips.push(parts[0]);
        newClips.push(parts[1]);
        newSelected = parts[1].id;
      } else {
        newClips.push(c);
      }
    });
    state.project.clips = newClips;
    state.selectedId = newSelected;
    renderAll();
    setNotice('Split ' + targets.length + ' clip(s) at ' + core.formatTimecode(t, fps()) + '.');
  }

  function duplicateSelected() {
    var clip = findClip(state.selectedId);
    if (!clip) {
      setNotice('Duplicate: no clip selected.');
      return;
    }
    var copy = core.duplicateClip(clip, uid('clip'));
    var idx = state.project.clips.indexOf(clip);
    state.project.clips.splice(idx + 1, 0, copy);
    state.selectedId = copy.id;
    renderAll();
    setNotice('Duplicated "' + clip.name + '" at ' + core.formatTimecode(copy.start, fps()) + '.');
  }

  function setInOut(which) {
    var clip = findClip(state.selectedId);
    if (!clip) {
      setNotice((which === 'in' ? 'Set In' : 'Set Out') + ': no clip selected.');
      return;
    }
    var t = state.playhead;
    if (!(t > clip.start && t < core.clipEnd(clip))) {
      setNotice('Playhead is not inside "' + clip.name + '".');
      return;
    }
    updateClip(clip.id, function (c) {
      return which === 'in' ? core.trimLeft(c, t, fps()) : core.trimRight(c, t, fps());
    });
    renderAll();
  }

  function nudgeSelected(delta) {
    var clip = findClip(state.selectedId);
    if (!clip) { return; }
    var opts = { snapOn: state.snapOn };
    if (state.snapOn) {
      var snapOpts = snapOptionsFor(clip);
      opts.fps = snapOpts.fps;
      opts.playhead = snapOpts.playhead;
      opts.markers = snapOpts.markers;
      opts.edges = snapOpts.edges;
      opts.threshold = snapOpts.threshold;
    }
    updateClip(clip.id, function (c) {
      return core.nudgeClip(c, delta, opts);
    });
    renderAll();
  }

  /* ---------- drag tooltip ---------- */

  var tooltipEl = null;

  function showDragTooltip(x, y, text) {
    if (!tooltipEl) {
      tooltipEl = document.createElement('div');
      tooltipEl.id = 'drag-tooltip';
      document.body.appendChild(tooltipEl);
    }
    tooltipEl.textContent = text;
    tooltipEl.style.left = (x + 12) + 'px';
    tooltipEl.style.top = (y - 28) + 'px';
  }

  function hideDragTooltip() {
    if (tooltipEl && tooltipEl.parentNode) {
      tooltipEl.parentNode.removeChild(tooltipEl);
    }
    tooltipEl = null;
  }

  /* ---------- clip dragging (free positioning) ---------- */

  function onClipPointerDown(e, clip, element) {
    if (e.button !== 0) { return; }
    e.stopPropagation();
    selectClipLight(clip.id, element);
    var startX = e.clientX;
    var origStart = clip.start;
    var moved = false;
    var preview = origStart;
    element.setPointerCapture(e.pointerId);

    function onMove(ev) {
      var dx = ev.clientX - startX;
      if (!moved && Math.abs(dx) < 3) { return; }
      moved = true;
      var t = Math.max(0, origStart + dx / state.pxPerSec);
      var snappedTo = null;
      if (state.snapOn) {
        var res = core.snapTime(t, snapOptionsFor(clip));
        t = Math.max(0, res.time);
        snappedTo = res.snappedTo;
      }
      preview = t;
      element.style.left = (t * state.pxPerSec) + 'px';
      showDragTooltip(ev.clientX, ev.clientY,
        core.formatTimecode(t, fps()) + ' (' + core.formatSeconds(t) + 's)' +
        (snappedTo ? '  snap: ' + snappedTo : ''));
      el.inspStart.value = core.formatSeconds(t);
      el.inspStartTc.textContent = core.formatTimecode(t, fps());
    }

    function onUp() {
      element.removeEventListener('pointermove', onMove);
      element.removeEventListener('pointerup', onUp);
      element.removeEventListener('pointercancel', onUp);
      hideDragTooltip();
      if (moved) {
        updateClip(clip.id, function (c) { return core.setStart(c, preview); });
        renderAll();
        setNotice('Moved "' + clip.name + '" to ' +
          core.formatTimecode(preview, fps()) + ' (' + core.formatSeconds(preview) + 's).');
      }
    }

    element.addEventListener('pointermove', onMove);
    element.addEventListener('pointerup', onUp);
    element.addEventListener('pointercancel', onUp);
  }

  function onTrimPointerDown(e, clip, element, side) {
    if (e.button !== 0) { return; }
    e.stopPropagation();
    e.preventDefault();
    selectClipLight(clip.id, element);
    var laneRect = element.parentElement.getBoundingClientRect();
    var preview = null;
    element.setPointerCapture(e.pointerId);

    function timeFromEvent(ev) {
      return (ev.clientX - laneRect.left) / state.pxPerSec;
    }
    /* Keep the grab offset: the edge moves by the pointer's travel and
     * does not jump to where inside the handle the pointer went down. */
    var grabOffset = timeFromEvent(e) -
      (side === 'left' ? clip.start : core.clipEnd(clip));

    function onMove(ev) {
      var t = Math.max(0, timeFromEvent(ev) - grabOffset);
      if (state.snapOn) {
        t = Math.max(0, core.snapTime(t, snapOptionsFor(clip)).time);
      }
      preview = side === 'left'
        ? core.trimLeft(clip, t, fps())
        : core.trimRight(clip, t, fps());
      element.style.left = (preview.start * state.pxPerSec) + 'px';
      element.style.width = Math.max(6, core.clipDuration(preview) * state.pxPerSec) + 'px';
      showDragTooltip(ev.clientX, ev.clientY,
        'in ' + core.formatSeconds(preview.in) + 's  out ' +
        core.formatSeconds(preview.out) + 's  dur ' +
        core.formatSeconds(core.clipDuration(preview)) + 's');
    }

    function onUp() {
      element.removeEventListener('pointermove', onMove);
      element.removeEventListener('pointerup', onUp);
      element.removeEventListener('pointercancel', onUp);
      hideDragTooltip();
      if (preview) {
        var finalClip = preview;
        updateClip(clip.id, function () { return finalClip; });
        renderAll();
      }
    }

    element.addEventListener('pointermove', onMove);
    element.addEventListener('pointerup', onUp);
    element.addEventListener('pointercancel', onUp);
  }

  function onClipKeyDown(e, clip) {
    var frame = 1 / fps();
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault();
      var delta = (e.key === 'ArrowRight' ? 1 : -1) * (e.shiftKey ? 1 : frame);
      selectClip(clip.id);
      nudgeSelected(delta);
      focusClip(clip.id);
    } else if (e.key === 'Delete' || e.key === 'Backspace') {
      e.preventDefault();
      deleteClip(clip.id);
    }
  }

  /* ---------- media import ---------- */

  function detectKind(file) {
    var type = (file.type || '').toLowerCase();
    if (type.indexOf('video/') === 0) { return 'video'; }
    if (type.indexOf('audio/') === 0) { return 'audio'; }
    var name = file.name || '';
    var dot = name.lastIndexOf('.');
    var ext = dot >= 0 ? name.slice(dot + 1).toLowerCase() : '';
    if (VIDEO_EXTS.indexOf(ext) >= 0) { return 'video'; }
    if (AUDIO_EXTS.indexOf(ext) >= 0) { return 'audio'; }
    return null;
  }

  function trackMatchesKind(track, kind) {
    if (kind === 'video') { return track === 'V1'; }
    return track === 'A1' || track === 'A2';
  }

  function addMedia(record) {
    record.id = uid('media');
    state.media[record.id] = record;
    state.mediaOrder.push(record.id);
    renderBin();
    return record;
  }

  function computePeaks(buffer, buckets) {
    var peaks = new Float32Array(buckets);
    var channels = buffer.numberOfChannels;
    var len = buffer.length;
    var per = Math.max(1, Math.floor(len / buckets));
    for (var b = 0; b < buckets; b++) {
      var start = b * per;
      var end = Math.min(len, start + per);
      var max = 0;
      for (var ch = 0; ch < channels; ch++) {
        var data = buffer.getChannelData(ch);
        for (var i = start; i < end; i += 4) {
          var v = Math.abs(data[i]);
          if (v > max) { max = v; }
        }
      }
      peaks[b] = max;
    }
    return peaks;
  }

  function replaceClipMedia(clip, media, adoptFull) {
    updateClip(clip.id, function (c) {
      var next = core.makeClip({
        id: c.id, track: c.track, name: media.name, kind: media.kind,
        fileName: media.fileName, mediaId: media.id,
        sourceDuration: media.duration,
        in: adoptFull ? 0 : Math.min(c.in, media.duration),
        out: adoptFull ? media.duration : Math.min(c.out, media.duration),
        start: c.start, gainDb: c.gainDb, fadeIn: c.fadeIn, fadeOut: c.fadeOut,
        pan: c.pan, muted: c.muted, solo: c.solo, offsetMs: c.offsetMs,
        placeholder: false
      });
      return next;
    });
  }

  function placeImported(media) {
    /* Re-link first: a placeholder waiting for this exact file keeps
     * its saved trim and parameters. */
    var relink = null;
    state.project.clips.forEach(function (c) {
      if (!relink && c.placeholder && c.fileName === media.fileName &&
        trackMatchesKind(c.track, media.kind)) {
        relink = c;
      }
    });
    if (relink) {
      replaceClipMedia(relink, media, false);
      state.selectedId = relink.id;
      renderAll();
      setNotice('Re-linked "' + media.name + '" to its saved clip.');
      return;
    }

    /* Replace the selected placeholder in place, keeping its start
     * and adopting the file's full duration. */
    var selected = findClip(state.selectedId);
    if (selected && selected.placeholder && trackMatchesKind(selected.track, media.kind)) {
      replaceClipMedia(selected, media, true);
      state.selectedId = selected.id;
      renderAll();
      setNotice('Imported "' + media.name + '" into the placeholder at ' +
        core.formatTimecode(selected.start, fps()) + '.');
      return;
    }

    /* Otherwise append at the timeline end on the matching track. */
    var track = media.kind === 'video' ? 'V1' : 'A1';
    var clip = core.makeClip({
      id: uid('clip'), track: track, name: media.name, kind: media.kind,
      fileName: media.fileName, mediaId: media.id,
      sourceDuration: media.duration, in: 0, out: media.duration,
      start: core.projectDuration(state.project)
    });
    state.project.clips.push(clip);
    state.selectedId = clip.id;
    renderAll();
    setNotice('Imported "' + media.name + '" (' + media.kind + ', ' +
      core.formatSeconds(media.duration) + 's) at ' +
      core.formatTimecode(clip.start, fps()) + '.');
  }

  function handleFiles(fileList) {
    Array.prototype.forEach.call(fileList, function (file) {
      var kind = detectKind(file);
      if (!kind) {
        setNotice('Skipped "' + file.name + '": unsupported file type.');
        return;
      }
      var url = URL.createObjectURL(file);
      if (kind === 'video') {
        var probe = document.createElement('video');
        probe.preload = 'metadata';
        probe.onloadedmetadata = function () {
          var duration = probe.duration || 0;
          var finish = function (buffer) {
            var media = addMedia({
              name: file.name, kind: 'video', duration: duration,
              objectURL: url, fileName: file.name, buffer: buffer, peaks: null
            });
            placeImported(media);
            if (!buffer) {
              setNotice(el.notice.textContent + ' (No decodable audio track: ' +
                'the audio offset does not apply to this clip.)');
            }
          };
          /* Decode the embedded audio so it is mixed like an audio clip
           * (gain, fades, pan, mute/solo, and offsetMs). A file with no
           * decodable audio falls back to the media element route. */
          file.arrayBuffer().then(function (buf) {
            if (!ensureAudioGraph()) { finish(null); return; }
            audio.ctx.decodeAudioData(buf).then(finish, function () { finish(null); });
          }).catch(function () { finish(null); });
        };
        probe.onerror = function () {
          setNotice('Could not read video "' + file.name + '".');
        };
        probe.src = url;
      } else {
        file.arrayBuffer().then(function (buf) {
          if (!ensureAudioGraph()) {
            setNotice('WebAudio is not available; cannot decode "' + file.name + '".');
            return;
          }
          audio.ctx.decodeAudioData(buf).then(function (decoded) {
            var media = addMedia({
              name: file.name, kind: 'audio', duration: decoded.duration,
              objectURL: url, fileName: file.name, buffer: decoded,
              peaks: computePeaks(decoded, 800)
            });
            placeImported(media);
          }).catch(function () {
            setNotice('Could not decode audio "' + file.name + '".');
          });
        }).catch(function () {
          setNotice('Could not read "' + file.name + '".');
        });
      }
    });
  }

  function insertMediaAtPlayhead(media) {
    var track = media.kind === 'video' ? 'V1' : 'A1';
    var start = state.playhead;
    if (state.snapOn) {
      start = Math.max(0, core.snapTime(start, {
        fps: fps(),
        playhead: null,
        markers: state.project.markers.map(function (m) { return m.time; }),
        edges: core.neighborEdges(state.project, track, null),
        threshold: clamp(8 / state.pxPerSec, 0.05, 0.5)
      }).time);
    }
    var clip = core.makeClip({
      id: uid('clip'), track: track, name: media.name, kind: media.kind,
      fileName: media.fileName, mediaId: media.id,
      sourceDuration: media.duration, in: 0, out: media.duration, start: start
    });
    state.project.clips.push(clip);
    state.selectedId = clip.id;
    renderAll();
    setNotice('Inserted "' + media.name + '" at ' + core.formatTimecode(start, fps()) + '.');
  }

  /* ---------- audio graph and playback ---------- */

  function ensureAudioGraph() {
    if (audio.ctx) { return true; }
    var AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) { return false; }
    audio.ctx = new AC();
    audio.master = audio.ctx.createGain();
    audio.master.gain.value = 1;
    audio.splitter = audio.ctx.createChannelSplitter(2);
    audio.analyserL = audio.ctx.createAnalyser();
    audio.analyserR = audio.ctx.createAnalyser();
    audio.analyserL.fftSize = 2048;
    audio.analyserR.fftSize = 2048;
    audio.master.connect(audio.splitter);
    audio.splitter.connect(audio.analyserL, 0);
    audio.splitter.connect(audio.analyserR, 1);
    audio.master.connect(audio.ctx.destination);
    audio.videoGain = audio.ctx.createGain();
    audio.videoGain.gain.value = 0;
    audio.videoPan = audio.ctx.createStereoPanner
      ? audio.ctx.createStereoPanner()
      : audio.ctx.createGain();
    audio.videoGain.connect(audio.videoPan);
    audio.videoPan.connect(audio.master);
    try {
      audio.videoSource = audio.ctx.createMediaElementSource(el.video);
      audio.videoSource.connect(audio.videoGain);
    } catch (err) {
      audio.videoSource = null;
    }
    return true;
  }

  function stopScheduled() {
    audio.scheduled.forEach(function (entry) {
      try { entry.source.stop(); } catch (err) { /* already stopped */ }
      try { entry.source.disconnect(); } catch (err) { /* already gone */ }
    });
    audio.scheduled = [];
  }

  function envelopeAt(clip, span, t) {
    return core.fadeEnvelope(clip, t - span.start);
  }

  /* Whether a clip's audio is played from a decoded buffer: audio
   * clips always, video clips when their embedded audio decoded on
   * import. */
  function hasDecodedAudio(clip) {
    var media = clip.mediaId ? state.media[clip.mediaId] : null;
    return !!(media && media.buffer);
  }

  function scheduleAudioFrom(t0) {
    if (!audio.ctx) { return; }
    var now = audio.ctx.currentTime;
    var end = core.projectDuration(state.project);
    core.bufferAudioClips(state.project, hasDecodedAudio).forEach(function (clip) {
      var media = state.media[clip.mediaId];
      var plan = core.audioPlan(clip, t0, media.buffer.duration, end);
      if (!plan) { return; }
      var span = core.audioSpan(clip);
      var s = plan.segStart;
      var when = now + plan.delay;
      var contentOffset = plan.offset;
      var playDur = plan.duration;

      var src = audio.ctx.createBufferSource();
      src.buffer = media.buffer;
      var gainNode = audio.ctx.createGain();
      var panNode = audio.ctx.createStereoPanner
        ? audio.ctx.createStereoPanner()
        : audio.ctx.createGain();
      if (panNode.pan) { panNode.pan.value = clip.pan; }
      src.connect(gainNode);
      gainNode.connect(panNode);
      panNode.connect(audio.master);

      var base = core.dbToGain(clip.gainDb);
      var segStart = s;
      var segEnd = s + playDur;
      var points = [[segStart, envelopeAt(clip, span, segStart)]];
      var fadeInEnd = span.start + clip.fadeIn;
      var fadeOutStart = span.end - clip.fadeOut;
      if (fadeInEnd > segStart && fadeInEnd < segEnd) {
        points.push([fadeInEnd, 1]);
      }
      if (fadeOutStart > segStart && fadeOutStart < segEnd) {
        points.push([fadeOutStart, 1]);
      }
      points.push([segEnd, envelopeAt(clip, span, segEnd)]);
      points.sort(function (a, b) { return a[0] - b[0]; });
      gainNode.gain.setValueAtTime(points[0][1] * base, when);
      for (var i = 1; i < points.length; i++) {
        gainNode.gain.linearRampToValueAtTime(
          points[i][1] * base, when + (points[i][0] - segStart));
      }

      try {
        src.start(when, contentOffset, playDur);
      } catch (err) {
        return;
      }
      try { src.stop(when + playDur + 0.05); } catch (err) { /* ignore */ }
      audio.scheduled.push({ source: src, gain: gainNode });
    });
  }

  function syncVideo() {
    var clip = core.videoClipAt(state.project, state.playhead);
    var media = (clip && !clip.placeholder && clip.mediaId)
      ? state.media[clip.mediaId] : null;
    if (!clip || !media) {
      el.monitorBlack.style.display = 'flex';
      el.monitorClipLabel.textContent = clip
        ? clip.name + ' \u2014 PLACEHOLDER, no media'
        : '';
      el.video.pause();
      state.activeVideoId = null;
      state.activeVideoUrl = null;
      if (audio.videoGain) { audio.videoGain.gain.value = 0; }
      return;
    }
    el.monitorBlack.style.display = 'none';
    el.monitorClipLabel.textContent = clip.name;
    var mapped = state.playhead - clip.start + clip.in;
    if (state.activeVideoId !== clip.id || state.activeVideoUrl !== media.objectURL) {
      el.video.src = media.objectURL;
      state.activeVideoId = clip.id;
      state.activeVideoUrl = media.objectURL;
      el.video.currentTime = clamp(mapped, 0, Math.max(0, media.duration - 0.05));
    } else if (Math.abs(el.video.currentTime - mapped) > 0.15) {
      el.video.currentTime = clamp(mapped, 0, Math.max(0, media.duration - 0.05));
    }
    if (state.playing) {
      var p = el.video.play();
      if (p && p.catch) { p.catch(function () { /* play interrupted, next frame retries */ }); }
    } else {
      el.video.pause();
    }
    if (audio.videoGain) {
      /* Decoded embedded audio is scheduled with the audio clips
       * (honoring offsetMs); the element route stays silent for it so
       * it is not heard twice. */
      var audible = core.isAudible(clip, state.project) && !media.buffer;
      var env = core.fadeEnvelope(clip, state.playhead - clip.start);
      audio.videoGain.gain.value = audible ? core.dbToGain(clip.gainDb) * env : 0;
    }
    if (audio.videoPan && audio.videoPan.pan) {
      audio.videoPan.pan.value = clip.pan;
    }
  }

  function analyserPeak(analyser) {
    var data = new Uint8Array(analyser.fftSize);
    analyser.getByteTimeDomainData(data);
    var peak = 0;
    for (var i = 0; i < data.length; i++) {
      var v = Math.abs(data[i] - 128) / 128;
      if (v > peak) { peak = v; }
    }
    return peak;
  }

  function updateMeters() {
    if (!audio.analyserL || !state.playing) {
      el.meterL.style.width = '0%';
      el.meterR.style.width = '0%';
      el.meterDb.textContent = '-\u221E dB';
      el.meterClip.hidden = true;
      return;
    }
    var peakL = analyserPeak(audio.analyserL);
    var peakR = analyserPeak(audio.analyserR);
    var peak = Math.max(peakL, peakR);
    var dbL = peakL > 0 ? 20 * Math.log10(peakL) : -60;
    var dbR = peakR > 0 ? 20 * Math.log10(peakR) : -60;
    el.meterL.style.width = clamp((dbL + 60) / 60 * 100, 0, 100) + '%';
    el.meterR.style.width = clamp((dbR + 60) / 60 * 100, 0, 100) + '%';
    el.meterDb.textContent = (peak > 0 ? (20 * Math.log10(peak)).toFixed(1) : '-\u221E') + ' dB';
    el.meterClip.hidden = peak < 0.98;
  }

  function tick(now) {
    if (!state.playing) { return; }
    var t = audio.clockTime + (now - audio.clockPerf) / 1000;
    var end = core.projectDuration(state.project);
    if (t >= end) {
      seek(end);
      pause();
      return;
    }
    state.playhead = t;
    updatePlayheadUI();
    syncVideo();
    updateMeters();
    audio.rafId = requestAnimationFrame(tick);
  }

  function play() {
    if (state.playing) {
      pause();
      return;
    }
    ensureAudioGraph();
    if (audio.ctx && audio.ctx.state === 'suspended') {
      audio.ctx.resume();
    }
    if (state.playhead >= core.projectDuration(state.project)) {
      state.playhead = 0;
    }
    scheduleAudioFrom(state.playhead);
    audio.clockPerf = performance.now();
    audio.clockTime = state.playhead;
    state.playing = true;
    renderTransport();
    syncVideo();
    audio.rafId = requestAnimationFrame(tick);
  }

  function pause() {
    if (!state.playing) { return; }
    state.playing = false;
    cancelAnimationFrame(audio.rafId);
    stopScheduled();
    el.video.pause();
    renderTransport();
    updateMeters();
  }

  function seek(t) {
    t = clamp(t, 0, core.projectDuration(state.project));
    state.playhead = t;
    if (state.playing) {
      stopScheduled();
      scheduleAudioFrom(t);
      audio.clockPerf = performance.now();
      audio.clockTime = t;
    }
    syncVideo();
    updatePlayheadUI();
  }

  function stepFrames(n) {
    seek(state.playhead + n / fps());
  }

  /* ---------- export / load ---------- */

  function downloadFile(name, content, mime) {
    var blob = new Blob([content], { type: mime });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function safeTitle() {
    var title = (state.project.title || 'project')
      .toLowerCase().replace(/[^a-z0-9-_]+/g, '-').replace(/^-+|-+$/g, '');
    return title || 'project';
  }

  function exportEDL() {
    var text = core.generateEDL(state.project);
    downloadFile(safeTitle() + '.edl', text, 'text/plain');
    setNotice('EDL exported \u2014 ' + state.project.clips.length + ' edits.');
  }

  function exportJSON() {
    var text = JSON.stringify(core.serializeProject(state.project), null, 2) + '\n';
    downloadFile(safeTitle() + '.ramen-show-time.json', text, 'application/json');
    setNotice('Project JSON exported \u2014 ' + state.project.clips.length + ' clips.');
  }

  function loadProjectFile(file) {
    var reader = new FileReader();
    reader.onload = function () {
      var data;
      try {
        data = JSON.parse(reader.result);
      } catch (err) {
        setNotice('Load failed: not a JSON file.');
        return;
      }
      var parsed = core.parseProject(data);
      if (!parsed.project) {
        setNotice('Load failed: ' + parsed.warnings.join('; '));
        return;
      }
      pause();
      state.project = parsed.project;
      state.selectedId = null;
      state.playhead = 0;
      state.activeVideoId = null;
      state.activeVideoUrl = null;
      el.video.removeAttribute('src');
      el.video.load();
      renderAll();
      syncVideo();
      var missing = state.project.clips.length;
      var msg = 'Project "' + state.project.title + '" loaded: ' +
        state.project.clips.length + ' clips, ' +
        state.project.markers.length + ' markers. ' +
        'All ' + missing + ' clips are placeholders \u2014 re-import the ' +
        'media files to re-link them; positions and parameters are kept.';
      if (parsed.warnings.length) {
        msg += ' Warnings: ' + parsed.warnings.join('; ');
      }
      setNotice(msg);
    };
    reader.onerror = function () {
      setNotice('Load failed: could not read the file.');
    };
    reader.readAsText(file);
  }

  /* ---------- normalize ---------- */

  function normalizeSelected() {
    var clip = findClip(state.selectedId);
    if (!clip) { return; }
    var media = state.media[clip.mediaId];
    if (!media || !media.buffer) { return; }
    var peak = 0;
    for (var i = 0; i < media.peaks.length; i++) {
      if (media.peaks[i] > peak) { peak = media.peaks[i]; }
    }
    if (peak <= 0) {
      setNotice('Normalize: "' + clip.name + '" is silent (peak 0).');
      return;
    }
    var gain = -1 - 20 * Math.log10(peak);
    gain = clamp(gain, core.GAIN_MIN, core.GAIN_MAX);
    updateClip(clip.id, function (c) {
      var next = core.makeClip(c);
      next.gainDb = gain;
      return next;
    });
    renderAll();
    setNotice('Normalized "' + clip.name + '": peak ' + peak.toFixed(2) +
      ' \u2192 gain ' + gain.toFixed(1) + ' dB.');
  }

  /* ---------- init and wiring ---------- */

  function init() {
    if (!core) {
      document.getElementById('notice').textContent =
        'timeline-core.js failed to load. Open index.html together with timeline-core.js and app.js.';
      return;
    }

    el.notice = $('notice');
    el.projectTitle = $('project-title');
    el.fpsSelect = $('fps-select');
    el.zoomSlider = $('zoom-slider');
    el.zoomReadout = $('zoom-readout');
    el.btnSnap = $('btn-snap');
    el.btnPlay = $('btn-play');
    el.playheadReadout = $('playhead-readout');
    el.durationReadout = $('duration-readout');
    el.monitorTc = $('monitor-tc');
    el.video = $('preview-video');
    el.monitorBlack = $('monitor-black');
    el.monitorClipLabel = $('monitor-clip-label');
    el.meterL = $('meter-l');
    el.meterR = $('meter-r');
    el.meterDb = $('meter-db');
    el.meterClip = $('meter-clip');
    el.inspectorForm = $('inspector-form');
    el.inspectorEmpty = $('inspector-empty');
    el.inspName = $('insp-name');
    el.inspMedia = $('insp-media');
    el.inspTrack = $('insp-track');
    el.inspStart = $('insp-start');
    el.inspStartTc = $('insp-start-tc');
    el.inspIn = $('insp-in');
    el.inspOut = $('insp-out');
    el.inspDuration = $('insp-duration');
    el.inspGain = $('insp-gain');
    el.inspGainNum = $('insp-gain-num');
    el.inspFadeIn = $('insp-fadein');
    el.inspFadeOut = $('insp-fadeout');
    el.inspPan = $('insp-pan');
    el.inspPanReadout = $('insp-pan-readout');
    el.inspOffset = $('insp-offset');
    el.btnMute = $('btn-mute');
    el.btnSolo = $('btn-solo');
    el.btnNormalize = $('btn-normalize');
    el.inspNote = $('insp-note');
    el.binDrop = $('bin-drop');
    el.fileInput = $('file-input');
    el.binList = $('bin-list');
    el.rulerScroll = $('ruler-scroll');
    el.rulerInner = $('ruler-inner');
    el.rulerCanvas = $('ruler-canvas');
    el.markersLayer = $('markers-layer');
    el.rulerPlayhead = $('ruler-playhead');
    el.lanesScroll = $('lanes-scroll');
    el.lanesInner = $('lanes-inner');
    el.lanesPlayhead = $('lanes-playhead');
    el.lanes = {
      V1: $('lane-V1'),
      A1: $('lane-A1'),
      A2: $('lane-A2')
    };
    el.projectInput = $('project-input');

    state.project = core.newProject();

    /* Toolbar. */
    el.projectTitle.addEventListener('change', function () {
      state.project.title = el.projectTitle.value || 'Untitled';
      renderTransport();
    });
    el.fpsSelect.addEventListener('change', function () {
      state.project.fps = parseInt(el.fpsSelect.value, 10);
      renderAll();
      syncVideo();
    });
    el.zoomSlider.addEventListener('input', function () {
      state.pxPerSec = parseInt(el.zoomSlider.value, 10);
      renderTransport();
      renderTimeline();
    });
    el.btnSnap.addEventListener('click', function () {
      state.snapOn = !state.snapOn;
      renderTransport();
      setNotice('Snap ' + (state.snapOn ? 'ON' : 'OFF') + '. Typed Start values always bypass snap.');
    });
    $('btn-start').addEventListener('click', function () { seek(0); });
    $('btn-end').addEventListener('click', function () {
      seek(core.projectDuration(state.project));
    });
    $('btn-back1').addEventListener('click', function () { stepFrames(-1); });
    $('btn-fwd1').addEventListener('click', function () { stepFrames(1); });
    $('btn-back10').addEventListener('click', function () { stepFrames(-10); });
    $('btn-fwd10').addEventListener('click', function () { stepFrames(10); });
    el.btnPlay.addEventListener('click', play);
    $('btn-split').addEventListener('click', splitAtPlayhead);
    $('btn-duplicate').addEventListener('click', duplicateSelected);
    $('btn-delete').addEventListener('click', function () {
      if (state.selectedId) { deleteClip(state.selectedId); }
      else { setNotice('Delete: no clip selected.'); }
    });
    $('btn-setin').addEventListener('click', function () { setInOut('in'); });
    $('btn-setout').addEventListener('click', function () { setInOut('out'); });
    $('btn-marker').addEventListener('click', function () {
      state.project.markers.push({ id: uid('marker'), time: state.playhead });
      renderTimeline();
      setNotice('Marker added at ' + core.formatTimecode(state.playhead, fps()) + '.');
    });
    $('btn-import').addEventListener('click', function () { el.fileInput.click(); });
    $('btn-edl').addEventListener('click', exportEDL);
    $('btn-json').addEventListener('click', exportJSON);
    $('btn-load').addEventListener('click', function () { el.projectInput.click(); });

    /* Inspector. */
    el.inspTrack.addEventListener('change', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      updateClip(clip.id, function (c) {
        var next = core.makeClip(c);
        next.track = el.inspTrack.value;
        return next;
      });
      renderAll();
    });
    el.inspStart.addEventListener('change', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      var t = core.parseTimeInput(el.inspStart.value, fps());
      if (t === null || t < 0) {
        setNotice('Start not understood: type seconds (1.500) or timecode (00:00:01:15).');
        renderInspector();
        return;
      }
      updateClip(clip.id, function (c) { return core.setStart(c, t); });
      renderAll();
      setNotice('Start set to ' + core.formatSeconds(t) + 's exactly (snap bypassed).');
    });
    el.inspIn.addEventListener('change', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      var v = parseFloat(el.inspIn.value);
      if (!isFinite(v)) { renderInspector(); return; }
      updateClip(clip.id, function (c) {
        var next = core.makeClip(c);
        next.in = clamp(v, 0, c.out - 1 / fps());
        return next;
      });
      renderAll();
    });
    el.inspOut.addEventListener('change', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      var v = parseFloat(el.inspOut.value);
      if (!isFinite(v)) { renderInspector(); return; }
      updateClip(clip.id, function (c) {
        var next = core.makeClip(c);
        next.out = clamp(v, c.in + 1 / fps(), c.sourceDuration || v);
        return next;
      });
      renderAll();
    });
    el.inspGain.addEventListener('input', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      var v = parseFloat(el.inspGain.value);
      el.inspGainNum.value = String(v);
      updateClip(clip.id, function (c) {
        var next = core.makeClip(c);
        next.gainDb = v;
        return next;
      });
    });
    el.inspGainNum.addEventListener('change', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      var v = parseFloat(el.inspGainNum.value);
      if (!isFinite(v)) { renderInspector(); return; }
      v = clamp(v, core.GAIN_MIN, core.GAIN_MAX);
      updateClip(clip.id, function (c) {
        var next = core.makeClip(c);
        next.gainDb = v;
        return next;
      });
      renderInspector();
    });
    el.inspFadeIn.addEventListener('change', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      var v = Math.max(0, parseFloat(el.inspFadeIn.value) || 0);
      updateClip(clip.id, function (c) {
        var next = core.makeClip(c);
        next.fadeIn = v;
        return next;
      });
      renderInspector();
    });
    el.inspFadeOut.addEventListener('change', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      var v = Math.max(0, parseFloat(el.inspFadeOut.value) || 0);
      updateClip(clip.id, function (c) {
        var next = core.makeClip(c);
        next.fadeOut = v;
        return next;
      });
      renderInspector();
    });
    el.inspPan.addEventListener('input', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      var v = parseFloat(el.inspPan.value);
      updatePanReadout(v);
      updateClip(clip.id, function (c) {
        var next = core.makeClip(c);
        next.pan = v;
        return next;
      });
    });
    el.inspOffset.addEventListener('change', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      var v = parseInt(el.inspOffset.value, 10);
      if (!isFinite(v)) { renderInspector(); return; }
      updateClip(clip.id, function (c) {
        var next = core.makeClip(c);
        next.offsetMs = v;
        return next;
      });
      renderInspector();
    });
    el.btnMute.addEventListener('click', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      updateClip(clip.id, function (c) {
        var next = core.makeClip(c);
        next.muted = !c.muted;
        return next;
      });
      renderAll();
      if (state.playing) { seek(state.playhead); }
    });
    el.btnSolo.addEventListener('click', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      updateClip(clip.id, function (c) {
        var next = core.makeClip(c);
        next.solo = !c.solo;
        return next;
      });
      renderAll();
      if (state.playing) { seek(state.playhead); }
    });
    el.btnNormalize.addEventListener('click', normalizeSelected);
    $('btn-nudge-back-s').addEventListener('click', function () { nudgeSelected(-1); });
    $('btn-nudge-back-f').addEventListener('click', function () { nudgeSelected(-1 / fps()); });
    $('btn-nudge-fwd-f').addEventListener('click', function () { nudgeSelected(1 / fps()); });
    $('btn-nudge-fwd-s').addEventListener('click', function () { nudgeSelected(1); });
    $('btn-start-playhead').addEventListener('click', function () {
      var clip = findClip(state.selectedId);
      if (!clip) { return; }
      updateClip(clip.id, function (c) { return core.setStart(c, state.playhead); });
      renderAll();
    });

    /* Import. */
    el.fileInput.addEventListener('change', function () {
      handleFiles(el.fileInput.files);
      el.fileInput.value = '';
    });
    el.binDrop.addEventListener('dragover', function (e) {
      e.preventDefault();
      el.binDrop.classList.add('drag-over');
    });
    el.binDrop.addEventListener('dragleave', function () {
      el.binDrop.classList.remove('drag-over');
    });
    el.binDrop.addEventListener('drop', function (e) {
      e.preventDefault();
      el.binDrop.classList.remove('drag-over');
      handleFiles(e.dataTransfer.files);
    });
    el.projectInput.addEventListener('change', function () {
      if (el.projectInput.files.length) {
        loadProjectFile(el.projectInput.files[0]);
      }
      el.projectInput.value = '';
    });

    /* Ruler scrub. */
    el.rulerInner.addEventListener('pointerdown', function (e) {
      if (e.target.closest('.marker')) { return; }
      if (e.button !== 0) { return; }
      var rect = el.rulerInner.getBoundingClientRect();
      var timeFromEvent = function (ev) {
        return Math.max(0, (ev.clientX - rect.left) / state.pxPerSec);
      };
      seek(timeFromEvent(e));
      var onMove = function (ev) { seek(timeFromEvent(ev)); };
      var onUp = function () {
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
      };
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
    });

    /* Lane background click seeks; lane drops place media. */
    Object.keys(el.lanes).forEach(function (track) {
      var lane = el.lanes[track];
      lane.addEventListener('pointerdown', function (e) {
        if (e.target !== lane) { return; }
        var rect = lane.getBoundingClientRect();
        seek(Math.max(0, (e.clientX - rect.left) / state.pxPerSec));
        state.selectedId = null;
        renderTimeline();
        renderInspector();
      });
      lane.addEventListener('dragover', function (e) {
        if (!e.dataTransfer.types || Array.prototype.indexOf.call(e.dataTransfer.types, 'text/media-id') < 0) {
          return;
        }
        e.preventDefault();
        lane.classList.add('drop-target');
      });
      lane.addEventListener('dragleave', function () {
        lane.classList.remove('drop-target');
      });
      lane.addEventListener('drop', function (e) {
        e.preventDefault();
        lane.classList.remove('drop-target');
        var mediaId = e.dataTransfer.getData('text/media-id');
        var media = state.media[mediaId];
        if (!media) { return; }
        if (!trackMatchesKind(track, media.kind)) {
          setNotice('Cannot drop ' + media.kind + ' media on ' + track + '.');
          return;
        }
        var rect = lane.getBoundingClientRect();
        var start = Math.max(0, (e.clientX - rect.left) / state.pxPerSec);
        if (state.snapOn) {
          start = Math.max(0, core.snapTime(start, {
            fps: fps(),
            playhead: state.playhead,
            markers: state.project.markers.map(function (m) { return m.time; }),
            edges: core.neighborEdges(state.project, track, null),
            threshold: clamp(8 / state.pxPerSec, 0.05, 0.5)
          }).time);
        }
        var clip = core.makeClip({
          id: uid('clip'), track: track, name: media.name, kind: media.kind,
          fileName: media.fileName, mediaId: media.id,
          sourceDuration: media.duration, in: 0, out: media.duration, start: start
        });
        state.project.clips.push(clip);
        state.selectedId = clip.id;
        renderAll();
        setNotice('Placed "' + media.name + '" on ' + track + ' at ' +
          core.formatTimecode(start, fps()) + '.');
      });
    });

    /* Keep the ruler scrolled with the lanes. */
    el.lanesScroll.addEventListener('scroll', function () {
      el.rulerScroll.scrollLeft = el.lanesScroll.scrollLeft;
    });

    /* Space bar toggles playback when the focus is not in a field. */
    document.addEventListener('keydown', function (e) {
      if (e.key !== ' ') { return; }
      var tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'select' || tag === 'textarea' || tag === 'button') {
        return;
      }
      e.preventDefault();
      play();
    });

    renderAll();
    renderBin();
    syncVideo();
    updateMeters();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
