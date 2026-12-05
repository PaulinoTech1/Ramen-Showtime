/* Ramen Show time - timeline core.
 *
 * PURE LOGIC ONLY: no DOM access, no browser APIs, no I/O. This file
 * loads under node (for tests) and in the browser as a classic script
 * (no modules). It exposes its API as globalThis.RamenTimelineCore
 * and, when a CommonJS loader is present, as module.exports.
 *
 * Clip model (all times in seconds unless noted):
 *   id             string, unique within the project
 *   track          "V1" | "A1" | "A2"
 *   name           string, display name
 *   kind           "video" | "audio"
 *   fileName       string | null, original file name (used to re-link
 *                  media after a project JSON reload)
 *   mediaId        string | null, runtime link to imported media
 *   sourceDuration number, full length of the source media
 *   in             number, source trim-in point
 *   out            number, source trim-out point (out > in)
 *   start          number, timeline position, millisecond precision
 *   gainDb         number, -60 .. +12
 *   fadeIn         number, seconds >= 0
 *   fadeOut        number, seconds >= 0
 *   pan            number, -1 (left) .. +1 (right)
 *   muted          boolean
 *   solo           boolean
 *   offsetMs       number, shifts the clip's audio relative to its
 *                  timeline position (milliseconds, may be negative);
 *                  applies to audio clips and to video clips' decoded
 *                  embedded audio
 *   placeholder    boolean, true when no media is linked
 */

