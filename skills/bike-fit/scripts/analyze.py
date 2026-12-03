#!/usr/bin/env python3
"""Bike Fit Analyzer, as a skill: grade a pedalling clip from the command line.

A Python port of the web analyzer at bikefit.doniwirawan.xyz: the maths in
web/lib/bikefit-angles/index.js and the side / front-rear flow in web/app.html. Same pose
model (MediaPipe pose_landmarker_full), same 1/30 s sampling, same 0.5 visibility gate, same
zones and the same advice text, so a clip should grade the same here as in the browser.

    python analyze.py ride.mp4 --bike road_endurance --start 5 --end 40
    python analyze.py rear.mp4 --view rear

Prints a JSON result to stdout. With --out DIR it also writes report.json, report.md and,
for a side clip, bdc.jpg: the graded bottom-of-stroke frame with the skeleton drawn on it.

Source-available under PolyForm Shield 1.0.0 (see ../LICENSE).
"""
import argparse
import json
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("GLOG_minloglevel", "2")       # keep MediaPipe's C++ chatter off the console
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")

HERE = Path(__file__).resolve().parent
MODEL = HERE.parent / "assets" / "pose_landmarker_full.task"

# ------------------------------------------------------------------ targets (index.js)
ZONES = {
    "knee_flexion_bdc": (30, 40, 28, 42),
    "torso_from_horiz": (40, 50, 34, 56),
    "elbow_flexion": (15, 30, 8, 45),
    "shoulder_angle": (80, 95, 70, 105),
}
BIKE_TYPES = {
    "road_endurance": (40, 50, 34, 56),
    "road_race": (32, 42, 28, 48),
    "tt_tri": (12, 28, 8, 34),
    "gravel": (42, 52, 36, 58),
    "mtb": (46, 58, 40, 64),
    "city": (55, 70, 48, 78),
}
FRONTAL = {"fppa": 10, "rock": 12, "sym": 9}
MIN_VIS = 0.5
SIDE = {
    "left": {"shoulder": 11, "elbow": 13, "wrist": 15, "hip": 23, "knee": 25, "ankle": 27},
    "right": {"shoulder": 12, "elbow": 14, "wrist": 16, "hip": 24, "knee": 26, "ankle": 28},
}
LABELS = {
    "knee_flexion_bdc": "Knee at bottom of stroke (saddle height)",
    "torso_from_horiz": "Torso from horizontal",
    "elbow_flexion": "Elbow bend",
    "shoulder_angle": "Shoulder angle (reach)",
}
NAN = float("nan")


def zones_for(bike):
    if bike not in BIKE_TYPES:
        sys.exit(f"Unknown bike type {bike!r}. Known: {', '.join(BIKE_TYPES)}")
    return {**ZONES, "torso_from_horiz": BIKE_TYPES[bike]}


# ------------------------------------------------------------------ basics (index.js)
def angle_at(a, b, c):
    v1x, v1y, v2x, v2y = a[0] - b[0], a[1] - b[1], c[0] - b[0], c[1] - b[1]
    n1, n2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
    if not n1 or not n2:
        return NAN
    return math.degrees(math.acos(max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (n1 * n2)))))


def torso_from_horizontal(hip, sh):
    return math.degrees(math.atan2(abs(sh[1] - hip[1]), abs(sh[0] - hip[0])))


def median(values):
    a = sorted(v for v in values if v is not None and math.isfinite(v))
    if not a:
        return None
    m = len(a) >> 1
    return a[m] if len(a) % 2 else (a[m - 1] + a[m]) / 2


def grade(value, zone):
    if value is None or math.isnan(value):
        return "GRAY"
    glo, ghi, rlo, rhi = zone
    if glo <= value <= ghi:
        return "GREEN"
    if value < rlo or value > rhi:
        return "RED"
    return "AMBER"


ORDER = {"GRAY": 0, "GREEN": 1, "AMBER": 2, "RED": 3}


def worst(grades):
    return max(grades, key=lambda g: ORDER[g], default="GRAY")


