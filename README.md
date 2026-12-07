# Mono4D — Project Page

Static project page for **Mono4D: Lifting Single-Image 3D Gaussian Reconstruction to Coherent 4D Scenes from Monocular Videos** (arXiv preprint).

No build step, no dependencies. Plain HTML/CSS/JS.

## Structure

```
site/
├── index.html              # password gate
├── page.html               # the actual page (behind the gate)
├── .nojekyll               # keep assets/ untouched on GitHub Pages
├── assets/
│   ├── css/style.css       # all styles
│   ├── js/main.js          # nav, reveal, lightbox, video previews, tabs, copy-bibtex
│   ├── figs/               # 6 paper figures (jpg, extracted from the LaTeX PDFs)
│   ├── videos/             # demo clips (h264 mp4) + poster jpgs
│   └── Mono4D_paper.pdf    # paper PDF
└── README.md
```

## Local preview

```bash
cd site
python3 -m http.server 8000
# open http://localhost:8000  → password gate
```

A local server is required (rather than opening `index.html` directly) so the videos
stream with HTTP range requests.

## Password gate

`index.html` is a small gate: it accepts a password, remembers the unlock in
`sessionStorage`, then redirects to `page.html`. `page.html` bounces back to the gate
when that flag is missing, so the page cannot be reached by typing its URL.

Only the SHA-256 digest is stored — never the plaintext. Change the password with:

```bash
./set-password.sh 'new-password'    # from the repository root
```

**This is a client-side lock, not real security.** It stops casual visitors and
keeps the page out of search engines (`noindex`), but anyone who reads the HTML can
fetch `page.html` and the assets directly. Use it for reviewers and collaborators,
not for anything that must stay confidential.

## Live site

<https://muses0229.github.io/mono4d/>

The repository is public (GitHub Pages requires it on the free plan), so the URL can
be shared freely while the page itself stays behind the password gate.

## Deploy to GitHub Pages

The deploy script needs a Personal Access Token because this machine cannot reach
`github.com` over ssh (blocked by policy).

1. Create a token at <https://github.com/settings/tokens> → *Generate new token
   (classic)*, scope `repo`.
2. Run:

```bash
GITHUB_USER=<your-username> GITHUB_TOKEN=<token> REPO=mono4d ./deploy.sh
```

The token is passed to a single `git push` through a one-shot HTTP header; it is
never written to `.git/config` or any file.

3. Then once, in the repository settings: **Pages → Deploy from a branch →
   main → / (root)**.

The site lives at `https://<your-username>.github.io/<repo>/`.

Without `GITHUB_TOKEN` the script still makes the local commit and prints the
token instructions, so you can push later without redoing anything.

## Deploy

Upload the contents of `site/` to any static host (GitHub Pages, Netlify, Vercel,
an nginx directory, or an S3 bucket). Set `index.html` as the entry point.

For GitHub Pages:

```bash
git init && git add . && git commit -m "Mono4D project page"
git branch -M main
git remote add origin <your-repo-url>
git push -u origin main
# then: Settings → Pages → Deploy from branch → main / root
```

## Customising

| What | Where |
| --- | --- |
| Links (paper / code / arXiv) | `index.html`, the `.cta` block in the hero |
| Authors, affiliations | `index.html`, `.authors` / `.affils` |
| Numbers in tables | `index.html`, search for the metric name |
| Colours | `assets/css/style.css`, `:root` variables |
| BibTeX | `index.html`, `#bibText` |
| Video captions / categories | `index.html`, each `.vcard` (`data-cat`: `subject`, `object`, `compare`) |

## Sources

* Figures: rendered at 2–3× from `CVPR_2027_Mono4D_arxiv/figures/*.pdf`, then downscaled
  and re-encoded to progressive JPEG.
* Videos: cropped to remove the slides' black mattes and padded white borders, scaled to
  1280 px wide, re-encoded as H.264 (CRF 24, faststart, audio stripped).
* `lpips_bubble_infer.pdf` in the source figures is not a PDF (it is a binary data blob),
  so the bubble chart is taken from the teaser figure instead.

## Accessibility / performance notes

* All images are lazy-renderable and progressive; videos use `preload="none"` and load only
  when they approach the viewport.
* Controls respect `prefers-reduced-motion`; all interactive elements are keyboard reachable,
  and the lightbox closes with `Escape`.
