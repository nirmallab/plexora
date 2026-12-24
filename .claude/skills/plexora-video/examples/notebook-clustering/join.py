"""Join rendered takes of "Cell types by clustering", with crossfades, and lay the narration on it.

    python join.py <work dir> <out.mp4> --takes <t1,t2,...> [--preview <out-720p.mp4>] [--vo <vo dir>]

--takes: which takes, in order (build.sh joins every take into one video).

--vo: the narration (a dir holding vo_script.json and vo/*.wav from the kit's
tts.py). Every take's storyboard places its lines (`voice`) and clicks on its
own clock; here they move onto the joined timeline, the kit's mix.py makes the
soundtrack (narration over quiet clicks), and it is muxed in (AAC 192k). A
WebVTT file of the narration is written beside the video.

Each take is <work>/takes/<take>/out/<take>-1080p.mp4. Frame 0 of every take
is the kit's fade-in (black) and is dropped. The crossfade into each take is
in FADES; the joined picture is encoded once more with the house settings
(H.264 CRF 15, yuv420p, bt709, +faststart). Uses PV_FFMPEG (an ffmpeg with
libx264), as record.mjs does.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# crossfade (s) INTO a take: out of and into the motion-graphics scenes longer,
# between app takes (the same viewer) short
FADE_INTO = {"10-add": 0.6, "45-kb": 0.6, "50-check": 0.6, "55-merge": 0.5, "70-tissue": 0.5, "75-umap": 0.5, "80-compare": 0.6, "90-end": 0.8}
FADE = 0.3
# narration spelled for the voice -> as written, for the subtitles
WRITTEN = {"three hundred and fifty-nine thousand": "359,000", "thirty-five markers": "35 markers", "That's thirty-five": "That's 35",
           "cluster thirty-three": "cluster 33", "Cluster thirty-three": "Cluster 33", "Take thirty-three": "Take 33", "In thirty-three": "In 33",
           "seven thousand": "7,000", "sample three": "Sample 3", "sample one": "Sample 1", "one point three": "1.3", "Fifty clusters": "50 clusters",
           "twenty-three": "23", "Twenty-five is": "25 is", "thirty is CD4": "30 is CD4", "and twenty-six, we'll": "and 26, we'll", "leaves twenty-four": "leaves 24",
           "Twenty-nine shows": "29 shows", "fifty-seven": "57", "nine hundred markers": "900 markers", "two thousand four hundred published": "2,400 published",
           "zero point eight six": "0.86", "zero point one four": "0.14", "Cluster twelve": "Cluster 12", "cluster twenty-six": "cluster 26",
           "eleven groups": "11 groups", "seventy-three percent": "73%", "two to five": "2 to 5", "U-map": "UMAP"}
FPS = 30

work, out = Path(sys.argv[1]), Path(sys.argv[2])
preview = Path(sys.argv[sys.argv.index("--preview") + 1]) if "--preview" in sys.argv else None
vo = Path(sys.argv[sys.argv.index("--vo") + 1]) if "--vo" in sys.argv else None
TAKES = sys.argv[sys.argv.index("--takes") + 1].split(",")
FADES = [FADE_INTO.get(t, FADE) for t in TAKES[1:]]
ff = os.environ.get("PV_FFMPEG", "ffmpeg")
files = [work / "takes" / t / "out" / f"{t}-1080p.mp4" for t in TAKES]
for f in files:
    if not f.exists():
        sys.exit(f"missing {f}")


def frames(f):
    """Frame count from ffmpeg's own decode (no ffprobe in imageio-ffmpeg)."""
    r = subprocess.run([ff, "-i", str(f), "-map", "0:v:0", "-c", "copy", "-f", "null", "-"],
                       capture_output=True, text=True)
    return int(re.findall(r"frame=\s*(\d+)", r.stderr)[-1])


lens = [(frames(f) - 1) / FPS for f in files]          # minus the dropped frame 0
args = [ff, "-y", "-loglevel", "error"]
for f in files:
    args += ["-i", str(f)]
