#!/usr/bin/env python3
"""Build static slide PNGs + the narration script (sentence-split, MALE voice).

Static slides render to PNGs (used as held frames in local assembly). Animated
segments render their frames at assembly time. The script drives F5-TTS on the
worker: each sentence is a separate line (stable TTS), spoken by "expert" — the
male reference (expert_ref.wav, ~142 Hz; host_ref is female, ~200 Hz).
"""

import json
from pathlib import Path

import render

ASSETS = Path(__file__).resolve().parent / "assets"
ASSETS.mkdir(parents=True, exist_ok=True)

# Fill narration placeholders {precision}/{recall}/{latency} with real metrics
# (spoken forms, e.g. "ninety-one percent") so F5-TTS reads them naturally.
M = render.metrics()


def _pct_words(x):
    return f"{round(x * 100)} percent"


_DIG = {"0": "oh", "1": "one", "2": "two", "3": "three", "4": "four",
        "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine"}


def _auc_words(x):
    # 0.9055 -> "zero point nine one" (stable for F5-TTS)
    d = f"{round(x * 100):02d}"
    return "zero point " + " ".join(_DIG[c] for c in d)


VOFILL = {
    "precision": _pct_words(M.get("precision", 0)),
    "recall": _pct_words(M.get("recall", 0)),
    "latency": str(int(round(M.get("latency_ms_p50") or 0))),
    "f1": _pct_words(M.get("f1", 0)),
    "auc": _auc_words(M.get("auc", 0)),
}
if M.get("_placeholder"):
    print("  WARNING: results/metrics.json missing — narration numbers are placeholders")


def fill(s):
    try:
        return s.format(**VOFILL)
    except (KeyError, IndexError):
        return s


segments_out = []
for seg in render.SEGMENTS:
    if seg["kind"] == "static":
        seg["build"]().save(ASSETS / f"{seg['name']}.png")
    segments_out.append({
        "name": seg["name"],
        "kind": seg["kind"],
        "dialogue": [{"speaker": "expert", "text": fill(s)} for s in seg["vo"]],
    })

(ASSETS / "script.json").write_text(json.dumps({"segments": segments_out}, indent=2))
print(f"  wrote {sum(1 for s in render.SEGMENTS if s['kind']=='static')} static slides "
      f"+ script.json ({len(segments_out)} segments, male/expert voice)")
