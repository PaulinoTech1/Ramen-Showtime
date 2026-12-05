/* Tests for timeline-core.js. Run: node --test app/tests/core.test.js */
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const core = require('../timeline-core.js');

function clip(overrides) {
  return core.makeClip(Object.assign({
    id: 'c1', track: 'A1', name: 'Test', kind: 'audio',
    sourceDuration: 20, in: 2, out: 12, start: 5
  }, overrides || {}));
}

test('timecode round-trips at 24 fps', () => {
  for (const seconds of [0, 0.5, 1, 1.5, 7.25, 61.04, 3661.5]) {
    const tc = core.formatTimecode(seconds, 24);
    const back = core.parseTimecode(tc, 24);
    assert.ok(Math.abs(back - seconds) < 1 / 24, seconds + ' -> ' + tc + ' -> ' + back);
  }
  assert.equal(core.formatTimecode(0, 24), '00:00:00:00');
  assert.equal(core.formatTimecode(90.5, 24), '00:01:30:12');
});

test('timecode round-trips at 30 fps', () => {
  for (const seconds of [0, 0.1, 1.5, 7, 10, 33.333, 600.999]) {
    const tc = core.formatTimecode(seconds, 30);
    const back = core.parseTimecode(tc, 30);
    assert.ok(Math.abs(back - seconds) < 1 / 30, seconds + ' -> ' + tc + ' -> ' + back);
  }
  assert.equal(core.formatTimecode(10, 30), '00:00:10:00');
  assert.equal(core.formatTimecode(7.5, 30), '00:00:07:15');
});

test('timecode round-trips at 60 fps', () => {
  for (const seconds of [0, 0.25, 1.5, 9.983, 120.5]) {
    const tc = core.formatTimecode(seconds, 60);
    const back = core.parseTimecode(tc, 60);
    assert.ok(Math.abs(back - seconds) < 1 / 60, seconds + ' -> ' + tc + ' -> ' + back);
  }
  assert.equal(core.formatTimecode(1, 60), '00:00:01:00');
});

test('parseTimecode rejects bad input', () => {
  assert.equal(core.parseTimecode('00:00:01:30', 30), null); // frame >= fps
  assert.equal(core.parseTimecode('00:00:60:00', 30), null); // seconds >= 60
  assert.equal(core.parseTimecode('hello', 30), null);
  assert.equal(core.parseTimecode('', 30), null);
  assert.equal(core.parseTimecode(null, 30), null);
});

test('parseTimeInput accepts seconds and timecode', () => {
  assert.equal(core.parseTimeInput('1.500', 30), 1.5);
  assert.equal(core.parseTimeInput('7', 30), 7);
  assert.equal(core.parseTimeInput('00:00:07:15', 30), 7.5);
  assert.equal(core.parseTimeInput('nope', 30), null);
});

test('snap prefers playhead, marker, and edges within threshold', () => {
  const opts = { fps: 30, playhead: 5.0, markers: [8.0], edges: [12.0], threshold: 0.12 };
  assert.equal(core.snapTime(5.05, opts).time, 5.0);
  assert.equal(core.snapTime(5.05, opts).snappedTo, 'playhead');
  assert.equal(core.snapTime(7.97, opts).time, 8.0);
  assert.equal(core.snapTime(7.97, opts).snappedTo, 'marker');
  assert.equal(core.snapTime(12.08, opts).time, 12.0);
  assert.equal(core.snapTime(12.08, opts).snappedTo, 'edge');
});

test('snap falls back to the frame grid', () => {
  const opts = { fps: 30, playhead: null, markers: [], edges: [], threshold: 0.12 };
  const snapped = core.snapTime(1.51, opts);
  assert.equal(snapped.time, 1.5); // 45 frames at 30 fps
  assert.equal(snapped.snappedTo, 'frame');
  assert.equal(core.snapTime(0.017, opts).time, 1 / 30);
});

test('trim left keeps the end fixed and clamps at the source start', () => {
  const c = clip(); // start 5, in 2, out 12, end 15
  const trimmed = core.trimLeft(c, 4, 30);
  assert.equal(trimmed.start, 4);
  assert.equal(trimmed.in, 1);
  assert.equal(core.clipEnd(trimmed), 15);
  // Cannot move left past in == 0: start floor is 5 - 2 = 3.
  const floored = core.trimLeft(c, 0, 30);
  assert.equal(floored.start, 3);
  assert.equal(floored.in, 0);
  assert.equal(core.clipEnd(floored), 15);
});