def find_peaks(y, min_dist, prominence):
    peaks = []
    n = len(y)
    for i in range(n):
        if math.isnan(y[i]):
            continue
        lo, hi = max(0, i - min_dist), min(n, i + min_dist + 1)
        if any(not math.isnan(y[j]) and y[j] > y[i] for j in range(lo, hi)):
            continue
        bl = min([y[i]] + [y[j] for j in range(lo, i) if not math.isnan(y[j])])
        br = min([y[i]] + [y[j] for j in range(i + 1, hi) if not math.isnan(y[j])])
        if y[i] - max(bl, br) >= prominence:
            if peaks and i - peaks[-1] < min_dist:
                if y[i] > y[peaks[-1]]:
                    peaks[-1] = i
            else:
                peaks.append(i)
    return peaks


# ------------------------------------------------------------------ side view
def side_points(lm, side, w, h):
    return {k: (lm[i].x * w, lm[i].y * h, lm[i].visibility or 0.0) for k, i in SIDE[side].items()}


def side_confidence(lm, side):
    return sum(lm[i].visibility or 0.0 for i in SIDE[side].values())


def side_frame_angles(p):
    ok = lambda *ks: all(p[k][2] >= MIN_VIS for k in ks)
    return {
        "knee_flexion_bdc": 180 - angle_at(p["hip"], p["knee"], p["ankle"]) if ok("hip", "knee", "ankle") else NAN,
        "torso_from_horiz": torso_from_horizontal(p["hip"], p["shoulder"]) if ok("hip", "shoulder") else NAN,
        "elbow_flexion": 180 - angle_at(p["shoulder"], p["elbow"], p["wrist"]) if ok("shoulder", "elbow", "wrist") else NAN,
        "shoulder_angle": angle_at(p["hip"], p["shoulder"], p["elbow"]) if ok("hip", "shoulder", "elbow") else NAN,
        "hip_angle": angle_at(p["shoulder"], p["hip"], p["knee"]) if ok("shoulder", "hip", "knee") else NAN,
    }


def analyze_side(frames, zones):
    if len(frames) < 5:
        return None
    ankle = [f["ankleY"] for f in frames]
    s = sorted(v for v in ankle if not math.isnan(v))
    if len(s) < 5:
        return None
    amp = s[int(len(s) * 0.95)] - s[int(len(s) * 0.05)]
    span = frames[-1]["t"] - frames[0]["t"]
    fps = len(frames) / span if span > 0 else 30
    min_dist, prom = max(3, round(fps * 0.35)), max(2, 0.25 * amp)
    bdc = find_peaks(ankle, min_dist, prom)
    tdc = find_peaks([-v for v in ankle], min_dist, prom)
    if not bdc:
        return None
    at = lambda idx, m: median([frames[i]["A"][m] for i in idx])
    angles = {m: at(bdc, m) for m in ZONES}
    grades = {m: grade(angles[m], zones[m]) for m in ZONES}
    return {
        "angles": angles, "grades": grades, "verdict": worst(grades.values()), "strokes": len(bdc),
        "hip_top": at(tdc, "hip_angle") if tdc else None, "bdc": bdc,
    }


