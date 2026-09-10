# Expression loops

One short seamless video loop per emotional state. `VideoPortraitRenderer`
(`ui/avatar.js`) plays the one matching Eliana's live affect and cross-fades
when it changes. Filenames and the emotion→state bucketing are declared in
`ui/avatar/manifest.json` under `video_portrait`.

**Nothing here yet.** Until `neutral.webm` exists the renderer refuses to start
and `AvatarViewport` falls back to the flat portrait, which is exactly what
ships today — so an empty directory is a safe state.

## Start with one file

`neutral.webm` alone is the pilot. It answers "does this read as alive"
for the cost of a single generation, and the other seven are only worth
making once it does.

Generate it image-to-video from `../eliana_base.png`:

> subtle breathing, natural blinking, slight head movement, no expression
> change, locked camera

3 to 4 seconds. Keep the camera still — drift, breath-scale and parallax are
added at runtime by `figureMotionFrame()`, and baking them into the clip would
double them.

Then install whatever the generator gave you — mp4 or webm, either is fine:

```bash
./run.sh loop ~/Downloads/whatever-it-named-it.mp4
```

That re-encodes it to 720p (or just copies it if you have no `ffmpeg`), drops
it in this directory under the right name, and points `manifest.json` at it.
Add `--state warm` etc. for the other seven.

```bash
./run.sh --open      # then add ?renderer=video to the URL
```

`?renderer=video` opts in without changing anything for anyone else. Once it
looks right, set the top-level `"kind"` in `manifest.json` to
`"video-portrait"` to make it the default.

## The other seven

`warm`, `amused`, `curious`, `proud`, `sharp`, `subdued`, `unsettled` — see
`manifest.json` → `video_portrait.states_planned` for which emotions map to
each. Generate them from the same source image so wardrobe, framing and key
light stay continuous; a state with no file falls back to `neutral` at runtime,
so you can add them one at a time.

## Encoding

```bash
# seamless-ish loop, 720p, ~1MB
ffmpeg -i raw.mp4 -vf "scale=-2:720" -c:v libvpx-vp9 -b:v 0 -crf 34 -an neutral.webm
ffmpeg -i raw.mp4 -vf "scale=-2:720" -c:v libx264 -crf 24 -an neutral.mp4   # Safari
```

Match the last frame to the first, or cross-fade the loop point, or the seam
shows every few seconds. `ffmpeg` is not installed by default on macOS:
`brew install ffmpeg`.