test('trim right keeps the start fixed and clamps at the source end', () => {
  const c = clip(); // in 2, out 12, source 20
  const trimmed = core.trimRight(c, 18, 30);
  assert.equal(trimmed.start, 5);
  assert.equal(trimmed.out, 15);
  assert.equal(core.clipEnd(trimmed), 18);
  // Cannot extend past sourceDuration: end ceiling is 5 + (20 - 2) = 23.
  const capped = core.trimRight(c, 99, 30);
  assert.equal(capped.out, 20);
  assert.equal(core.clipEnd(capped), 23);
});

test('trim keeps at least one frame of duration', () => {
  const c = clip();
  const left = core.trimLeft(c, 14.99, 30);
  assert.ok(core.clipDuration(left) >= 1 / 30 - 1e-9);
  const right = core.trimRight(c, 5.01, 30);
  assert.ok(core.clipDuration(right) >= 1 / 30 - 1e-9);
});

test('split puts the second part start at first start + first duration', () => {
  const c = clip(); // start 5, in 2, out 12
  const parts = core.splitClip(c, 9, 'c2');
  assert.ok(parts);
  const [left, right] = parts;
  assert.equal(left.start, 5);
  assert.equal(left.in, 2);
  assert.equal(left.out, 6);
  assert.equal(right.start, 9);
  assert.equal(right.start, left.start + core.clipDuration(left));
  assert.equal(right.in, 6);
  assert.equal(right.out, 12);
  assert.equal(right.id, 'c2');
  assert.equal(core.clipDuration(left) + core.clipDuration(right), core.clipDuration(c));
});

test('split returns null outside the clip', () => {
  const c = clip();
  assert.equal(core.splitClip(c, 5, 'x'), null); // at start
  assert.equal(core.splitClip(c, 15, 'x'), null); // at end
  assert.equal(core.splitClip(c, 1, 'x'), null);
  assert.equal(core.splitClip(c, 99, 'x'), null);
});

test('duplicate offsets by exactly one duration', () => {
  const c = clip();
  const dup = core.duplicateClip(c, 'c2');
  assert.equal(dup.start, c.start + core.clipDuration(c));
  assert.equal(dup.in, c.in);
  assert.equal(dup.out, c.out);
  assert.equal(dup.id, 'c2');
});

test('setStart keeps exact typed values (snap bypass)', () => {
  const c = clip();
  assert.equal(core.setStart(c, 1.5).start, 1.5);
  assert.equal(core.setStart(c, 7.000).start, 7);
  assert.equal(core.setStart(c, 1.23456).start, 1.23456);
  assert.equal(core.setStart(c, -3).start, 0);
});

test('nudge moves exactly without snap and snaps with snap on', () => {
  const c = clip(); // start 5
  assert.equal(core.nudgeClip(c, 1 / 30, { snapOn: false }).start, 5 + 1 / 30);
  const snapped = core.nudgeClip(c, 0.05, {
    snapOn: true, fps: 30, playhead: 5.05, markers: [], edges: [], threshold: 0.12
  });
  assert.equal(snapped.time, undefined);
  assert.equal(snapped.start, 5.05); // snapped to playhead
});

test('nudge with snap on still moves a clip that abuts a neighbor edge', () => {
  // Clip at 10 s sits on a neighbor's end edge (10 s). A 1-frame nudge
  // must not be snapped straight back onto that edge.
  const c = clip({ start: 10 });
  const opts = { snapOn: true, fps: 30, playhead: null, markers: [], edges: [10, 20], threshold: 0.2 };
  const right = core.nudgeClip(c, 1 / 30, opts);
  assert.ok(Math.abs(right.start - (10 + 1 / 30)) < 1e-9, 'right: ' + right.start);
  const left = core.nudgeClip(c, -1 / 30, opts);
  assert.ok(Math.abs(left.start - (10 - 1 / 30)) < 1e-9, 'left: ' + left.start);
  // Same with the playhead parked on the clip start.
  const ph = core.nudgeClip(c, 1 / 30, Object.assign({}, opts, { edges: [], playhead: 10 }));
  assert.ok(ph.start > 10, 'playhead: ' + ph.start);
  // A snap target ahead in the nudge direction still wins.
  const ahead = core.nudgeClip(c, 1 / 30, Object.assign({}, opts, { edges: [10.15] }));
  assert.equal(ahead.start, 10.15);
});

