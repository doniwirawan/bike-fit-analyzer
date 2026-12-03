# Bike Fit Analyzer: Agent Skill

Upload a video of yourself pedalling to an AI assistant and get your bike fit graded, with no
app to install. This folder is an [Agent Skill](https://agentskills.io): a `SKILL.md` that tells
the assistant what to do, plus the same MediaPipe engine that runs
[bikefit.doniwirawan.xyz](https://bikefit.doniwirawan.xyz), ported to Python.

- **Side clip:** knee at the bottom of the stroke (saddle height), torso, elbow and shoulder
  (reach), graded green / amber / red, with what to change.
- **Front or rear clip (beta):** knee tracking, pelvic rock, left/right symmetry.
- Also covers "is my bike too small?", answered from the symptoms a video can show.

## Install

**Claude (claude.ai / desktop app):** zip this folder (`bike-fit/` at the top of the zip), then
go to Settings → Capabilities → Skills → Upload. Code execution must be on. Then upload a clip
and ask "check my bike fit".

**Claude Code:** copy the folder to `~/.claude/skills/bike-fit/` (all projects) or
`.claude/skills/bike-fit/` (one project).

**Other agents that read Agent Skills** (Codex, Cursor, Gemini CLI and others): put the
folder in that tool's skills directory, or run `npx skills add doniwirawan/bike-fit-analyzer`.

The assistant needs to be able to `pip install mediapipe`. Sandboxes with no internet access
can't, and there the skill won't run.

## Run it yourself

```sh
pip install mediapipe
python scripts/analyze.py ride.mp4 --bike gravel --start 15 --end -8 --out out/
python scripts/analyze.py rear.mp4 --view rear --out out-rear/
```

## Filming

Phone at hip height, square-on to the bike (90°), whole body in frame, good light, at least
10 seconds of steady pedalling. A turbo trainer is ideal.

## License

PolyForm Shield 1.0.0 (`LICENSE`): free to use, read and modify, but not to build a product
that competes with Bike Fit Analyzer. The bundled pose model is Google's, under Apache 2.0
(`NOTICE`). Not medical advice, and not a substitute for a professional bike fit.