* Interactive point-cloud data is loaded on demand, separately from the paper and video assets.

## Interactive scenes

The **Interactive 3D** tab has six thumbnail-only selectable scenes. Playback animates the
foreground only; the camera remains fixed until the user drags or scrolls.
User camera displacement is bounded by the actual lateral, forward and maximum
combined displacement of each scene's reference camera path. Direct viewer links accept
an allowlisted `scene` ID, for example `assets/viewer/viewer.html?scene=phone-talk`.

| Scene ID | Foreground frames | Reference size | Playback |
| --- | ---: | --- | --- |
| `clip-b4b4a31ed1` (default) | 121 | 528×928 | 30 fps |
| `portrait-1b5553bf` | 121 | 528×928 | 30 fps |
| `phone-talk` | 49 | 1280×720 | 15 fps |
| `room-argue` | 49 | 1280×720 | 15 fps |
| `women-talk` | 49 | 1280×720 | 15 fps |
| `movie-v3` | 81 | 560×336 | 30 fps |

`assets/viewer/scene-catalog.json` selects each scene's aspect ratio, camera
limits, playback rate, asset directory and optional immutable CDN commit. All six
scenes use per-column byte deltas followed by gzip. The new clip and movie scenes use
approximately 587 MB of transport data; all source PLY frames and gaussians are
retained. Only the selected scene is loaded, and switching replaces the iframe
to release the previous scene's buffers and outstanding requests. Animation
starts after the full sequence has buffered and loops through the complete
foreground sequence without a separate 120-step camera reset. The viewer HUD
does not display frame numbers.

The three dialogue scenes additionally use per-point confidence sidecars under
`scenes/<id>/quality/`. Only points with both unusually weak local 3D support
and no nearby support in adjacent source frames have their opacity reduced.
Dense surfaces and distant subjects are retained; no frames or packed point
rows are removed. Regenerate these sidecars with:

```bash
python3 site/assets/viewer/build_foreground_quality.py
```

Women-talk additionally maps its foreground into the fixed frame-0 background
coordinates using background-only optical tracks. Two separate seated anchors
stabilize the near and far subjects' depth independently. Scaling along image
rays preserves their 2D poses and gestures while removing inconsistent 3D depth
that otherwise changes parallax against the sofa and piano. The small
`scenes/women-talk/stabilization.json` is applied to both means and covariance,
and the depth sorter uses the identical transform.

```bash
/opt/conda/envs/sharp/bin/python site/assets/viewer/build_women_stabilization.py
python3 site/tests/check_women_stabilization.py
```

Generate the new datasets from the original case directories, from the workspace root:

```bash
python3 site/assets/viewer/build_scenes.py portrait-1b5553bf phone-talk room-argue women-talk
python3 site/assets/viewer/build_scenes.py clip-b4b4a31ed1 movie-v3
python3 site/tests/check_viewer.py clip-b4b4a31ed1 portrait-1b5553bf phone-talk room-argue women-talk movie-v3
python3 site/tests/check_scene_assets.py
```

Generation requires NumPy and FFmpeg (on PATH, or passed with `--ffmpeg /path/to/ffmpeg`);
regression checks require Node.js. The
builder reads the original PLYs, camera files and reference clips without editing
them. The clip comes from `Mono4D/outputs_test_data_1207_v1_noloma/` and the
movie from `Mono4D/outputs_test_data_1207_v3_noloma_nocompress/`,
with export camera calibration recovered from their matching VGGT files. Their
lateral/forward limits are 0.025/0.2 and 0.05/0.2 respectively, sampled from the
same 120-step translation trajectory as the reference clips. The viewer keeps
the reference aspect ratio, including the first clip's 520×918→528×928 codec resize.
These positions use signed-log 16-bit coordinates so a distant background does not
reduce nearby surface precision. The shader and depth sorter decode the same
coordinates; depth buckets also use a log range to resolve nearby occlusions.
The asset check compares every frame's point count and sub-pixel reprojection
against its source PLY, verifies packed opacity, and checks the copied reference
video's SHA-256. Export rejects NaN opacity; positive infinity is a valid logit
for an opacity of one and is mapped to opaque.
New payloads load from the page's own asset directory. After committing them, set their `cdnVersion` entries to that
immutable data commit before publishing the page update.