parts = [f"[{i}:v]trim=start_frame=1,setpts=PTS-STARTPTS,fps={FPS},format=yuv420p[v{i}]" for i in range(len(files))]
cur, t = "v0", lens[0]
starts = [0.0]                                         # where each take's frame 1 lands
for i in range(1, len(files)):
    d = FADES[i - 1]
    off = t - d
    starts.append(off)
    parts.append(f"[{cur}][v{i}]xfade=transition=fade:duration={d}:offset={off:.4f}[x{i}]")
    cur, t = f"x{i}", t + lens[i] - d
# xfade drops the colour tags; set them on the joined picture
parts.append(f"[{cur}]setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709[out]")
args += ["-filter_complex", ";".join(parts), "-map", "[out]",
         "-c:v", "libx264", "-preset", "slow", "-crf", "15", "-pix_fmt", "yuv420p",
         "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
         "-movflags", "+faststart", str(out)]
subprocess.run(args, check=True)
print(f"{out}  {t:.1f} s")

audio = None
if vo:
    # every take's voice / click events, moved onto the joined timeline
    events = []
    for take, start in zip(TAKES, starts):
        r = subprocess.run(["node", str(work / "audio_events.mjs"), str(work / "takes" / take / "storyboard.js")],
                           capture_output=True, text=True, check=True)
        for e in json.loads(r.stdout)["events"]:
            if e["kind"] == "swish":                  # screen moves stay silent: clicks and voice only
                continue
            e["t"] = round(start + e["t"] - 1 / FPS, 3)
            events.append(e)
    events.sort(key=lambda e: e["t"])
    (work / "audio.json").write_text(json.dumps({"duration": t, "events": events}, indent=1))
    audio = work / "soundtrack.wav"
    subprocess.run([sys.executable, str(work / "mix.py"), "audio.json", str(vo / "vo"), str(audio)], cwd=work, check=True)
    silent = out.with_name(out.stem + "-silent.mp4")
    os.replace(out, silent)
    subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(silent), "-i", str(audio), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out)], check=True)
    # subtitles: each narration line while it is spoken
    text = dict(json.load(open(vo / "vo_script.json")))
    durs = json.load(open(vo / "vo" / "durations.json"))["durations"]
    stamp = lambda x: f"{int(x // 3600):02d}:{int(x % 3600 // 60):02d}:{x % 60:06.3f}"
    lines = ["WEBVTT", ""]
    voiced = sorted((e for e in events if e["kind"] == "voice"), key=lambda e: e["t"])
    for k, e in enumerate(voiced):
        spoken = text[e["id"]]
        for said, written in WRITTEN.items():
            spoken = spoken.replace(said, written)
        # held 0.3 s past the voice, never into the next line
        end = e["t"] + durs[e["id"]] + 0.3
        if k + 1 < len(voiced):
            end = min(end, voiced[k + 1]["t"] - 0.05)
        lines += [f"{stamp(e['t'])} --> {stamp(end)}", spoken, ""]
    out.with_suffix(".vtt").write_text("\n".join(lines))
    print(f"{out}  with narration; {out.with_suffix('.vtt').name}")
if preview:
    # small copy for sending: two-pass x264 sized for ~28 MB at this length
    kbps = int(27 * 8 * 1024 / t) - (128 if audio else 0)
    base = [ff, "-y", "-loglevel", "error", "-i", str(out), "-vf", "scale=1280:720:flags=lanczos",
            "-c:v", "libx264", "-preset", "slow", "-b:v", f"{kbps}k", "-pix_fmt", "yuv420p"]
    log = str(work / "x264pass")
    subprocess.run(base + ["-an", "-pass", "1", "-passlogfile", log, "-f", "mp4", os.devnull], check=True)
    snd = ["-c:a", "aac", "-b:a", "128k"] if audio else ["-an"]
    subprocess.run(base + snd + ["-pass", "2", "-passlogfile", log, "-movflags", "+faststart", str(preview)], check=True)
    print(f"{preview}  {kbps} kbit/s")
