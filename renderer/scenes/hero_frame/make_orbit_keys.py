"""Camera keyframes for the hero-frame orbit clip.

Rotates the hero camera (position AND lookAt) about the vertical axis
through the chicken's eye centroid. The camera-to-eye distance stays
constant, so the thin-lens focal distance baked into hero_frame.json
(focus on the eye) stays exact for every frame. One keyframe per
frame: render-clip.sh interpolates linearly between keyframes, and a
keyframe per frame keeps the path a true arc instead of a chord.

Usage:
    python make_orbit_keys.py OUT.json --frames 240 --start-deg -12 --end-deg 18
    python make_orbit_keys.py OUT.json --frames 1 --start-deg 20   (one still)

Angles are degrees, positive = counter-clockwise seen from above, 0 =
the original hero camera. Motion is eased (smoothstep) so the move
starts and ends without a jolt. Deterministic: same args, same file.
"""
import argparse
import json
import math

# From hero_frame.json and hero_frame/README.md (camera section).
CAM_POS = (-3.915, 2.968, 4.311)
CAM_LOOK = (0.0, 1.75, -0.3)
EYE = (0.184, 2.543, 0.58)  # eye centroid; focal distance ~5.56


def rotate_y(p, deg):
    """Rotate point p about the vertical axis through EYE."""
    a = math.radians(deg)
    x, z = p[0] - EYE[0], p[2] - EYE[2]
    c, s = math.cos(a), math.sin(a)
    return [round(EYE[0] + c * x + s * z, 6), p[1],
            round(EYE[2] - s * x + c * z, 6)]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out")
    ap.add_argument("--frames", type=int, default=240)
    ap.add_argument("--start-deg", type=float, default=0.0)
    ap.add_argument("--end-deg", type=float, default=None)
    args = ap.parse_args()
    if args.frames < 1:
        ap.error("--frames must be >= 1")
    end = args.start_deg if args.end_deg is None else args.end_deg
    frames = []
    for f in range(args.frames):
        t = f / (args.frames - 1) if args.frames > 1 else 0.0
        t = t * t * (3 - 2 * t)  # smoothstep ease in/out
        deg = args.start_deg + (end - args.start_deg) * t
        frames.append({"frame": f, "position": rotate_y(CAM_POS, deg),
                       "lookAt": rotate_y(CAM_LOOK, deg)})
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"frames": frames}, fh, indent=1)
        fh.write("\n")
    d0 = math.dist(frames[0]["position"], EYE)
    d1 = math.dist(frames[-1]["position"], EYE)
    print(f"wrote {args.out}: {args.frames} frames, {args.start_deg} -> "
          f"{end} deg, eye distance {d0:.4f} / {d1:.4f}")


if __name__ == "__main__":
    main()
