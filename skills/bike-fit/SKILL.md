---
name: bike-fit
description: Grade a cyclist's bike fit from a video of them pedalling. Measures knee (saddle height), torso, elbow and shoulder (reach) angles at the bottom of each pedal stroke from a side-on clip, or knee tracking and pelvic rock from a front/rear clip, grades them green/amber/red and says what to change. Use when someone uploads or points to a cycling video and asks about bike fit, saddle height, reach, frame size, knee or back pain on the bike, or "is my bike too small/big".
license: PolyForm Shield 1.0.0 (see LICENSE)
---

# Bike fit from a video

The engine is the one behind bikefit.doniwirawan.xyz: MediaPipe pose, same model, same zones,
same advice text. Run the script, then explain the result. Do not eyeball angles yourself
from frames; the script measures them, you interpret them.

## 1. Set up (once per sandbox)

```sh
pip install mediapipe        # brings opencv and numpy with it
```

The pose model ships in `assets/`, so no other download is needed.

## 2. Look at the clip before running it

Grab a few frames (e.g. `ffmpeg -i clip.mp4 -vf fps=1/8,scale=200:-1,tile=8x2 -frames:v 1 sheet.jpg`)
and check, without asking the user what you can see yourself:

- **View.** Camera beside the bike → `--view side`. Behind or in front → `--view rear` / `front`.
  Two clips (one side, one rear) are normal: run each.
- **Pedalling window.** People film themselves getting on and off. Skip that with `--start`
  and `--end` (negative `--end` counts back from the end, e.g. `--end -8`). Only ask if you
  can't tell.
- **Bike type** (`--bike`): `road_endurance` (default), `road_race`, `tt_tri`, `gravel`, `mtb`,
  `city`. Flared drops and wide tyres mean gravel. It changes only the torso target.

## 3. Run

```sh
python scripts/analyze.py CLIP --view side --bike gravel --start 15 --end -8 --out out/
```

It prints JSON and writes `out/report.md`, `out/report.json` and, for a side clip,
`out/bdc.jpg` (the graded bottom-of-stroke frame with the skeleton). Show that image to the user.
Expect about one minute per minute of video on a CPU. Exit code 2 means the clip couldn't be
read, and `error` says why and how to re-film.

## 4. Explain it

Lead with the verdict and the angle table, then the `fixes` exactly as given. Keep their
caution: the wording is deliberate.

- **Amber means "check the clip", not "change the bike".** A phone clip only resolves a few
  degrees.
- **Knee at the bottom is the most reliable reading.** Reach (shoulder) is the softest. Never
  tell anyone to buy a stem or a frame off one clip: re-film square-on first, and change one
  thing at a time if two clips agree.
- Elbow is mostly posture: soften or straighten the arms before touching the bike.
- Front/rear results are beta. Present them as hints, and defer to the side-view knee.
- Pass on `off_axis_warning` if it is set.
- End with the disclaimer: not medical advice, not a substitute for a professional fit.

## "Is my bike too small / too big?"

A video can't measure the frame. It can show symptoms, so answer from them and say that's what
you're doing:

- Small or short frame: shoulder under 80° (cramped), elbows very bent, knees coming up near
  the elbows at the top of the stroke, a lot of exposed seatpost, hip at the top below ~55°.
- Big or long frame: shoulder over 95°, arms locked straight, saddle slammed with little
  seatpost, rider reaching.

Saddle height, setback, stem length and bar height are cheap fixes. Only the frame's reach and
stack are not. If the symptoms point one way, the usual first step is a stem 10–20 mm longer or
shorter, re-filmed afterwards, before anyone talks about a new frame. Ask for the frame size
and the rider's height if they want a firmer answer.