test('audioPlan applies offsetMs to video clips exactly like audio clips', () => {
  const audioClip = clip({ kind: 'audio', track: 'A1', start: 0, in: 0, out: 4, sourceDuration: 4, offsetMs: 500 });
  const videoClip = clip({ kind: 'video', track: 'V1', start: 0, in: 0, out: 4, sourceDuration: 4, offsetMs: 500 });
  const pa = core.audioPlan(audioClip, 0, 4, 30);
  const pv = core.audioPlan(videoClip, 0, 4, 30);
  assert.deepEqual(pv, pa);
  assert.equal(pv.delay, 0.5); // audio starts 500 ms after the timeline position
  assert.equal(pv.offset, 0);
  // Negative offset: audio leads, so from t0 = 0 we start 0.5 s into the buffer.
  const lead = core.audioPlan(Object.assign({}, videoClip, { offsetMs: -500 }), 0, 4, 30);
  assert.equal(lead.delay, 0);
  assert.equal(lead.offset, 0.5);
  assert.equal(lead.duration, 3.5);
  // Seeking mid-clip honors in-point plus offset.
  const mid = core.audioPlan(Object.assign({}, videoClip, { in: 1, out: 4, offsetMs: 250 }), 2, 4, 30);
  assert.equal(mid.delay, 0);
  assert.equal(mid.offset, 1 + (2 - 0.25));
  // Nothing left to play.
  assert.equal(core.audioPlan(videoClip, 10, 4, 30), null);
});

test('bufferAudioClips includes video clips with decoded embedded audio', () => {
  const project = {
    clips: [
      clip({ id: 'a', kind: 'audio', track: 'A1' }),
      clip({ id: 'v-decoded', kind: 'video', track: 'V1' }),
      clip({ id: 'v-element', kind: 'video', track: 'V1' }),
      clip({ id: 'v-muted', kind: 'video', track: 'V1', muted: true }),
      clip({ id: 'p', kind: 'video', track: 'V1', placeholder: true })
    ]
  };
  const decoded = new Set(['a', 'v-decoded', 'v-muted', 'p']);
  const ids = core.bufferAudioClips(project, (c) => decoded.has(c.id)).map((c) => c.id);
  assert.deepEqual(ids, ['a', 'v-decoded']);
});

test('EDL output contains per-clip start, timecode, and duration data', () => {
  const project = {
    title: 'Depths',
    fps: 30,
    markers: [],
    clips: [
      clip({ id: 'v1', track: 'V1', name: 'Depths of Darkness', kind: 'video', start: 0, in: 0, out: 10, sourceDuration: 10 }),
      clip({ id: 'a1', track: 'A1', name: 'forge', kind: 'audio', start: 1.5, in: 0.5, out: 8, sourceDuration: 17.7, gainDb: -6, fadeIn: 0.8, fadeOut: 1 })
    ]
  };
  const edl = core.generateEDL(project);
  assert.match(edl, /V1/);
  assert.match(edl, /Depths of Darkness/);
  assert.match(edl, /00:00:00:00 \(0\.000s\)/);
  assert.match(edl, /00:00:10:00 \(10\.000s\)/);
  assert.match(edl, /00:00:01:15 \(1\.500s\)/);
  assert.match(edl, /SRC IN 0\.500 OUT 8\.000/);
  assert.match(edl, /GAIN -6\.0 dB/);
  assert.match(edl, /FADE IN 0\.80s OUT 1\.00s/);
  const editLines = edl.split('\n').filter((l) => /^\d{3}  /.test(l));
  assert.equal(editLines.length, 2);
});

test('JSON round-trip preserves every clip field', () => {
  const project = {
    title: 'Round trip',
    fps: 24,
    markers: [{ id: 'm1', time: 3.5 }],
    clips: [
      clip({ id: 'a1', name: 'crow', fileName: 'crow.ogg', gainDb: -1, fadeIn: 0.25,
        fadeOut: 0.5, pan: -0.5, muted: true, solo: false, offsetMs: 120, start: 7, in: 2.5, out: 5.5 })
    ]
  };
  const json = core.serializeProject(project);
  assert.equal(json.clips[0].timelineStart, 7);
  assert.equal(json.clips[0].startTC, '00:00:07:00');
  assert.equal(json.clips[0].duration, 3);
  assert.equal(json.clips[0].start, 7);
  const parsed = core.parseProject(JSON.parse(JSON.stringify(json)));
  assert.equal(parsed.warnings.length, 0);
  const back = parsed.project.clips[0];
  const original = project.clips[0];
  for (const field of ['id', 'track', 'name', 'kind', 'fileName', 'sourceDuration',
    'in', 'out', 'start', 'gainDb', 'fadeIn', 'fadeOut', 'pan', 'muted', 'solo', 'offsetMs']) {
    assert.equal(back[field], original[field], field);
  }
  assert.equal(back.placeholder, true); // media links never survive
  assert.equal(back.mediaId, null);
  assert.equal(parsed.project.markers[0].time, 3.5);
  assert.equal(parsed.project.fps, 24);
});