def side_advice(R, G, zones):
    """The web app's renderSide(): red gets a concrete change, amber says check the clip first."""
    aim = lambda m: f"{zones[m][0]}–{zones[m][1]}°"
    got = lambda m: R[m] is not None and not math.isnan(R[m])
    d = lambda m: f"{R[m]:.0f}"
    fixes = []
    m = "knee_flexion_bdc"
    if got(m):
        k = R[m]
        if G[m] == "RED":
            mm = min(20, round(abs(k - 35) * 1.5))
            fixes.append(
                f"Saddle looks low: knee still bent {d(m)}° at the bottom (aim 30–40°). Raise it about {mm}mm, in 2–3mm steps, and re-film. This is the most reliable reading here."
                if k > 40 else
                f"Saddle looks high: leg nearly straight ({d(m)}°) at the bottom (aim 30–40°). Lower it about {mm}mm, in 2–3mm steps, and re-film. This is the most reliable reading here.")
        elif G[m] == "AMBER":
            fixes.append(f"Knee {d(m)}°: a little outside the {aim(m)} target, but still reasonable. Don't move the saddle yet: check the camera is square-on (90°, hip height) and re-film. If it still reads {'high' if k > zones[m][1] else 'low'}, then try 2–3mm.")
    m = "torso_from_horiz"
    if got(m):
        if G[m] == "RED":
            fixes.append(
                f"Torso more upright ({d(m)}°) than typical for this bike (aim {aim(m)}). Comfortable, but if you want more power/aero and your flexibility allows, a slightly lower front end (spacers/stem) helps."
                if R[m] > zones[m][1] else
                f"Torso lower/more aggressive ({d(m)}°) than typical for this bike (aim {aim(m)}). If your lower back or neck complains, raise the bars or shorten the reach a touch.")
        elif G[m] == "AMBER":
            fixes.append(f"Torso {d(m)}°: a little outside the {aim(m)} target for this bike. That target is a fitter's rule of thumb, not research. If your back and neck feel fine, leave it alone.")
    m = "elbow_flexion"
    if got(m):
        if G[m] == "RED":
            fixes.append(
                f"Elbow {d(m)}° → arms look locked. Soften your elbows first. A slight bend absorbs road buzz and often fixes this without touching the bike."
                if R[m] < 15 else
                f"Elbow {d(m)}° → arms quite bent. Usually fine; only if it feels cramped might the reach be a touch short.")
        elif G[m] == "AMBER":
            fixes.append(f"Elbow {d(m)}°: a little outside the 15–30° target. This is posture, not the bike: soften your elbows as you ride rather than changing anything.")
    m = "shoulder_angle"
    if got(m):
        if G[m] == "RED":
            fixes.append(
                f"Shoulder {d(m)}° → your cockpit is cramped, which piles load onto your hands and shoulders. Reach is still the softest 2D angle, so re-film square-on first. If two clips agree, then consider a longer stem or moving the bars forward, one change at a time, then re-film."
                if R[m] < 80 else
                f"Shoulder {d(m)}° → your reach is long, and that is what usually shows up as a sore lower back, neck or hands. Don't cut a stem off one clip though: reach is the softest 2D angle. Re-film square-on; if two clips agree, then consider a shorter stem or bringing the bars closer.")
        elif G[m] == "AMBER":
            fixes.append(f"Shoulder {d(m)}°: a little outside the 80–95° target. Reach is the least reliable 2D angle, so don't touch the stem. Re-check your hand position and camera angle, then re-film.")
    return fixes or ["Everything's in range. Nice fit. Re-film if you change anything."]


# ------------------------------------------------------------------ front / rear (beta)
def frontal_frame_metrics(lm, w, h):
    P = lambda i: (lm[i].x * w, lm[i].y * h, lm[i].visibility or 0.0)
    hL, hR, kL, kR, aL, aR = (P(i) for i in (23, 24, 25, 26, 27, 28))
    center = (hL[0] + hR[0]) / 2

    def leg(hp, k, a):
        if abs(a[1] - hp[1]) < 1e-9:
            return None
        line_x = hp[0] + (a[0] - hp[0]) * ((k[1] - hp[1]) / (a[1] - hp[1]))
        dev = k[0] - line_x
        medial = dev if hp[0] < center else -dev
        return {"fppa": 180 - angle_at(hp, k, a), "sign": (medial > 0) - (medial < 0)}

    ok = lambda *ps: all(p[2] >= MIN_VIS for p in ps)
    hips = ok(hL, hR)
    return {
        "L": leg(hL, kL, aL) if ok(hL, kL, aL) else None,
        "R": leg(hR, kR, aR) if ok(hR, kR, aR) else None,
        "tilt": math.degrees(math.atan2(hR[1] - hL[1], hR[0] - hL[0])) if hips else NAN,
        "span": abs(hR[0] - hL[0]) if hips else NAN,
    }


