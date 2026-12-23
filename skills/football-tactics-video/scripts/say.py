#!/usr/bin/env python3
"""Turn timed Chinese lines into an editable project using the macOS say command."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from project import load, numeric, require, timed

SAY = "/usr/bin/say"


def lines(scene, where):
    """Prefer explicit speech cues. An empty say list intentionally disables speech."""
    timeline = scene.get("timeline")
    require(isinstance(timeline, list) and len(timeline) >= 2, f"{where}: invalid timeline")
    for _, source in timed(timeline, where + ".timeline", 2, float("inf")):
        require(numeric(source), f"{where}: invalid source time")
    end = timeline[-1][0]
    holds = [(a, b) for (a, u), (b, v) in zip(timeline, timeline[1:]) if u == v]
    cues = scene.get("say", [])
    if "say" not in scene:
        for at, caption in timed(scene.get("captions", []), where + ".captions", 2, end):
            require(isinstance(caption, str), f"{where}: caption must be text")
            if caption.strip():
                cues.append({"at": at, "text": caption})
    require(isinstance(cues, list), f"{where}: say must be a list")
    previous = -1
    for i, cue in enumerate(cues, 1):
        label = f"{where}.say[{i}]"
        require(isinstance(cue, dict), f"{label}: expected at, text and optional fit")
        at, text = cue.get("at"), cue.get("text")
        require(numeric(at) and previous < at < end and at >= 0,
                f"{label}: times must increase within the scene")
        require(isinstance(text, str) and text.strip(), f"{label}: expected nonempty text")
        in_hold = any(a <= at < b for a, b in holds)
        fit = cue.get("fit", in_hold)
        require(type(fit) is bool and (not fit or in_hold),
                f"{label}: fit must be boolean and true only inside a freeze frame")
        previous = at
        yield at, " ".join(text.split()), fit


def plan(source, output):
    data = json.loads(source.read_text(encoding="utf-8-sig"))
    require(isinstance(data, dict) and isinstance(data.get("scenes"), list), "Expected scenes")
    folder = output.with_name(output.stem + "-voice")
    jobs = []
    # Resolve both directory aliases before computing relative media paths
    # (notably /var and /private/var on macOS). Keep output itself untouched.
    source_dir, output_dir = source.parent.resolve(), output.parent.resolve()

    def rebase(path):
        require(isinstance(path, str) and path, "Expected a local file path")
        return Path(os.path.relpath(source_dir / path, output_dir)).as_posix()

    if data.get("audio", "auto") not in ("auto", "silent"):
        data["audio"] = rebase(data["audio"])
    for i, scene in enumerate(data["scenes"], 1):
        where = f"Scene {i}"
        require(isinstance(scene, dict), f"{where}: expected an object")
        scene["clip"] = rebase(scene.get("clip"))
        if isinstance(scene.get("camera"), str):
            scene["camera"] = rebase(scene["camera"])
        existing = scene.get("narration", [])
        require(isinstance(existing, list), f"{where}: invalid narration")
        if existing:
            require("say" not in scene, f"{where}: choose existing narration or say")
            for cue in existing:
                require(isinstance(cue, dict), f"{where}: invalid narration cue")
                cue["file"] = rebase(cue.get("file"))
            continue
        narration = []
        for j, (at, text, fit) in enumerate(lines(scene, where), 1):
            path = folder / f"scene-{i:02d}-line-{j:02d}.aiff"
            narration.append(dict(at=at, file=path.relative_to(output.parent).as_posix(), fit=fit))
            jobs.append((path, at, text, fit))
        scene.pop("say", None)
        if narration:
            scene["narration"] = narration
    require(jobs, "No lines to generate. Add say cues or nonempty captions without narration.")
    return data, folder, jobs


def generate(source, output, voice="Tingting", rate=None, dry_run=False):
    require(output.suffix.lower() == ".json", "Choose a new .json output")
    require(voice.strip() and voice != "?", "Choose a voice, for example Tingting")
    require(rate is None or rate > 0, "Use a positive --rate in words per minute")
    data, folder, jobs = plan(source, output)
    if dry_run:
        for path, at, text, fit in jobs:
            print(f"{path.name}  {at:g}s  fit={fit}  {text}")
        return
    require(not any(os.path.lexists(p) for p in (output, folder)),
            f"Choose a new output. {output.name} and {folder.name}/ must both be unused.")
    require(os.access(SAY, os.X_OK), "Requires macOS /usr/bin/say. Use --dry-run to inspect lines.")
    folder.mkdir(parents=True)
    created = False
    try:
        for path, _, text, _ in jobs:
            # Keep speech text on stdin, including leading dashes, quotes and newlines.
            command = [SAY, "-v", voice, "-o", str(path), "-f", "-"]
            if rate is not None:
                command[3:3] = ["-r", str(rate)]
            result = subprocess.run(command, input=text.encode("utf-8"), stderr=subprocess.PIPE)
            if result.returncode or not path.is_file() or not path.stat().st_size:
                detail = result.stderr.decode("utf-8", "replace").strip()
                raise ValueError(f"{path.name}: say failed. Check {voice} with say -v '?'. {detail}")
        with output.open("x", encoding="utf-8") as handle:
            created = True
            json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
        # Check duration and overlap against decoded samples without baking in the
        # fitted timeline twice. The renderer applies fit when it reads the project.
        load(output)
    except BaseException:
        if created:
            output.unlink(missing_ok=True)
        shutil.rmtree(folder)
        raise
    print(f"{output} · {len(jobs)} voice clips · {voice}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--voice", default="Tingting", help="Installed macOS voice")
    parser.add_argument("--rate", type=int, help="Words per minute (default: voice's own rate)")
    parser.add_argument("--dry-run", action="store_true", help="List speech cues without writing files")
    args = parser.parse_args()
    try:
        generate(args.project.resolve(), args.output.absolute(), args.voice, args.rate, args.dry_run)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Narration failed: {error}")


if __name__ == "__main__":
    main()
