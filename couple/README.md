# Couple reels (Blender)

Short 3D couple-comedy reels, made entirely from code: the characters, room and props are built in
Blender (`bpy`), the narrator is Kokoro, and the music and sound effects are synthesised. No paid tools.

```
pip install -r requirements.txt -r couple/requirements.txt    # Python 3.13, plus ffmpeg
python -m couple.make couple/scripts/hate.json out/hate.mp4 --stills all   # one still per beat
python -m couple.make couple/scripts/hate.json out/hate.mp4 --preview      # small, rough video
python -m couple.make couple/scripts/hate.json out/hate.mp4 --fresh        # final
```

The voice model goes in `models/`, as in the daily workflow. A final render takes roughly 35 minutes
on 4 CPU cores. Without `--fresh`, an interrupted render carries on from the frames it already has.

To publish, run the "Couple reel (Blender)" workflow with mode `full`: it renders the script, uploads it to
YouTube and makes a release for Instagram. The script needs a `post` block for that.

Before writing a new script, read `learnings.md`: what the numbers say so far, kept by the daily review.

A script is a list of beats: `say` (quoted words are spoken by `speaker`, who moves their mouth), `shot`
(`wide`, `two`, `her`, `him`, `table`, `phone`), `her`/`him` as `[mood, look, action]`, and optional
`bubble`, `fries`, `fries_to`, `drop`, `hearts`, `sfx`, `push`, `hold`. Moods are in `stage.py`, looks and
actions in `make.py`. Pose and prop values carry over until a later beat changes them.