def analyze_frontal(F, width):
    if len(F) < 5:
        return {"ok": False, "reason": "Couldn't track your legs clearly. Re-film straight from the front or behind, well-lit, hips to feet in frame."}
    spans = [f["span"] for f in F if not math.isnan(f["span"])]
    if len(spans) >= 5 and median(spans) < 0.04 * width:
        return {"ok": False, "reason": "This looks like a side view, not front or rear. Analyze it as a side clip instead."}

    def leg_stat(s):
        v = [f[s]["sign"] * f[s]["fppa"] for f in F if f[s]]
        if len(v) < 3:
            return None
        q = sorted(v)
        return {"peak": q[int(len(q) * 0.9)], "median": median(v)}

    tilts = sorted(f["tilt"] for f in F if not math.isnan(f["tilt"]))
    rock = tilts[int(len(tilts) * 0.95)] - tilts[int(len(tilts) * 0.05)] if len(tilts) >= 5 else None
    return {"ok": True, "left": leg_stat("L"), "right": leg_stat("R"), "rock": rock, "frames": len(F)}


def frontal_report(r):
    """The web app's renderFront()."""
    items = []
    for name, st in (("Left knee", r["left"]), ("Right knee", r["right"])):
        if not st:
            items.append(("GRAY", name, "not tracked: leg not clearly visible."))
            continue
        v = st["peak"]
        if v >= FRONTAL["fppa"]:
            items.append(("AMBER", name, f"caves inward ~{v:.0f}° at the power phase (valgus). Common causes: cleat set too far inboard, low arch support, or hip stability. Try nudging the cleat outward / a slightly wider stance, and confirm saddle height on the side view."))
        elif v <= -FRONTAL["fppa"]:
            items.append(("AMBER", name, f"bows outward ~{-v:.0f}°. Often a stance too wide or cleats too far outboard. Try nudging the cleat inward."))
        else:
            items.append(("GREEN", name, f"tracks essentially straight (~{abs(v):.0f}° off vertical)."))
    rock = r["rock"]
    if rock is not None:
        items.append(("AMBER", "Pelvic rock", f"hips rock ~{rock:.0f}° across the stroke. Often blamed on a high saddle, but it's an unreliable sign. Confirm the side-view knee angle first. If saddle height checks out, this is usually core stability, not the bike.")
                     if rock >= FRONTAL["rock"] else
                     ("GREEN", "Pelvic rock", f"hips stay fairly level (~{rock:.0f}° of tilt)."))
    if r["left"] and r["right"]:
        dd = abs(r["left"]["peak"] - r["right"]["peak"])
        items.append(("AMBER", "Left/right symmetry", f"one knee tracks ~{dd:.0f}° differently to the other. Check the more-affected side first (cleat position, saddle offset); persistent asymmetry can point to a leg-length difference worth a pro fit.")
                     if dd >= FRONTAL["sym"] else
                     ("GREEN", "Left/right symmetry", f"legs track within ~{dd:.0f}° of each other."))
    return items