test('parseProject repairs bad clips and reports warnings', () => {
  const parsed = core.parseProject({
    title: 'Bad', fps: 99, markers: [{ id: 'm', time: -1 }],
    clips: [{ id: 'x', track: 'V1', kind: 'audio', start: -5, gainDb: 99, pan: 5, in: 0, out: 0, sourceDuration: 10 }]
  });
  assert.equal(parsed.project.fps, 30);
  assert.equal(parsed.project.markers.length, 0);
  const c = parsed.project.clips[0];
  assert.equal(c.track, 'A1'); // audio cannot stay on V1
  assert.equal(c.start, 0);
  assert.equal(c.gainDb, 12);
  assert.equal(c.pan, 1);
  assert.ok(parsed.warnings.length > 0);
});

test('default placeholders match the three-scene layout', () => {
  const clips = core.defaultPlaceholders();
  assert.equal(clips.length, 3);
  assert.deepEqual(clips.map((c) => c.name), ['Depths of Darkness', 'Golden Entrance', 'Geno']);
  assert.deepEqual(clips.map((c) => c.start), [0, 10, 20]);
  assert.ok(clips.every((c) => c.placeholder && c.track === 'V1' && core.clipDuration(c) === 10));
});

test('videoClipAt returns the topmost covering clip and null in gaps', () => {
  const project = {
    fps: 30, markers: [],
    clips: [
      clip({ id: 'v1', track: 'V1', kind: 'video', start: 0, in: 0, out: 10, sourceDuration: 10 }),
      clip({ id: 'v2', track: 'V1', kind: 'video', start: 8, in: 0, out: 10, sourceDuration: 10 })
    ]
  };
  assert.equal(core.videoClipAt(project, 5).id, 'v1');
  assert.equal(core.videoClipAt(project, 9).id, 'v2'); // later start wins on overlap
  assert.equal(core.videoClipAt(project, 20), null);
});

test('fade envelope honors fade in and out', () => {
  const c = clip({ in: 0, out: 10, fadeIn: 2, fadeOut: 2 });
  assert.equal(core.fadeEnvelope(c, 0), 0);
  assert.equal(core.fadeEnvelope(c, 1), 0.5);
  assert.equal(core.fadeEnvelope(c, 5), 1);
  assert.equal(core.fadeEnvelope(c, 9), 0.5);
  assert.equal(core.fadeEnvelope(c, 10), 0);
});

test('isAudible honors mute and solo', () => {
  const project = { clips: [clip({ id: 'a', solo: false }), clip({ id: 'b', solo: true })] };
  assert.equal(core.isAudible(project.clips[0], project), false);
  assert.equal(core.isAudible(project.clips[1], project), true);
  const muted = clip({ muted: true, solo: true });
  assert.equal(core.isAudible(muted, { clips: [muted] }), false);
  const plain = clip({});
  assert.equal(core.isAudible(plain, { clips: [plain] }), true);
});

test('audioSpan shifts by offsetMs', () => {
  const c = clip({ start: 5, in: 0, out: 10, offsetMs: 500 });
  assert.deepEqual(core.audioSpan(c), { start: 5.5, end: 15.5 });
  const neg = clip({ start: 5, in: 0, out: 10, offsetMs: -250 });
  assert.deepEqual(core.audioSpan(neg), { start: 4.75, end: 14.75 });
});

test('neighborEdges collects other clips starts and ends on the track', () => {
  const project = {
    clips: [
      clip({ id: 'a', track: 'A1', start: 0, in: 0, out: 5, sourceDuration: 5 }),
      clip({ id: 'b', track: 'A1', start: 10, in: 0, out: 5, sourceDuration: 5 }),
      clip({ id: 'c', track: 'V1', kind: 'video', start: 3, in: 0, out: 5, sourceDuration: 5 })
    ]
  };
  assert.deepEqual(core.neighborEdges(project, 'A1', 'a').sort((x, y) => x - y), [10, 15]);
});

test('history undo and redo step cleanly and ignore duplicate snapshots', () => {
  const s0 = { title: 'A', clips: [] };
  const s1 = { title: 'B', clips: [{ id: 'c1' }] };
  const s2 = { title: 'C', clips: [{ id: 'c1' }, { id: 'c2' }] };
  let h = core.createHistory(s0, 10);
  assert.strictEqual(core.pushHistory(h, { title: 'A', clips: [] }), h);
  h = core.pushHistory(h, s1);
  h = core.pushHistory(h, s2);
  assert.strictEqual(h.past.length, 2);
  h = core.undoHistory(h);
  assert.strictEqual(h.present.title, 'B');
  assert.strictEqual(h.future.length, 1);
  h = core.undoHistory(h);
  assert.strictEqual(h.present.title, 'A');
  assert.strictEqual(core.undoHistory(h), h);
  h = core.redoHistory(h);
  assert.strictEqual(h.present.title, 'B');
  h = core.pushHistory(h, { title: 'D', clips: [] });
  assert.strictEqual(h.future.length, 0);
});
