# manimgx-kit

**Two doors:**
1. **Run ManimGX fast on Colab's T4 GPU** -> [`colab/`](colab/) (GPU profile, `%%manimgx` magic, batch render) — the original Manimgx-colub, unchanged. Old links redirect here.
2. **Build BIG 3D worlds that render fast** -> [`gxturbo/`](gxturbo/) (bind thousands of objects into one mesh; measured 27x on moving 2,000-box scenes; independent per-instance motion, sun+shadows+AO friendly). Start with [`gxturbo/AGENT-GUIDE.md`](gxturbo/AGENT-GUIDE.md).

---


A Google Colab GPU profile and sequential render helper for [ManimGX](https://github.com/academa-labs/manimgx).

This project does **not** fork or patch ManimGX's rendering engine. It installs the official native wheel and configures Colab's mounted NVIDIA graphics libraries so wgpu can use the T4/Vulkan adapter instead of silently falling back to CPU `llvmpipe`.

## Quick start

**One-click:** [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/myabdur2121-cpu/Manimgx-colub/blob/main/colab/ManimGX_Notebook.ipynb) — the full tour: CE-style scenes, live progress bars, sun shadows & PBR, shell commands, benchmarks.



1. Open [`colab/ManimGX_Colab.ipynb`](colab/ManimGX_Colab.ipynb) in Google Colab.
2. Select **Runtime → Change runtime type → T4 GPU** (or another supported NVIDIA GPU).
3. Run the notebook cells in order. The GPU guard must report `Vulkan`, `DiscreteGpu`, and the NVIDIA adapter before you render.
4. Edit the example scene or use your own. The Colab speed profile uses 1920×1080 at 60 fps and x264 `ultrafast` (CRF 23). This renders quicker but creates larger files; use `--preset medium` when smaller files matter more than speed.

The current profile expects the NVIDIA GLX/EGL libraries already exposed by a Colab GPU runtime. It creates temporary Vulkan/EGL manifests in `/content`; it does not replace the host driver. On a CPU runtime or if those libraries are missing, the guard stops rather than reporting a CPU render as a GPU run.

## Included phased-array scene

The repository includes [`videos/phased_array_two_min.py`](videos/phased_array_two_min.py), a mixed 2D/3D, two-minute phased-array visualization. Follow the [reproduction guide](colab/README.md#reproduce-the-phased-array-video) to render it with explicit `ql`, `qm`, or `qh` profiles and save a timing report. Its experimental updater optimization is available through the wrapper's opt-in `--experimental-fast-updates` flag; without the flag, the original render path remains the default. The MP4 outputs are intentionally git-ignored; the source is the reproducible artifact.

If Colab shows a GPU in `nvidia-smi` but ManimGX still runs slowly, see [Troubleshooting: GPU visible, CPU rendering](TROUBLESHOOTING.md). The root cause we encountered was a missing Vulkan ICD **and** EGL vendor registration, which left ManimGX on CPU `llvmpipe` despite the T4 being present.

## `%%manimgx` — notebook magic (ManimGL-style loop)

Write the scene in a cell, run it, watch the MP4 inline — the same daily
loop `manimgl-colab` gives ManimGL:

```python
!git clone https://github.com/myabdur2121-cpu/Manimgx-colub.git
!pip install -q manimgx==0.1.1
import sys; sys.path.append("/content/Manimgx-colub/colab")
import gx_magic; gx_magic.setup()   # manifests + GPU guard + magics
```

```python
%%manimgx -qh MyScene
import manimgx as m
class MyScene(m.Scene):
    def construct(self):
        self.play(m.Create(m.Circle()))
```

| Piece | What you get |
|---|---|
| quality flags | `-ql` 854×480/15 · `-qm` 1280×720/30 · `-qh` 1080p/60 · `-qp` 1440p/60 · `-qk` 4K/60, vertical 9:16 `-sql/-sqm/-sqh/-sqk` (Shorts/Reels), plus `--resolution WxH --fps N` overrides |
| cache | unchanged cell + settings ⇒ instant replay of the stored MP4 (measured <0.1 s); `--no-cache` forces a render; key covers source, settings, plugins and wheel version |
| display | inline HTML5 player after every render; `--no-display` to skip; >25 MB falls back to a file-path notice |
| download | `%manimgx_download` — browser-download the last MP4 |
| plugins | `%manimgx_plugins add /content/my_pkg` — importable in scenes (CE-style API; ManimGL plugins are not compatible) |
| LaTeX | nothing to install — ManimGX bundles Typst + mitex, `Tex` works offline |
| speed | `--preset/--crf` pass-through; `--fast-updates` opt-in (verified bit-identical on T4, ~23 % on the phased-array scene) |
| guard | refuses to call a CPU adapter a GPU run; `--cpu` renders on llvmpipe deliberately |
| status | `%manimgx_status` — adapter, cache size, render counts |
| append (experimental) | `--append` — partial-scene cache: see below |
| warm worker | `%manimgx_warm on` — resident engine process; on a T4 a small scene re-renders in **0.03–0.45 s warm vs ~0.9 s cold** (first warm render pays ~2 s init); output verified bit-identical to the CLI (framemd5); auto-restarts on flag/plugin changes; crashes fall back to the CLI |

Verified on a Colab T4: fresh render + inline embed, cache replay, quality
flags, resolution/fps overrides, plugin import inside a scene, and the
GPU guard.

## ManimCE-style output — bars, errors, verbosity

The magic and the shell command speak ManimCE's dialect exactly
(semantics taken from manim v0.18.1 `scene.py`):

```
Animation 0: Create(Square): 100%|██████████| 120/120 [00:02<00:00, 55.2it/s]
Waiting 1: 100%|██████████| 60/60 [00:00<00:00, ...]
Animation 2: Rotate(Square), etc.: 100%|██████████| 121/121 [...]
✅ Demo — 3.6s wall (engine: 3.16s) · 1920x1080 60fps ultrafast crf23 · 0.6 MB
```

- **One tqdm bar per play** with CE's exact labels (`Animation N: First(Mobject)`,
  `, etc.` when several run together, `Waiting N` for waits).
- `--progress_bar display|leave|none` — CE semantics; `display` (default)
  replaces each finished bar with the next, `leave` keeps every line.
- `-v WARNING` (or `ERROR`, …) — CE verbosity: info lines go quiet,
  only the bars and errors remain.
- **Errors come as CE-style rich panels** trimmed to *your* code — the
  failing line of the cell with context, not an engine traceback. In the
  magic and in the shell, for load-time and deep in-play errors alike.

## `!manimgx` — shell command

`gx_magic.setup()` also installs a `manimgx` launcher on `PATH`:

```sh
!manimgx render scene.py MyScene -qh          # CE bars + CE error panels
!manimgx render scene.py MyScene -s           # last frame → PNG
!manimgx render scene.py MyScene --classic    # the original GX renderer
!manimgx inspect scene.py                     # any other subcommand →
                                              # delegated to the original CLI
```

`render` accepts the same flags as the magic (quality presets, vertical
presets, `-r WxH`, `--fps`, `--preset/--crf`, `-s/--image`, `-v`,
`--progress_bar`, `-o out.mp4`). Everything that is not our CE-style
`render` is handed to ManimGX's own CLI untouched — storyboards and
layout reports keep working.

## Static scenes (no `self.play`) → PNG, automatically

A play-less scene has zero animation frames. Instead of writing a
useless zero-frame video (vanilla ManimGL writes a broken 262-byte MP4
there), both the magic and the shell detect it after the dry pass and
save **the last frame as a PNG**, show it inline, and print a tip:

```
🖼️ OnlyAdd — last frame in 3.0s · 1920x1080 PNG · 0.01 MB
💡 Static scene (no animations) — add self.play(...) or self.wait(2) for a video.
```

Repeat runs replay the PNG from cache. Explicit `-s` gives the same
poster-frame for *any* scene (it skips all drawing except the final
frame — a 1080p poster takes ~0.5 s).

## Fonts — built-ins and the kit

ManimGX **bundles its fonts**: the default `Text` font is **New Computer
Modern** (the classic LaTeX/3b1b look), `"sans-serif"` is Noto Sans,
`"monospace"` is DejaVu Sans Mono, and Noto fallbacks cover Bengali and
the other Indic scripts, Arabic, CJK, emoji — so plain `Text("আমার সোনার
বাংলা")` already renders correctly on every machine, no install needed.
`Tex`/`MathTex` need **no LaTeX either** (Typst + mitex are bundled).

Want specific families by name? One call:

```python
import gx_magic
gx_magic.install_fonts()   # ≈8 MB once, SHA-256 pinned, Fontconfig-registered
```

| | Families |
|---|---|
| English | CMU Serif · STIX Two Text · Crimson Pro · Inter · JetBrains Mono |
| Bengali | Noto Serif Bengali · Noto Sans Bengali · Hind Siliguri · Tiro Bangla · Baloo Da 2 · Atma · Galada |

Previews: [Bengali](docs/font-kit-bengali.png) · [English](docs/font-kit-english.png)

```python
Text("আমার সোনার বাংলা", font="Noto Serif Bengali")
Text("শিরোনাম", font="Baloo Da 2")
```

**Pick once, reuse forever** — the font profile (saved to JSON,
auto-reloaded):

```python
from gx_fonts import set_profile, T, M, Ty
set_profile(bangla="Noto Serif Bengali", english="CMU Serif",
            math="", mono="JetBrains Mono")   # "" = NCM Math default
Ty('ধরি #text(fill: yellow)[ভর] $m$, শক্তি $E = m c^2$')  # এক লাইনে সব
```

Math alternates in the kit: STIX Two Math · TeX Gyre Pagella/Termes
Math · Fira Math · Noto Sans Math. Full guide (mixed-language recipes,
gotchas, agent notes): [docs/fonts-and-mixed-text.md](docs/fonts-and-mixed-text.md).

Without installing, a one-off font file also works directly:
`Text(..., font="Noto Serif Bengali", font_paths=["/content/fonts"])`
(directories of TTFs, searched with subdirectories). **Watch out:** a
family found nowhere does **not** error — GX silently falls back (Latin →
New Computer Modern, Bengali → its bundled fallback face). The same kit
ships in [manimgl-colab](https://github.com/myabdur2121-cpu/manimgl-colab)
(`mc.install_fonts()`), so both engines see the same names.

## All flags

| Flag | Where | Effect |
|---|---|---|
| `-ql` / `-qm` / `-qh` / `-qp` / `-qk` | magic + shell | 854×480@15 · 1280×720@30 · 1920×1080@60 · 2560×1440@60 · 3840×2160@60 |
| `-sql` / `-sqm` / `-sqh` / `-sqk` | magic + shell | 9:16 vertical: 480×854@15 · 720×1280@30 · 1080×1920@60 · 2160×3840@60 |
| `--resolution WxH` (shell: `-r`) | magic + shell | custom pixels; beats presets |
| `--fps N` | magic + shell | frame rate on top of any preset |
| `--preset P` / `--crf N` | magic + shell | x264 speed/size & quality |
| `-s` / `--image` | magic + shell | last frame as PNG (poster/thumbnail) |
| `-v LEVEL` | magic + shell | CE verbosity; `WARNING`+ = bars only |
| `--progress_bar display\|leave\|none` | magic + shell | CE progress-bar modes |
| `-o PATH` | shell | output file (`.png` corrected for static/`-s`) |
| `--classic` | shell | the original ManimGX renderer + storyboard |
| `--display-width W` / `--display-height H` | magic | notebook player size in px (other side auto); never touches the file |
| `--no-display` / `--no-cache` / `--cpu` / `--append` / `--fast-updates` | magic | as described above |

### `--append` — experimental partial-scene cache

ManimGX has no `-n start,end` entry point, but its public `FrameSink` API
draws a frame **only when its pixels are asked for**. `--append` uses
that: when the cell is an *append-only* edit (the previous cell text is
still there, unchanged, at the top, with new plays added after it), the
already-rendered head is fast-forwarded without drawing, only the new
tail is drawn and encoded, and the cached head video and the new tail are
stitched losslessly (`ffmpeg -c copy`).

```
%%manimgx -qh MyScene --append
# previous cell text, unchanged ...
#     ... new self.play(...) lines added at the end
```

Safety: two guards — the old cell text must be a prefix of the new cell,
and one boundary frame is drawn and compared against the cached video.
Any mismatch, a scene with sounds, or a scene that got shorter falls back
to a full render with a printed reason. The tail's raw frames were
verified **bit-identical** to a full render's frames at the same indices
(sha256 per frame); the stitched file differs from a one-shot encode only
by encoder artifacts (SSIM 0.9999 measured). The render runs in a
throwaway subprocess, so the engine never stays resident in the kernel
(a resident engine measurably slowed later renders ~3× on a T4).

Honest expectations (all measured on one T4 session): append skips the
head's *drawing and encoding*, but Python-side state stepping still runs.
Updater-heavy scenes at low res gain little (phased-array `-ql`: 101.5 s
append vs 108.6 s full); draw-bound scenes at high res gain a lot
(96×96 `Surface`, 4K60: **13.9 s vs 27.2 s — 2.0×**). Scenes that render
in a few seconds are faster with a plain full render (the subprocess
costs ~1 s).

## Multi-scene pipeline

For repeated scenes, upload `colab/render_batch.py` and the scene files to `/content`, then run them sequentially in one process:

```sh
python /content/render_batch.py \
  /content/scene_a.py:SceneA /content/scene_b.py:SceneB \
  --resolution 1920x1080 --fps 60 --preset ultrafast
```

This reuses the process-wide wgpu device and pipeline caches, avoiding one GPU initialization per scene and avoiding multiple processes contending for one GPU. It writes MP4s and `render-batch.json`. Unlike the official `manimgx render` CLI, it does not generate storyboards or layout reports; use that CLI when those QA artifacts are needed.

## Flags and knobs

Every speed knob is opt-in or documented with measured numbers; defaults favor correctness over speed.

| Knob | Where | Default | Effect |
|---|---|---|---|
| `--profile ql/qm/qh` | `render_profile.py` | `qm` | maps Manim-style quality names to explicit resolution/fps (GX has no `-ql` aliases) |
| `--preset` / `PRESET` | wrapper, batch, notebook | `ultrafast` | x264 speed-vs-size: `ultrafast` ≈3.5–4× faster, ~14× larger files than `medium` ([report](colab/benchmark-report.md)) |
| `--crf` | `render_profile.py` | 25 | x264 quality; lower = better/larger |
| `--experimental-fast-updates` (env `MANIMGX_EXPERIMENTAL_FAST_UPDATES=1`) | wrapper / scene | **off** | memoizes unchanged updater inputs in the phased-array scene: **~23 % faster, verified bit-identical on T4** (framemd5, 1801 frames — see report); stays opt-in because the guarantee is only as good as the memo keys |
| `VK_DRIVER_FILES`, `VK_ICD_FILENAMES`, `__EGL_VENDOR_LIBRARY_FILENAMES`, `LD_LIBRARY_PATH` | GPU profile | set by notebook | register Colab's mounted NVIDIA libs so wgpu picks the T4 instead of silent `llvmpipe` — the core trick of this repo |

## Diagnostics and benchmark

- [`colab/diagnostics.py`](colab/diagnostics.py): verifies the actual adapter and performs warm/cold-aware CLI timing.
- [`colab/benchmark-report.md`](colab/benchmark-report.md): measurements from a real Colab T4 runtime, plus limitations and exact settings.
- [`colab/README.md`](colab/README.md): detailed setup and fair-comparison guidance.

Colab GPU availability and contention vary. The included results are a smoke test, not a timing guarantee for every scene or GPU model.

## History and sister project

- [CHANGELOG.md](CHANGELOG.md) — every feature with its verifying commit.
- [manimgl-colab](https://github.com/myabdur2121-cpu/manimgl-colab) — the
  same treatment for **ManimGL** (3b1b's engine): venv setup, `%%manimgl`
  magic, NVENC, warm mode, `!manimgl` launcher. The two share one design
  language, so switching engines does not mean switching habits.

## Attribution and scope

ManimGX is maintained by Academa Labs; this repository only supplies a Colab deployment profile and helpers. ManimGX's own source, trademarks, bundled components, and licenses remain with their respective owners. See the upstream [ManimGX repository](https://github.com/academa-labs/manimgx) and its license notices.

## Optional vector SVG importer plugin

The kit also includes an **opt-in** SVG paint/clip compatibility plugin at
[`plugins/svg_vector/`](plugins/svg_vector/). It does not patch or replace ManimGX's
stock importer unless a scene explicitly calls its installer.

After `gx_magic.setup()` has registered notebook magics, add the plugin directory:

```python
%manimgx_plugins add /content/manimgx-kit/plugins/svg_vector
```

Then use it in a scene:

```python
from manimgx import SVGMobject
from svg_vector import install_svg_paint_patch

install_svg_paint_patch()  # before constructing SVG mobjects
art = SVGMobject("/content/art.svg")
```

The plugin handles vector-native linear-gradient paint and a supported subset of `clipPath`;
other SVG features retain best-effort fallbacks. See its [README](plugins/svg_vector/README.md)
for setup, limitations, a sample scene and a standalone regression test. This plugin is a
companion module, so its import is `from svg_vector ...`; it does not add `manimgx.svg_vector`
to the official ManimGX package.