# ------------------------------------------------------------------ video loop
def run(args):
    import cv2
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    cap = cv2.VideoCapture(args.video)
    if not cap.isOpened():
        sys.exit(f"Can't open {args.video}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    dur = (cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) / fps
    start = max(0.0, args.start or 0.0)
    end = args.end if args.end is not None else dur
    if args.end is not None and args.end < 0:
        end = dur + args.end          # --end -5 = stop five seconds before the end
    if end - start < 2:
        sys.exit(f"Window {start:.1f}-{end:.1f}s is under 2 s; it needs at least one full pedal stroke.")
    cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)

    landmarker = vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(MODEL)),
        running_mode=vision.RunningMode.VIDEO, num_poses=1))

    frames, front, view_ratios = [], [], []
    conf = {"left": 0.0, "right": 0.0}
    next_t, ts, w, h = start, 0, 0, 0
    keep = {}                         # side view: frame index -> BGR image, for the BDC still
    while True:
        ok, img = cap.read()
        if not ok:
            break
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
        if t > end:
            break
        if t + 1e-6 < next_t:         # sample every 1/30 s, like the web app
            continue
        next_t = t + 1 / 30
        h, w = img.shape[:2]
        ts += 33
        res = landmarker.detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB)), ts)
        if not res.pose_landmarks:
            continue
        lm = res.pose_landmarks[0]
        if args.view != "side":
            front.append(frontal_frame_metrics(lm, w, h))
            continue
        for s in SIDE:
            conf[s] += side_confidence(lm, s)
        px, py = (lambda i: lm[i].x * w), (lambda i: lm[i].y * h)
        torso = math.hypot((px(11) + px(12)) / 2 - (px(23) + px(24)) / 2, (py(11) + py(12)) / 2 - (py(23) + py(24)) / 2)
        if torso > 5:
            view_ratios.append(max(abs(px(11) - px(12)), abs(px(23) - px(24))) / torso)
        near = "left" if conf["left"] >= conf["right"] else "right"
        P = side_points(lm, near, w, h)
        A = side_frame_angles(P)
        frames.append({"t": t, "ankleY": P["ankle"][1] if P["ankle"][2] >= MIN_VIS else NAN, "A": A, "P": P})
        if args.out:
            keep[len(frames) - 1] = img
            if len(keep) > 2000:      # cap memory on long clips; the still is a nicety
                keep.pop(next(iter(keep)))
    cap.release()
    landmarker.close()

    window = {"start_sec": round(start, 2), "end_sec": round(end, 2)}
    if args.view != "side":
        r = analyze_frontal(front, w)
        if not r["ok"]:
            return {"ok": False, "view": args.view, "error": r["reason"], "window": window}
        items = frontal_report(r)
        flag = any(g in ("AMBER", "RED") for g, _, _ in items)
        return {
            "ok": True, "view": args.view, "window": window, "frames": r["frames"],
            "verdict": "CHECK" if flag else "GOOD",
            "summary": "A couple of things to check" if flag else "Knees and hips track well",
            "readings": {"left_knee_fppa_peak": r["left"] and round(r["left"]["peak"], 1),
                         "right_knee_fppa_peak": r["right"] and round(r["right"]["peak"], 1),
                         "pelvic_rock": r["rock"] and round(r["rock"], 1)},
            "items": [{"grade": g, "name": n, "text": s} for g, n, s in items],
            "caveat": "Front/rear readings are experimental and less reliable than the side view. Treat them as directional hints, not verdicts; for real decisions trust the side-view knee reading.",
        }

    zones = zones_for(args.bike)
    if len(frames) < 5 or sum(1 for f in frames if not math.isnan(f["ankleY"])) < 5:
        return {"ok": False, "view": "side", "window": window,
                "error": "Couldn't track your body clearly. Re-film side-on, well-lit, with your whole body in frame."}
    r = analyze_side(frames, zones)
    if not r:
        return {"ok": False, "view": "side", "window": window,
                "error": "No clear pedal strokes found. Make sure you're actually pedaling and filmed side-on, then try again."}
    R, G = r["angles"], r["grades"]
    off_axis = len(view_ratios) >= 5 and median(view_ratios) > 0.55
    out = {
        "ok": True, "view": "side", "bike_type": args.bike, "window": window,
        "verdict": r["verdict"], "strokes": r["strokes"], "frames": len(frames),
        "side_tracked": "left" if conf["left"] >= conf["right"] else "right",
        "angles": {m: {"label": LABELS[m], "value": None if R[m] is None else round(R[m], 1),
                       "grade": G[m], "target": f"{zones[m][0]}–{zones[m][1]}°"} for m in ZONES},
        "hip_at_top": None if r["hip_top"] is None else round(r["hip_top"], 1),
        "hip_at_top_note": "Report only: road reference about 55–65°, lower on aggressive and TT bikes, higher on upright ones; depends on flexibility & reach.",
        "fixes": side_advice(R, G, zones),
        "off_axis_warning": "This clip doesn't look square-on. Off-axis footage stretches or squashes these angles, especially reach. Re-film with the camera directly beside you (90° to the bike, at hip height) for reliable numbers." if off_axis else None,
        "disclaimer": "Not medical advice, and not a substitute for a professional bike fit.",
    }
    if args.out:
        deepest = max(r["bdc"], key=lambda i: frames[i]["ankleY"])
        out["_still"] = (keep.get(deepest), frames[deepest]["P"], G)
    return out


