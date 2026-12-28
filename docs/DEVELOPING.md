# Developing PNG Streamer

A guide for someone who joins the project. The README describes what the program does. This file describes how the program is built and which rules the code follows.

## Run, test, build

```bash
python -m venv .venv && .venv/Scripts/activate          # Linux: source .venv/bin/activate
pip install -r app/requirements.txt -r requirements-dev.txt
python main.py                                          # run from source
python -m pytest                                        # about 380 tests, Qt runs offscreen, 3 minutes
pyinstaller --noconfirm packaging/pngstreamer.spec      # dist/PNGStreamer
dist/PNGStreamer/PNGStreamer --self-test                # smoke test of the build
```

Run from source, the program keeps its data in `./data` next to the checkout; `PNGSTREAMER_DATA` points it elsewhere.
A build run from a checkout's `dist` folder uses the checkout's `data` folder too.

To make a release, change the version in `app/version.py`. Then push a tag `vX.Y.Z` with the same version. The workflow `.github/workflows/release.yml` builds the Windows installer and the Linux AppImage. It makes a **draft** release. Users get an update only after you publish the draft. Only an installed program whose version equals a published release updates itself.

## Layout

| Path | What |
|---|---|
| `app/ui` | the Qt interface: `main_window.py`, `screens/` (one file per section), `widgets/`, `i18n.py` (the Qt part of the strings) |
| `app/ui/studio`, `app/studio` | the Studio window (Avatar, Events and Widgets modes) and the animation engine |
| `app/ui/studio/window.py` | `StudioWindow` (setup, close, the one-window accessors `current()` and `close_current()`); its methods live in mixins: `window_menus.py` (actions and menus), `window_chrome.py` (central area, options bar, status bar), `window_workspace.py` (modes, pages, tools, dock layouts), `window_scenes.py` (open, close, save scenes), `window_layers.py` (edit, layer, key and view actions), `window_mesh.py` (mesh bar); `window_parts.py` has the constants, `Dock` and `Transport` |
| `app/ui/studio/events_editor.py` | the Events mode: `EventsEditor`, the run log, and a re-export of every name from `events_model.py` (data and `BoardModel`), `events_items.py` (node, wire and frame items), `events_board.py` (`BoardView`), `events_library.py` (node list and templates), `events_inspector.py` (field builders) |
| `app/modules/events` | the event bus, the node graph engine (`nodes*.py`, `canvas.py`), actions, templates |
| `app/modules/widgets` | OBS widgets: store, animation, runtime |
| `app/modules/tts` | chat speech: engines (`neural.py` with sherpa-onnx, OneCore, SAPI, eSpeak), the queue (`service.py`), filters, the voice list and downloads (`voices_store.py`), your own voices (`custom_voices.py`) |
| `app/modules/twitch`, `twitch_chat.py` | Twitch sign-in, EventSub, rewards, anonymous chat reading |
| `app/modules/plugins` | the plugin host: plugins are child processes talking over stdin/stdout (`docs/plugins.md`) |
| `app/modules/audio_capture`, `slots.py` | audio sources and the avatar slots |
| `app/modules/web` | the local server: `guard.py` (refuses other web pages and rebound host names, checks the LAN token), `panel.py`, `widgets.py`, `api.py`, `server.py`; `web_manager.py` re-exports the public names |
| `app/i18n` | the strings without Qt: dictionaries, language state, `t()`, locale loading; `app/ui/i18n.py` adds the Qt translator |
| `app/assets` | fonts, the web panel, translations (`locales/*.json`) |
| `app/plugins` | built-in plugins |
| `packaging` | PyInstaller spec, Windows installer script, AppImage scripts |
| `tests` | pytest; `tests/studio` for the Studio |

## Rules the code follows

* **No comments in code** (`#`, `//`, `/* */`, `<!-- -->`). Names and small functions carry the meaning. Config files keep theirs.
* **Strings:** every string that the user sees needs an entry in the Russian and English dicts (`app/i18n/*.py`; `app/i18n/studio.py` for the Studio). It also needs an entry in the 11 other languages (`app/assets/locales/*.json`, `app/studio/locales/*.json`). Tests check that the languages have the same keys.
* **Node names** on the event canvas stay in English in every language.
* **Documentation** (README, CHANGELOG, `docs/`) is in English only.
* **Data** lives in `./data` and is never touched by updates. Schemas get new fields as defaults; do not break old files.
* **Network:** the program calls outside services only for chat, Twitch, update checks, and voice downloads. Voices come from GitHub and Hugging Face, and the program checks their hash. Anything else goes through a plugin.
* **Files from outside** (archives, voices, templates, plugins): unpack them into a temporary folder and apply size limits. Refuse paths that leave the folder. Then move the result into place. See `voices_store.py` and `custom_voices.py`.
* **Windows paths:** native libraries read the system code page, so a Cyrillic user name breaks them; see `neural.native_path`.
* **Commits** go to `dev`, one finished piece per commit.

## Things worth knowing

* **Speech engine licenses.** sherpa-onnx 1.13.8 is used because it still contains eSpeak NG (GPL-3), which Piper voices need. Version 2.x dropped it. This is why the program itself is GPL-3. Voices have their own licenses: see `docs/custom-voices.md` and `licenses/THIRD_PARTY_NOTICES.md`.
* **Custom voices:** the program converts a raw Piper model when you add it. It makes the tokens from the phoneme table and adds the engine information to the `.onnx` file. It drops multi-letter phonemes because the engine rejects them.
* **A flaky test:** `tests/test_widgets.py::test_browser_page_looks_like_the_studio` sometimes fails in the full run and passes alone. The cause is not found.
* **Linux:** the audio sources and `pw-record` were verified on a headless server only. Hotkeys, voices and the tray still need a run on a real desktop: `docs/linux-test-checklist.md`.
* **Not verified yet:** the built exe with a downloaded neural voice on a clean machine, and mixed Russian and English messages on real voices.
* **Parked ideas** are not in the repository (`docs/internal` is local to the author's machine). Ask the author.