(function (root, factory) {
  'use strict';
  var api = factory();
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  root.RamenTimelineCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var FPS_CHOICES = [24, 30, 60];
  var TRACKS = ['V1', 'A1', 'A2'];
  var GAIN_MIN = -60;
  var GAIN_MAX = 12;
  var DEFAULT_SNAP_THRESHOLD = 0.12;

  function pad2(n) {
    return (n < 10 ? '0' : '') + String(n);
  }

  function isFiniteNumber(v) {
    return typeof v === 'number' && isFinite(v);
  }

  function clamp(v, lo, hi) {
    if (v < lo) { return lo; }
    if (v > hi) { return hi; }
    return v;
  }

  function frameDuration(fps) {
    return 1 / fps;
  }

  /* Format seconds as HH:MM:SS:FF at the given fps. Frames round to
   * the nearest frame boundary. */
  function formatTimecode(seconds, fps) {
    if (!isFiniteNumber(seconds) || seconds < 0) { seconds = 0; }
    fps = FPS_CHOICES.indexOf(fps) >= 0 ? fps : 30;
    var totalFrames = Math.round(seconds * fps);
    var ff = totalFrames % fps;
    var totalSeconds = Math.floor(totalFrames / fps);
    var ss = totalSeconds % 60;
    var mm = Math.floor(totalSeconds / 60) % 60;
    var hh = Math.floor(totalSeconds / 3600);
    return pad2(hh) + ':' + pad2(mm) + ':' + pad2(ss) + ':' + pad2(ff);
  }

  /* Parse HH:MM:SS:FF at the given fps. Returns seconds, or null when
   * the text is not a valid timecode (including a frame field >= fps). */
  function parseTimecode(text, fps) {
    if (typeof text !== 'string') { return null; }
    fps = FPS_CHOICES.indexOf(fps) >= 0 ? fps : 30;
    var m = /^(\d+):([0-5]?\d):([0-5]?\d):(\d+)$/.exec(text.trim());
    if (!m) { return null; }
    var ff = parseInt(m[4], 10);
    if (ff >= fps) { return null; }
    return (parseInt(m[1], 10) * 3600) +
      (parseInt(m[2], 10) * 60) +
      parseInt(m[3], 10) + ff / fps;
  }

  /* Parse a time field that accepts either plain seconds ("1.500") or
   * a timecode ("00:00:01:15"). Returns seconds, or null. */
  function parseTimeInput(text, fps) {
    if (typeof text !== 'string') { return null; }
    var trimmed = text.trim();
    if (/^-?\d+(\.\d+)?$/.test(trimmed)) {
      var seconds = parseFloat(trimmed);
      return isFinite(seconds) ? seconds : null;
    }
    return parseTimecode(trimmed, fps);
  }

  function formatSeconds(seconds) {
    if (!isFiniteNumber(seconds)) { return '0.000'; }
    return seconds.toFixed(3);
  }

  /* Snap a time to the nearest candidate within the threshold.
   * options: { fps, playhead (number|null), markers (number[]),
   *            edges (number[]), threshold (seconds) }
   * Candidates are the playhead, markers, and neighbor clip edges.
   * When one of those is within the threshold, the nearest one wins:
   * meaningful targets take priority over the frame grid, or the
   * playhead and edges would almost never win (a frame boundary is
   * always within half a frame). When no target is in range, the
   * result is the nearest frame boundary, so snap-on stays
   * frame-aligned.
   * Returns { time, snappedTo } where snappedTo is one of
   * "frame" | "playhead" | "marker" | "edge". */
  function snapTime(t, options) {
    options = options || {};
    var fps = FPS_CHOICES.indexOf(options.fps) >= 0 ? options.fps : 30;
    var threshold = isFiniteNumber(options.threshold)
      ? options.threshold : DEFAULT_SNAP_THRESHOLD;
    var frameTime = Math.round(t * fps) / fps;
    var best = null;
    function consider(candidate, kind, rank) {
      if (!isFiniteNumber(candidate)) { return; }
      var dist = Math.abs(candidate - t);
      if (dist > threshold) { return; }
      if (!best || dist < best.dist - 1e-9 ||
        (Math.abs(dist - best.dist) <= 1e-9 && rank < best.rank)) {
        best = { time: candidate, dist: dist, kind: kind, rank: rank };
      }
    }
    if (isFiniteNumber(options.playhead)) { consider(options.playhead, 'playhead', 0); }
    (options.markers || []).forEach(function (m) { consider(m, 'marker', 1); });
    (options.edges || []).forEach(function (e) { consider(e, 'edge', 2); });
    if (best) {
    

  return { time: best.time, snappedTo: best.kind };
    }
    return { time: frameTime, snappedTo: 'frame' };
  }

  /* ---- clip math ---- */

  function clipDuration(clip) {
    return clip.out - clip.in;
  }

  function clipEnd(clip) {
    return clip.start + clipDuration(clip);
  }

  function minClipDuration(fps) {
    return frameDuration(FPS_CHOICES.indexOf(fps) >= 0 ? fps : 30);
  }

  /* Move the clip's left edge to newStart, keeping the timeline end
   * fixed: in shifts by the same amount. Clamped so in stays >= 0
   * and the clip keeps at least one frame of duration. */
  function trimLeft(clip, newStart, fps) {
    var end = clipEnd(clip);
    var minDur = minClipDuration(fps);
    var lo = clip.start - clip.in;
    var hi = end - minDur;
    var start = clamp(newStart, lo, hi);
    var next = shallowCopy(clip);
    next.in = clip.in + (start - clip.start);
    next.start = start;
    return next;
  }

  /* Move the clip's right edge to newEnd: out shifts. Clamped so out
   * stays <= sourceDuration and the clip keeps at least one frame. */
  function trimRight(clip, newEnd, fps) {
    var minDur = minClipDuration(fps);
    var lo = clip.start + minDur;
    var hi = clip.start + (clip.sourceDuration - clip.in);
    var end = clamp(newEnd, lo, hi);
    var next = shallowCopy(clip);
    next.out = clip.in + (end - clip.start);
    return next;
  }

  /* Split a clip at a timeline time strictly inside it.
   * Returns [left, right] or null when the time is outside the clip.
   * The right part starts exactly where the left part ends:
   * right.start === left.start + left duration. */
  function splitClip(clip, atTime, newId) {
    if (!(atTime > clip.start && atTime < clipEnd(clip))) { return null; }
    var left = shallowCopy(clip);
    left.out = clip.in + (atTime - clip.start);
    var right = shallowCopy(clip);
    right.id = newId;
    right.in = left.out;
    right.out = clip.out;
    right.start = atTime;
    return [left, right];
  }

  /* Duplicate a clip, placing the copy immediately after the
   * original: copy.start === original.start + original duration. */
  function duplicateClip(clip, newId) {
    var copy = shallowCopy(clip);
    copy.id = newId;
    copy.start = clipEnd(clip);
    return copy;
  }

  /* Set a clip's start directly (typed values bypass snap exactly). */
  function setStart(clip, newStart) {
    var next = shallowCopy(clip);
    next.start = Math.max(0, newStart);
    return next;
  }

  /* Nudge a clip by delta seconds. When snap is on, the result is
   * snapped with the given snap options; otherwise it moves exactly.
   * A snap result that does not move past the original start in the
   * nudge direction (e.g. the edge the clip already sits on, or a
   * playhead parked on it) would undo the nudge, so it is rejected in
   * favor of the frame grid. */
  function nudgeClip(clip, delta, options) {
    var target = Math.max(0, clip.start + delta);
    if (options && options.snapOn) {
      var fps = FPS_CHOICES.indexOf(options.fps) >= 0 ? options.fps : 30;
      var snapped = Math.max(0, snapTime(target, options).time);
      var progressed = function (t) {
        return delta > 0 ? t > clip.start + 1e-9 : t < clip.start - 1e-9;
      };
      if (!progressed(snapped)) {
        snapped = Math.max(0, Math.round(target * fps) / fps);
        if (!progressed(snapped)) { snapped = target; }
      }
      target = snapped;
    }
    return setStart(clip, target);
  }

  function shallowCopy(clip) {
    var copy = {};
    Object.keys(clip).forEach(function (k) { copy[k] = clip[k]; });
    return copy;
  }

  function makeClip(fields) {
    var clip = {
      id: fields.id,
      track: fields.track || 'V1',
      name: fields.name || 'Clip',
      kind: fields.kind || 'video',
      fileName: fields.fileName || null,
      mediaId: fields.mediaId || null,
      sourceDuration: fields.sourceDuration || 0,
      in: fields.in || 0,
      out: (typeof fields.out === 'number') ? fields.out : (fields.sourceDuration || 0),
      start: fields.start || 0,
      gainDb: (typeof fields.gainDb === 'number') ? fields.gainDb : 0,
      fadeIn: fields.fadeIn || 0,
      fadeOut: fields.fadeOut || 0,
      pan: fields.pan || 0,
      muted: !!fields.muted,
      solo: !!fields.solo,
      offsetMs: fields.offsetMs || 0,
      placeholder: !!fields.placeholder
    };
    return normalizeClip(clip, 30).clip;
  }

  /* Clamp and repair a clip's fields. Returns { clip, warnings }. */
  function normalizeClip(raw, fps) {
    var warnings = [];
    var clip = shallowCopy(raw || {});
    if (typeof clip.id !== 'string' || !clip.id) {
      clip.id = 'clip-' + Math.floor(Math.random() * 1e9);
      warnings.push('clip given a generated id');
    }
    if (TRACKS.indexOf(clip.track) < 0) {
      clip.track = clip.kind === 'audio' ? 'A1' : 'V1';
      warnings.push('clip ' + clip.id + ': unknown track, reset to ' + clip.track);
    }
    if (clip.kind !== 'video' && clip.kind !== 'audio') {
      clip.kind = clip.track === 'V1' ? 'video' : 'audio';
      warnings.push('clip ' + clip.id + ': unknown kind, reset to ' + clip.kind);
    }
    if (clip.kind === 'video' && clip.track !== 'V1') {
      clip.track = 'V1';
      warnings.push('clip ' + clip.id + ': video moved to V1');
    }
    if (clip.kind === 'audio' && clip.track === 'V1') {
      clip.track = 'A1';
      warnings.push('clip ' + clip.id + ': audio moved to A1');
    }
    if (typeof clip.name !== 'string' || !clip.name) { clip.name = 'Clip'; }
    if (!isFiniteNumber(clip.sourceDuration) || clip.sourceDuration < 0) {
      clip.sourceDuration = 0;
    }
    if (!isFiniteNumber(clip.in) || clip.in < 0) { clip.in = 0; }
    if (!isFiniteNumber(clip.out) || clip.out <= clip.in) {
      clip.out = Math.max(clip.in + minClipDuration(fps), clip.in);
    }
    if (clip.out > clip.sourceDuration && clip.sourceDuration > 0) {
      clip.out = clip.sourceDuration;
      if (clip.out <= clip.in) { clip.in = Math.max(0, clip.out - minClipDuration(fps)); }
    }
    if (!isFiniteNumber(clip.start) || clip.start < 0) { clip.start = 0; }
    if (!isFiniteNumber(clip.gainDb)) { clip.gainDb = 0; }
    clip.gainDb = clamp(clip.gainDb, GAIN_MIN, GAIN_MAX);
    if (!isFiniteNumber(clip.fadeIn) || clip.fadeIn < 0) { clip.fadeIn = 0; }
    if (!isFiniteNumber(clip.fadeOut) || clip.fadeOut < 0) { clip.fadeOut = 0; }
    if (!isFiniteNumber(clip.pan)) { clip.pan = 0; }
    clip.pan = clamp(clip.pan, -1, 1);
    if (!isFiniteNumber(clip.offsetMs)) { clip.offsetMs = 0; }
    clip.muted = !!clip.muted;
    clip.solo = !!clip.solo;
    clip.placeholder = !!clip.placeholder;
    clip.fileName = (typeof clip.fileName === 'string' && clip.fileName) ? clip.fileName : null;
    clip.mediaId = (typeof clip.mediaId === 'string' && clip.mediaId) ? clip.mediaId : null;
    return { clip: clip, warnings: warnings };
  }

  /* Timeline length: the latest clip end, or 0 for an empty project. */
  function projectDuration(project) {
    var end = 0;
    (project.clips || []).forEach(function (c) {
      end = Math.max(end, clipEnd(c));
    });
    return end;
  }

  /* Neighbor edges on one track, excluding one clip: every other
   * clip's start and end. Used as snap candidates. */
  function neighborEdges(project, track, excludeId) {
    var edges = [];
    (project.clips || []).forEach(function (c) {
      if (c.track !== track || c.id === excludeId) { return; }
      edges.push(c.start);
      edges.push(clipEnd(c));
    });
    return edges;
  }

  /* Clips on a track that cover a timeline time. */
  function clipsAt(project, track, time) {
    return (project.clips || []).filter(function (c) {
      return c.track === track && time >= c.start && time < clipEnd(c);
    });
  }

  /* The video clip visible at a time: the covering V1 clip with the
   * greatest start (the topmost on overlap), or null in a gap. */
  function videoClipAt(project, time) {
    var covering = clipsAt(project, 'V1', time);
    if (!covering.length) { return null; }
    covering.sort(function (a, b) { return b.start - a.start; });
    return covering[0];
  }

  /* Gain envelope multiplier (0..1) for a position inside a clip,
   * from its fade in/out. position is seconds from the clip start. */
  function fadeEnvelope(clip, position) {
    var dur = clipDuration(clip);
    var env = 1;
    if (clip.fadeIn > 0 && position < clip.fadeIn) {
      env = Math.min(env, position / clip.fadeIn);
    }
    if (clip.fadeOut > 0 && position > dur - clip.fadeOut) {
      env = Math.min(env, Math.max(0, (dur - position) / clip.fadeOut));
    }
    return clamp(env, 0, 1);
  }

  function dbToGain(db) {
    if (db <= GAIN_MIN) { return 0; }
    return Math.pow(10, db / 20);
  }

  /* Whether a clip is audible: not muted, and either no clip in the
   * project is soloed or this clip is soloed. */
  function isAudible(clip, project) {
    if (clip.muted) { return false; }
    var anySolo = (project.clips || []).some(function (c) { return c.solo; });
    if (anySolo && !clip.solo) { return false; }
    return true;
  }

  /* Effective audio placement of a clip: offsetMs shifts its audio
   * relative to its timeline position. */
  function audioSpan(clip) {
    var shift = clip.offsetMs / 1000;
    return { start: clip.start + shift, end: clipEnd(clip) + shift };
  }

  /* Buffer-playback plan for one clip's audio, starting from timeline
   * time t0. Kind-agnostic: audio clips and video clips (embedded
   * audio) are planned the same way, so offsetMs applies to both.
   * bufferDuration is the decoded audio length; projectEnd clamps the
   * end. Returns { delay, offset, duration, segStart } in seconds (wait
   * from t0, position in the buffer, play length, timeline time the
   * sound starts), or null when nothing is audible from t0. */
  function audioPlan(clip, t0, bufferDuration, projectEnd) {
    var span = audioSpan(clip);
    var s = Math.max(t0, span.start);
    var e = Math.min(span.end, projectEnd);
    if (e - s < 0.005) { return null; }
    var offset = (s - span.start) + clip.in;
    if (offset >= bufferDuration) { return null; }
    var duration = Math.min(e - s, bufferDuration - offset);
    if (duration < 0.005) { return null; }
    return { delay: Math.max(0, s - t0), offset: offset, duration: duration, segStart: s };
  }

  /* Clips whose audio plays from a decoded buffer: any audible,
   * non-placeholder clip for which hasBuffer(clip) is true. That covers
   * audio clips and video clips whose embedded audio decoded on import.
   * A video clip without a decoded buffer plays its audio through the
   * media element instead (where offsetMs cannot apply). */
  function bufferAudioClips(project, hasBuffer) {
    return (project.clips || []).filter(function (c) {
      return !c.placeholder && !!hasBuffer(c) && isAudible(c, project);
    });
  }

  /* ---- EDL ---- */

  function edlLine(index, clip, fps) {
    var startTc = formatTimecode(clip.start, fps);
    var endTc = formatTimecode(clipEnd(clip), fps);
    var gain = (clip.gainDb >= 0 ? '+' : '') + clip.gainDb.toFixed(1) + ' dB';
    var parts = [
      String(index).padStart(3, '0'),
      clip.track,
      '"' + clip.name + '"',
      clip.placeholder ? '[PLACEHOLDER]' : '[MEDIA]',
      startTc + ' (' + formatSeconds(clip.start) + 's)',
      '->',
      endTc + ' (' + formatSeconds(clipEnd(clip)) + 's)',
      'SRC IN ' + formatSeconds(clip.in) + ' OUT ' + formatSeconds(clip.out),
      'GAIN ' + gain,
      'FADE IN ' + clip.fadeIn.toFixed(2) + 's OUT ' + clip.fadeOut.toFixed(2) + 's'
    ];
    return parts.join('  ');
  }

  /* Human-readable edit decision list: one edit per line, sorted by
   * track (V1, A1, A2) then timeline start. */
  function generateEDL(project) {
    var fps = FPS_CHOICES.indexOf(project.fps) >= 0 ? project.fps : 30;
    var lines = [];
    lines.push('RAMEN SHOW TIME - EDIT DECISION LIST');
    lines.push('Title: ' + (project.title || 'Untitled'));
    lines.push('FPS: ' + fps + ' (NON-DROP FRAME)');
    lines.push('Timeline duration: ' + formatSeconds(projectDuration(project)) + 's');
    lines.push('');
    var sorted = (project.clips || []).slice().sort(function (a, b) {
      var ta = TRACKS.indexOf(a.track);
      var tb = TRACKS.indexOf(b.track);
      if (ta !== tb) { return ta - tb; }
      return a.start - b.start;
    });
    sorted.forEach(function (clip, i) {
      lines.push(edlLine(i + 1, clip, fps));
    });
    lines.push('');
    lines.push('Edits: ' + sorted.length);
    return lines.join('\n') + '\n';
  }

  /* ---- project JSON ---- */

  function serializeProject(project) {
    var fps = FPS_CHOICES.indexOf(project.fps) >= 0 ? project.fps : 30;
    return {
      app: 'ramen-show-time',
      version: 1,
      title: project.title || 'Untitled',
      fps: fps,
      markers: (project.markers || []).map(function (m) {
        return { id: m.id, time: m.time };
      }),
      clips: (project.clips || []).map(function (c) {
        return {
          id: c.id,
          track: c.track,
          name: c.name,
          kind: c.kind,
          fileName: c.fileName || null,
          sourceDuration: c.sourceDuration,
          in: c.in,
          out: c.out,
          start: c.start,
          timelineStart: c.start,
          startTC: formatTimecode(c.start, fps),
          duration: clipDuration(c),
          gainDb: c.gainDb,
          fadeIn: c.fadeIn,
          fadeOut: c.fadeOut,
          pan: c.pan,
          muted: c.muted,
          solo: c.solo,
          offsetMs: c.offsetMs,
          placeholder: c.placeholder
        };
      })
    };
  }

  /* Parse and validate a project object (already JSON-parsed).
   * Media links never survive: every clip comes back as a
   * placeholder keeping its position and parameters. Media is
   * re-linked by importing the file of the same name.
   * Returns { project, warnings }. */
  function parseProject(data) {
    var warnings = [];
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      return { project: null, warnings: ['not a project object'] };
    }
    var fps = FPS_CHOICES.indexOf(data.fps) >= 0 ? data.fps : 30;
    if (data.fps !== fps) { warnings.push('fps reset to ' + fps); }
    var markers = [];
    (Array.isArray(data.markers) ? data.markers : []).forEach(function (m, i) {
      if (m && isFiniteNumber(m.time) && m.time >= 0) {
        markers.push({ id: (typeof m.id === 'string' && m.id) ? m.id : 'marker-' + i, time: m.time });
      } else {
        warnings.push('marker ' + i + ' dropped (bad time)');
      }
    });
    var clips = [];
    (Array.isArray(data.clips) ? data.clips : []).forEach(function (raw) {
      var normalized = normalizeClip(raw, fps);
      warnings = warnings.concat(normalized.warnings);
      normalized.clip.placeholder = true;
      normalized.clip.mediaId = null;
      clips.push(normalized.clip);
    });
    var project = {
      title: (typeof data.title === 'string' && data.title) ? data.title : 'Untitled',
      fps: fps,
      markers: markers,
      clips: clips
    };
    return { project: project, warnings: warnings };
  }

  /* The three starter placeholders, pre-laid on V1. */
  function defaultPlaceholders() {
    return [
      makeClip({ id: 'placeholder-depths', track: 'V1', name: 'Depths of Darkness',
        kind: 'video', sourceDuration: 10, in: 0, out: 10, start: 0, placeholder: true }),
      makeClip({ id: 'placeholder-entrance', track: 'V1', name: 'Golden Entrance',
        kind: 'video', sourceDuration: 10, in: 0, out: 10, start: 10, placeholder: true }),
      makeClip({ id: 'placeholder-geno', track: 'V1', name: 'Geno',
        kind: 'video', sourceDuration: 10, in: 0, out: 10, start: 20, placeholder: true })
    ];
  }

  function newProject() {
    return {
      title: 'Untitled',
      fps: 30,
      markers: [],
      clips: defaultPlaceholders()
    };
  }


  /* ---- undo / redo history ---- */

  function cloneState(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function createHistory(initialState, limit) {
    return {
      past: [],
      present: cloneState(initialState),
      future: [],
      limit: (typeof limit === 'number' && limit > 0) ? Math.floor(limit) : 50
    };
  }

  function pushHistory(history, nextState) {
    var nextJson = JSON.stringify(nextState);
    if (nextJson === JSON.stringify(history.present)) {
      return history;
    }
    var past = history.past.concat([cloneState(history.present)]);
    if (past.length > history.limit) {
      past = past.slice(past.length - history.limit);
    }
    return {
      past: past,
      present: JSON.parse(nextJson),
      future: [],
      limit: history.limit
    };
  }

  function undoHistory(history) {
    if (!history.past.length) { return history; }
    var prev = history.past[history.past.length - 1];
    return {
      past: history.past.slice(0, history.past.length - 1),
      present: cloneState(prev),
      future: [cloneState(history.present)].concat(history.future),
      limit: history.limit
    };
  }

  function redoHistory(history) {
    if (!history.future.length) { return history; }
    var next = history.future[0];
    return {
      past: history.past.concat([cloneState(history.present)]),
      present: cloneState(next),
      future: history.future.slice(1),
      limit: history.limit
    };
  }

  return {
    FPS_CHOICES: FPS_CHOICES,
    TRACKS: TRACKS,
    GAIN_MIN: GAIN_MIN,
    GAIN_MAX: GAIN_MAX,
    formatTimecode: formatTimecode,
    parseTimecode: parseTimecode,
    parseTimeInput: parseTimeInput,
    formatSeconds: formatSeconds,
    snapTime: snapTime,
    clipDuration: clipDuration,
    clipEnd: clipEnd,
    trimLeft: trimLeft,
    trimRight: trimRight,
    splitClip: splitClip,
    duplicateClip: duplicateClip,
    setStart: setStart,
    nudgeClip: nudgeClip,
    makeClip: makeClip,
    normalizeClip: normalizeClip,
    projectDuration: projectDuration,
    neighborEdges: neighborEdges,
    clipsAt: clipsAt,
    videoClipAt: videoClipAt,
    fadeEnvelope: fadeEnvelope,
    dbToGain: dbToGain,
    isAudible: isAudible,
    audioSpan: audioSpan,
    audioPlan: audioPlan,
    bufferAudioClips: bufferAudioClips,
    generateEDL: generateEDL,
    serializeProject: serializeProject,
    parseProject: parseProject,
    defaultPlaceholders: defaultPlaceholders,
    newProject: newProject,
    createHistory: createHistory,
    pushHistory: pushHistory,
    undoHistory: undoHistory,
    redoHistory: redoHistory
  };
});