COLORS = {"GREEN": (94, 197, 34), "AMBER": (11, 158, 245), "RED": (68, 68, 239), "GRAY": (178, 163, 154)}


def draw_still(img, P, G, path):
    import cv2
    col = lambda m: COLORS[G.get(m, "GRAY")]
    lw = max(3, img.shape[1] // 220)
    pt = lambda k: (int(P[k][0]), int(P[k][1]))
    for a, b, m in (("hip", "knee", "knee_flexion_bdc"), ("knee", "ankle", "knee_flexion_bdc"),
                    ("hip", "shoulder", "torso_from_horiz"), ("shoulder", "elbow", "shoulder_angle"),
                    ("elbow", "wrist", "elbow_flexion")):
        cv2.line(img, pt(a), pt(b), col(m), lw, cv2.LINE_AA)
    for k in P:
        cv2.circle(img, pt(k), max(4, img.shape[1] // 280), (255, 255, 255), -1, cv2.LINE_AA)
    cv2.imwrite(str(path), img)


def markdown(o):
    if not o["ok"]:
        return f"# Bike fit: could not analyze\n\n{o['error']}\n"
    if o["view"] != "side":
        lines = [f"# Bike fit ({o['view']} view, beta): {o['summary']}", ""]
        lines += [f"- **{i['name']}** ({i['grade']}): {i['text']}" for i in o["items"]]
        return "\n".join(lines + ["", f"_{o['caveat']}_", ""])
    lines = [f"# Bike fit: {o['verdict']} · {o['strokes']} strokes · {o['bike_type']}", "",
             "| Angle | Reading | Target | Grade |", "|---|---|---|---|"]
    for a in o["angles"].values():
        v = "n/a" if a["value"] is None else f"{a['value']:.0f}°"
        lines.append(f"| {a['label']} | {v} | {a['target']} | {a['grade']} |")
    if o["hip_at_top"] is not None:
        lines += ["", f"Hip at top of stroke: {o['hip_at_top']:.0f}° ({o['hip_at_top_note']})"]
    lines += ["", "## What to change", ""] + [f"- {f}" for f in o["fixes"]]
    if o["off_axis_warning"]:
        lines += ["", f"> **Warning:** {o['off_axis_warning']}"]
    return "\n".join(lines + ["", f"_{o['disclaimer']}_", ""])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("video")
    ap.add_argument("--view", choices=["side", "front", "rear"], default="side")
    ap.add_argument("--bike", default="road_endurance", help=", ".join(BIKE_TYPES))
    ap.add_argument("--start", type=float, help="seconds to skip at the start")
    ap.add_argument("--end", type=float, help="stop at this second; negative counts back from the end")
    ap.add_argument("--out", help="folder for report.json, report.md and bdc.jpg")
    args = ap.parse_args()
    if not MODEL.exists():
        sys.exit(f"Pose model missing: {MODEL}")
    o = run(args)
    still = o.pop("_still", None)
    if args.out:
        d = Path(args.out)
        d.mkdir(parents=True, exist_ok=True)
        if still and still[0] is not None:
            draw_still(still[0], still[1], still[2], d / "bdc.jpg")
            o["still"] = str(d / "bdc.jpg")
        (d / "report.json").write_text(json.dumps(o, indent=2, ensure_ascii=False), encoding="utf-8")
        (d / "report.md").write_text(markdown(o), encoding="utf-8")
    print(json.dumps(o, indent=2, ensure_ascii=False))
    sys.exit(0 if o["ok"] else 2)


if __name__ == "__main__":
    main()
