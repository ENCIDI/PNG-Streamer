# 🎙️ PNG Streamer 🚀

![Python Version](https://img.shields.io/badge/Python-3.13%2B-blue?logo=python&logoColor=white)
![Framework](https://img.shields.io/badge/UI-Qt%20(PySide6)-41CD52?logo=qt&logoColor=white)
![Backend](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)
![Platforms](https://img.shields.io/badge/Platforms-Windows%20%7C%20Linux-informational)
![License](https://img.shields.io/badge/License-GPL--3.0-blue.svg)

**PNG Streamer** is a desktop app for streamers and content creators. It animates your PNG avatar (PNGTuber / VTuber overlay) from your microphone in real time and serves a transparent web widget you add to OBS Studio as a Browser Source. Start with a few frames switched by volume, or build a fully rigged avatar in the built-in **Studio** (beta): layers, keyframed clips, a state machine graph with timed transitions, physics and mesh deformation. On top of that: a control panel on your phone and a Twitch chat overlay.

> [!NOTE]
> The interface is available in English, Russian, Ukrainian, Spanish, Portuguese (Brazil), German, French, Italian, Polish, Turkish, Japanese, Korean and Simplified Chinese — the language is detected from your system and can be changed in **Settings**.

---

### 🌟 Key Features

*   🖥️ **Native Qt interface:** dark graphite theme with a lime accent, works the same on Windows and Linux (X11 and Wayland). Eight sections — **Launch**, **Sound**, **Images**, **Chat**, **Rewards**, **Voice**, **Web panel**, **Settings**.
*   🎭 **Image profiles in two modes:**
    *   **Simple**: frames by volume, random blinking and shake.
    *   **Advanced** (beta): the avatar is a scene made in the **Studio** (see below).
    *   **In OBS** sets where the avatar stands in the Browser source.
*   🎬 **Studio (beta):** layer rig with pivots, keyframed clips with curves on a timeline, layered **state machines** drawn as a graph with transitions edited on their own timeline (exit time, markers, cross-fade, curves), sequences, parameters driven by the microphone, blinking, keyboard, mouse or hotkeys, **physics and modifiers** (spring, look, noise, wave, drive) and **mesh deformation** (warp grid and blend shapes). Undo/redo, autosave and version history.
*   🧩 **ORA import with auto-rig:** export your layers from Krita, GIMP or another editor as `.ora`; mouth, eyes, hair, ears and tails are wired automatically by layer names.
*   📱 **Web control panel:** turn your phone, tablet or laptop into a Stream Deck — reactions, toggles, sliders, sequences, profile switches, the live avatar, the microphone level and chat. Scan the QR code in the app, no IP addresses to look up. The screen does not go to sleep while the panel is open.
*   💬 **Twitch chat overlay:** a separate browser source for OBS with names, colors, Twitch and 7TV emotes; messages removed by moderators disappear. Font, colors, layout and animation are yours to set. Read anonymously — no login.
*   🧠 **Events:** a node graph of "when this happens, do that" — Twitch events, keys, timers and the microphone drive the avatar, widgets, chat, rewards and speech (beta).
*   🧩 **Widgets for OBS:** animated alerts and live overlays (boss health, auctions, votes) with their own timelines (beta).
*   🔊 **Chat speech:** offline neural voices you download once, your own voices from Piper models, system and cloud voices.
*   🔌 **Plugins:** OBS, StreamElements, Streamlabs, HTTP, ElevenLabs, Piper, and your own.
*   🟣 **Twitch account:** follows, subs, cheers, raids and channel point rewards as events; manage rewards from the app.
*   🖥️ **Several avatars at once** and an audio source of your choice: microphone, system audio or one program.
*   👀 **Live preview:** see exactly what OBS will show. The volume meter shows every frame's thumbnail on its threshold and highlights the active one.
*   🎤 **Microphone monitoring:** real-time RMS volume capture.
*   🎧 **Sound profiles:** audio system, device, noise suppression (adaptive or fixed) and a compressor that tames screaming and laughing — applied live while you edit.
*   🧙 **Setup wizard** and 🎯 **thresholds from your voice:** stay quiet for 3 seconds, talk for 6 — the noise gate and frame thresholds are set automatically.
*   ⌨️ **Global hotkeys** (Windows) and a 🎛️ **remote control API** for Stream Deck, Touch Portal, Bitfocus Companion or system shortcuts.
*   📦 **Avatar packs:** export a simple or Studio avatar into one `.pga` file (a Studio scene alone is a `.pgs`) and import it with a double click — easy to share or sell.
*   🌐 **Real-time OBS widget:** fed over WebSocket (60 frames per second for Studio avatars) with all images preloaded — no lag and no flicker.
*   📥 **System tray**, 🔄 **automatic updates** from GitHub Releases that never touch your data, and ⚙️ **start with the system**.

---

### 📦 Installation

Download the latest version from the [Releases](https://github.com/ENCIDI/PNG-Streamer/releases) page.

#### 💻 Windows
Run `PNGStreamer-Setup-X.Y.Z.exe`. The installer does not need administrator rights: it lets you choose a folder (by default `%LOCALAPPDATA%\Programs\PNGStreamer`) and whether to create Start menu and desktop shortcuts.

> [!NOTE]
> The installer is not code-signed yet, so Windows SmartScreen may warn about an unknown publisher on the first run: click **More info → Run anyway**.

#### 🐧 Linux
Download `PNGStreamer-X.Y.Z-x86_64.AppImage`, make it executable and run it:
```bash
chmod +x PNGStreamer-*-x86_64.AppImage
./PNGStreamer-*-x86_64.AppImage
```
On the first start the app offers to move itself into a permanent folder (by default `~/Applications/PNGStreamer`) and to add itself to the applications menu and the desktop. You can also choose **Run from here**.

> [!TIP]
> *   On **GNOME** the tray icon needs the [AppIndicator](https://extensions.gnome.org/extension/615/appindicator-support/) extension (preinstalled on Ubuntu). Without a tray, closing the window quits the app.
> *   If the AppImage does not start because FUSE is missing, install `libfuse2` / `fuse` or run it with `--appimage-extract-and-run`.

#### 🛠️ From source (development)
Requires Python 3.13+.
```bash
python -m venv .venv
# Windows: .\.venv\Scripts\activate    Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
python main.py
```
On Windows `PNGStreamer.bat` does all of this automatically (including installing Python 3.13 via winget). On Linux, install `libportaudio2` from your distribution first.

---

### 🎬 Setting Up OBS Studio

1. Open **Launch**, pick a sound profile and an image profile, then click **Start**.
2. Click **Copy** next to the address (default `http://127.0.0.1:8642/widget`).
3. In OBS Studio add a **Browser** source and paste the address into the URL field.
4. Set the size, e.g. `600` × `600`. The background is transparent.

---

### 🖼️ In OBS: where the avatar stands

In **Images**, the **In OBS** card of every profile sets where the avatar stands in the Browser source: anchor (e.g. bottom center), scale, offset and a horizontal flip. Drag the preview, the wheel scales, a double click puts it back. Profiles with differently sized images then stay in place when you switch between them.

### 🎬 Advanced profiles and the Studio (beta)

> [!WARNING]
> The Studio, including its **Events** and **Widgets** modes, is in **beta**: it is still being finished, expect bugs and changes. Scenes save automatically, and **History** rolls back to earlier versions.

An advanced profile uses a **scene** made in the **Studio** and decides how it is driven on stream; the scene itself only describes what the avatar can do. One scene can serve several profiles with different settings.

**In the profile (Images → Advanced):**
*   **Scene** — pick one from the library or create a new one (from the profile's frames, an `.ora` file or empty). **Open in the Studio** edits it.
*   **Control** — a row per input of the scene with its source: microphone volume (with the response — even, sensitive to quiet or loud only — the volume where it starts and where it is full, attack and release), speaking / start / end of a phrase (with a volume threshold), the blink timer (with its interval), the mouse, the keyboard, time, or **manual** — a hotkey (Windows; toggle or hold), a button on **Launch**, the web panel and the API.
*   **In OBS** works as in simple mode (see above).

**The Studio** is a separate window: the **Studio** button in the sidebar or **Open in the Studio** in a profile. It is laid out like DaVinci Resolve — pages at the bottom (`Shift+1…5`), each with its own panels around one viewer:
*   **Media** — the scene library (create, import and export `.pgs`, duplicate, rename, delete; a scene used by profiles cannot be deleted) and the scene's images.
*   **Rig** — layers, pivots, rest pose, meshes and modifiers. Drop images onto the viewer or the layers to add them. Drag to move; drag the gizmo's corners to scale, its handle to rotate and its cross to move the pivot. Shift+click or a box selects several layers; `Delete`, `Ctrl+C` / `Ctrl+V`, `Ctrl+D` work on the selection. Moving snaps to the canvas and other layers with guides (**Snap**, `Alt` turns it off); `Ctrl+0` is 100%. **Canvas size** has presets, “fit the content” and an anchor.
*   **Animation** — the clip bin (length, repeat, where each clip plays) and a big timeline grouped by layer. With **Auto-key** on, every change writes a key at the playhead of the selected clip; with it off, only properties that are already animated get keys. `I` (or the **Key** button) keys the selected layer's position, rotation and scale; the ◆ beside each property in the inspector adds or removes its key and shows whether it is animated. Click a key on the timeline to edit its time, value and easing in the inspector; `[` / `]` jump between keys. Box selection, dragging keys, copy/paste and sequences. **Curves** shows the values over time as curves: drag key points in time and value, double click adds a key; beside it the easing of the selected segment. **Onion skin** shows the layer at its previous and next key. Transport keys like in an editor: `L` play, `K` stop, `J` back, `,` / `.` one frame, `Home` / `End`, `Ctrl+Space` play/pause.
*   **Logic** — the state machine graph. Drag from a state's output dot to another state to create a transition. Click a transition's arrow to open its timeline: exit (any time / end of clip / marker / exact time), cross-fade length, curve and offset. The timeline opens as a floating panel that × closes; dock it like any other panel to keep it in view. The avatar runs live with your microphone.
*   **Test** — the whole avatar with the live microphone, buttons for every input and a **Now** panel: the current state of every logic layer, running sequences and input values. Pick a profile that uses the scene to preview it with that profile's controls (thresholds, blinking) — exactly as in OBS; the mouse is real and **Typing** simulates the keyboard.

The **?** button offers the **interface tour** and hands-on **lessons** (first animation, a reaction on a button, mesh deformation): each lesson runs on a copy of the scene, rings the place to act and moves on by itself when the step is done. The first time the Studio opens, the tour shows where everything is (a tutorial scene is made from the sample frames if the library is empty); the **?** button replays it. In **Rig**, **+** adds a layer from an image, imports images as layers or adds a group; the eye and lock icons hide and protect layers.

Scene concepts:
1. **Inputs** connect the scene to the profile: number, toggle or reaction, with a suggested source used for the preview and as the starting setting in profiles.
2. **State machines** are layers: each one can override or add to the layers below and can be limited to part of the rig with a mask (e.g. only the mouth). Blend states mix clips by an input.
3. **Sequences** are short timelines of clips — a wave, a dance — played by a trigger or from the panel.
4. **Modifiers** run on top of the animation: *spring* (hair, ears and tails swing by themselves), *look* (follow the mouse), *noise*, *wave* (breathing) and *drive* (any property from an input).
5. **Mesh:** pick the mesh tool, select a layer and click **Enable mesh** in the tool bar. In **Points** mode click a point (Shift adds, drag a box for several) and drag points, edges or the whole selection; the selection box scales from its corners and rotates from its handle; arrows nudge, `Ctrl+A` selects all, **Softness** lets the neighbours follow, **Reset** puts points back. **Brush** mode pushes the points under the brush (`Alt`+wheel changes the size). Each shape is a saved deformation whose weight is keyframed like any other property.

`Ctrl+Z` / `Ctrl+Shift+Z` undo and redo everything, `F` fits the viewer, `Space`+drag pans. Every change is saved within a second, when you switch scenes and when the Studio or the app closes; **History** restores earlier versions. Closing the main window to the tray keeps the Studio open, quitting the app from the tray closes it.

**ORA auto-rig by layer names** (English or Russian): a group or layers with *mouth* + *open*/*closed* become a mouth driven by volume (several *open* layers become stages: a little open, wide open…); *eye* + *open*/*closed* — blinking; *hair*, *ear*, *tail*, *braid* — spring physics.

### 🧠 Events (Studio mode)

**Events** is a node graph of "when this happens, do that", drawn in the Studio's **Events** mode. One board serves the whole program.

*   **Triggers:** chat message and command, follow, subscription, gift subs, cheer (bits), raid, channel point reward, donation, channel event, banned user, a key (press it instead of typing its name, `Ctrl+`/`Alt+` combinations, or a random key), the API, custom events, a timer, the microphone, the app.
*   **Flow:** if, cooldown, chance, random, sequence, switch, loops (including while), wait, once, gate, counter, functions, try, stop, wait for an event.
*   **Data:** text, compare, logic, math, lists and for-each, viewer, field, time, typed variables.
*   **Actions:** the avatar (a reaction, a sequence, which avatar), switch the profile, write to the chat, grant or refund a reward, show a widget, speak aloud, log, publish an event, and anything a plugin adds.
*   Wires carry values and the program refuses impossible wires with a reason. Values are shown on the wires, a run can be replayed, groups can be switched off with one button, and a group can be saved as a **template** or exported as a `.pgg` file (widgets travel inside it). Ready-made boards (a chat boss, an auction, a yes/no vote) are in the library.
*   The same events can fire from buttons on the web control panel.

A short tour and hands-on lessons are in the **?** button. Events from Twitch need a sign-in (see below).

### 🧩 Widgets for OBS (Studio mode)

**Widgets** are overlays for OBS made in the Studio's **Widgets** mode from text, images, shapes, progress bars and sounds. A widget is either an **alert** that appears for a moment, or an **overlay** that stays on screen and shows live values (a chat boss's health, an auction bid, a vote count). Each widget has its own keyframed animation with a timeline, easing curves and presets, can pick a random image from a pool, and has its own address (`/w/<name>`) to add as a Browser source. The Studio preview and OBS draw them by the same rules. Widgets are driven by the Events graph (the **Widget** action and the marker trigger) and are shared as `.pgw` packs.

### 🔊 Chat speech

The **Voice** section reads chat messages, donations and rewards aloud.

*   **Neural voices** (built in, offline): download a voice once and the sherpa-onnx engine speaks it on your computer without the internet. The **Voice catalog** reads the list of available voices from GitHub each time, with search and filters by language and license; each voice's license is read from its card. Downloads are checked with SHA-256 and can be resumed.
*   **Your own voices:** drop a Piper model (`.onnx` with `.onnx.json`), an archive, a folder or a `.pgvoice` file onto the catalog; it is checked, converted when needed and test-spoken. Voices can be exported as `.pgvoice`. See [`docs/custom-voices.md`](docs/custom-voices.md). A voice you add has an unknown license: voices of real people and game characters are protected by rights and used at your own risk.
*   **System voices** (Windows, SAPI, RHVoice, speech-dispatcher, eSpeak NG) and cloud voices through plugins.
*   The next phrase is prepared while one plays, the voice follows the script of the message (Cyrillic or Latin), and there are word replacements, a banned-word list, emoji removal, queue limits and skipping messages that waited too long. Moderators can skip with `!skip`.

### 🔌 Plugins

A plugin is a small program the app starts as its own process; it adds events, actions or voices. Built in: OBS control, StreamElements, Streamlabs, an HTTP request, ElevenLabs voices and the Piper program. Install more from a `.pgx` file in **Settings → Plugins**. A plugin has the same rights as the app, so install them only from sources you trust. See [`docs/plugins.md`](docs/plugins.md) to write your own.

### 🟣 Twitch sign-in and rewards

**Settings → Twitch account** signs you in with a code you confirm on twitch.tv, no password is typed into the app. It gives the Events graph follows, subscriptions, cheers, raids, reward redemptions and the right to write to the chat. The **Rewards** section lists every channel point reward with its full settings; the rewards this app made can be edited and deleted there. Tokens are stored in the system keychain (DPAPI on Windows). The chat overlay below needs no sign-in.

### 🖥️ Several avatars and the audio source

The **Launch** section has a tab per avatar, so several avatars can run at once, each with its own sound profile, microphone, blinking and Studio setup. A sound profile takes its input from a microphone, from **system audio** or from **one program** (Windows; on Linux through PipeWire).

### ⌨️ Hotkeys and the API

**Windows:** in the profile's **Control** card, set an input's source to **manual** and press a combination in its **Hotkey** field (e.g. `Ctrl+Shift+1`). It works while the app is minimized. **Linux:** click **Copy command** and bind the copied command to a shortcut in your keyboard settings (KDE, GNOME…).

While the OBS server is running, any tool that can open a URL can control the avatar (GET or POST, names are case-insensitive, an id or a number works too):

```text
http://127.0.0.1:8642/api/param/angry            fire a reaction / flip a toggle
http://127.0.0.1:8642/api/param/size?value=0.5   set a slider or a toggle
http://127.0.0.1:8642/api/sequence/wave          play a sequence
http://127.0.0.1:8642/api/profile/Fox            switch the image profile
http://127.0.0.1:8642/api/sound-profile/Night    switch the sound profile
http://127.0.0.1:8642/api/status                 current state (JSON)
http://127.0.0.1:8642/api/state                  parameters and sequences of the active avatar (JSON)
http://127.0.0.1:8642/api/profiles               all profiles (JSON)
```

**Stream Deck:** use a "Website" / HTTP request action (for example the *API Ninja* or *Web Requests* plugin). **Bitfocus Companion:** the *Generic HTTP* module. **Touch Portal:** the *HTTP GET* action.

### 📱 Web control panel

1. Open **Web panel → Connect** and turn on **Access from other devices**. It is off by default.
2. Scan the QR code with your phone's camera (or open the link). The device must be on the same Wi-Fi network. If the computer has several networks, pick the right address in the list.
3. On Windows the firewall may ask once whether to allow the app — allow it for **private networks**.

The link contains a secret key; after the first visit the device remembers it. **Disconnect all devices** creates a new key, and old links stop working. The panel shows the active avatar's reactions, toggles, sliders and sequences, the image and sound profiles and, if enabled, the chat. The **⛶** button in its header switches to full screen; added to the home screen it opens like an app. The screen stays on while the panel is open (tap once if the browser asks).

**Your own layout** (**Web panel → Layout**): until you change anything, the panel shows everything the active avatar has. The editor is a grid like a Stream Deck: drag widgets from the list onto the cells, move them, resize them by the corner (a slider taller than wide becomes vertical) and split them into pages with their own number of columns. Widgets: reaction, toggle and sequence buttons, sliders, image and sound profile buttons or switchers, headings, the microphone level, the Twitch chat and the live **avatar**. Buttons get their own labels and colors. Everything is saved at once and appears on connected devices right away; **Ctrl+Z** undoes, **Open panel** shows the result in your browser. Buttons point at parameter ids, so one layout works for several avatars — cells of what the active avatar does not have stay empty.

### 💬 Twitch chat overlay

1. In **Chat**, enter your channel name (or paste its link) and turn on **Connect chat**.
2. Add another **Browser** source in OBS with `http://127.0.0.1:8642/chat` (e.g. `400` × `600`).
3. Set it up next to a live preview. Changes reach the overlay in OBS without reloading it.
    *   **Twitch chat** — the channel, the connection and the OBS link.
    *   **Appearance** — font and size, text and background colors, background opacity, corner radius, emote size, text shadow, Twitch name colors; new messages at the bottom or the top, left or right alignment, full width, and the entrance animation (slide, fade or none). **Reset** brings back the default look.
    *   **Messages** — how many are shown and how long they stay (0 — forever); bots (Nightbot, StreamElements…), !commands, messages with links and chosen users can be hidden.

Chat commands, bits, subs, gift subs and raids are handled in the **Events** graph (above), not in the chat settings.

The chat is read anonymously, without logging in. Messages removed by moderators and timed-out users disappear from the overlay too. **7TV** emotes (global and the channel's own, including zero-width ones like RainTime) are shown in the overlay, the preview and the web panel; they can be turned off.

### 📦 Avatar packs

In **Images**, open a profile's **⋯** menu → **Export avatar…** to save it with all its images (or the whole Studio project) into one `.pga` file. Import with the download button above the profile list, by dropping the file onto the window or — on Windows — by double-clicking it. Hotkeys are personal and are not exported.

---

### 🔄 Updates and your data

*   Profiles, images and logs live in the `data` folder **next to the program**. Updates and reinstalls never touch it; the uninstaller asks before deleting it.
*   The app checks [Releases](https://github.com/ENCIDI/PNG-Streamer/releases) once a day (can be turned off in **Settings**) and shows a banner when a new version is out. The download is verified with SHA-256, a backup of your settings is saved to `data/backups/`, and the app restarts into the new version.
*   Updates are only offered to the installed app whose version exactly matches a published release. Running from source or a build of an unreleased version never updates itself.

---

### 📁 Folder Structure

```text
PNGStreamer/
├── PNGStreamer.exe / .AppImage    # The program (main.py when run from source)
└── data/                          # Your data, kept across updates
    ├── settings.json              # General settings
    ├── profiles.json              # Image profiles (frames, thresholds, blink, shake)
    ├── sound_profiles.json        # Sound profiles (device, noise suppression, compressor)
    ├── images/                    # Simple-mode images (*.png, *.jpg, *.gif, *.webp)
    ├── avatars/<id>/              # Studio projects: avatar.json, assets/, history/
    ├── voices/                    # Downloaded and added neural voices
    ├── plugins/                   # Plugins installed from .pgx files
    ├── event_templates/           # Your saved event board templates
    ├── logs/                      # app.log
    └── backups/                   # Settings backups made before updates
```

Repository layout: `app/ui` — Qt interface (`app/ui/studio` — the Studio editor), `app/studio` — the animation engine, `app/modules` — audio, storage, web server, LAN access, Twitch chat, updates and autostart, `app/assets/panel` — the web panel and chat overlay pages, `app/defaults` — the sample profile copied into `data` on first start, `packaging` — PyInstaller, Inno Setup and AppImage build files, `tests` — pytest suite.

---

### ⚙️ Configuration File Schema

Everything is editable in the app, but the files in `data/` are plain JSON. Missing fields are filled with defaults automatically.

#### 1. System settings (`settings.json`)
```json
{
  "schema-version": 4,
  "settings": {
    "active-image-profile-id": 1,
    "active-sound-profile-id": 1,
    "server-port": 8642,
    "language": "en",
    "minimize-to-tray-on-close": true,
    "start-minimized": false,
    "start-server-on-launch": false,
    "check-updates": true,
    "lan-access": false,
    "twitch-channel": "",
    "chat-enabled": false,
    "chat-max": 12,
    "chat-fade-seconds": 45,
    "chat-font-size": 20,
    "chat-bg-opacity": 72,
    "chat-font-family": "Inter",
    "chat-text-color": "#FFFFFF",
    "chat-bg-color": "#0D0E12",
    "chat-radius": 12,
    "chat-shadow": true,
    "chat-name-colors": true,
    "chat-emote-size": 150,
    "chat-direction": "up",
    "chat-align": "left",
    "chat-full-width": false,
    "chat-animation": "slide",
    "chat-hide-commands": false,
    "chat-hide-links": false,
    "chat-7tv": true,
    "chat-hidden-users": "nightbot, streamelements, moobot, fossabot, streamlabs",
    "panel-layout": null
  }
}
```
- `schema-version` — data format version, used to migrate files after updates.
- `active-image-profile-id` / `active-sound-profile-id` — the active profiles.
- `server-port` — port of the OBS widget server.
- `language` — `"en"`, `"ru"`, `"uk"`, `"es"`, `"pt"`, `"de"`, `"fr"`, `"it"`, `"pl"`, `"tr"`, `"ja"`, `"ko"` or `"zh"`.
- `minimize-to-tray-on-close`, `start-minimized`, `start-server-on-launch`, `check-updates` — the switches from **Settings**.
- `lan-access` — the web panel is reachable from other devices; the pairing key is stored in `lan-token`.
- `twitch-channel`, `chat-enabled`, `chat-max`, `chat-fade-seconds` (0 — never hide), `chat-font-size`, `chat-bg-opacity` (0–100), `chat-hide-commands`, `chat-hide-links`, `chat-hidden-users`, `chat-7tv` — the chat overlay.
- `chat-font-family` (`Inter`, `Segoe UI`, `Arial`, `Verdana`, `Trebuchet MS`, `Georgia`, `Comic Sans MS`, `Consolas`, `Impact`), `chat-text-color`, `chat-bg-color`, `chat-radius` (0–30 px), `chat-shadow`, `chat-name-colors`, `chat-emote-size` (100–300 %), `chat-direction` (`up` — new messages at the bottom, `down` — at the top), `chat-align` (`left` / `right`), `chat-full-width`, `chat-animation` (`slide`, `fade`, `none`) — how the chat overlay looks.
- `panel-layout` — the web panel layout: pages with `cols` and widgets with their cell position `x`, `y` and size `w`, `h`; `null` — automatic.
- The app also stores window geometry and update-check bookkeeping here.

#### 2. Sound profiles (`sound_profiles.json`)
```json
{
  "sound-profiles": [
    {
      "id": 1,
      "name": "default",
      "host-api": null,
      "microphone": null,
      "microphone-name": "Default",
      "unnoised": false,
      "noise-algorithm": "adaptive",
      "noise-threshold": 15.0,
      "compressor-enabled": false,
      "compressor-threshold": 60.0,
      "compressor-ratio": 4.0,
      "effects": []
    }
  ]
}
```
- `host-api` — audio system index in PortAudio, `null` — automatic.
- `microphone` / `microphone-name` — device ID and name (the name is used when the ID changes, e.g. after replugging a USB microphone).
- `unnoised`, `noise-algorithm` (`"adaptive"` / `"fixed"`), `noise-threshold` (0–100) — noise suppression.
- `compressor-enabled`, `compressor-threshold` (0–100), `compressor-ratio` (1–20) — compressor.

#### 3. Image profiles (`profiles.json`)
```json
{
  "profiles": [
    {
      "id": 1,
      "name": "sample",
      "mode": "simple",
      "images": [
        { "id": 0, "path-to-image": "image3.png", "volume-level": 0, "shake-level": 0 },
        { "id": 1, "path-to-image": "image2.png", "volume-level": 30, "shake-level": 1 }
      ],
      "blink": { "interval-min-ms": 2000, "interval-max-ms": 5000, "duration-ms": 100 },
      "blink-images": [
        { "id": 0, "path-to-image": "image0.png" },
        { "id": 1, "path-to-image": "image1.png" }
      ]
    },
    {
      "id": 2, "name": "Fox", "mode": "advanced", "avatar": "fox", "images": [], "blink": {}, "blink-images": [],
      "bindings": { "voice_start": { "threshold": 0.3 }, "angry": { "hotkey": "Ctrl+Shift+1", "show_in_launch": true } },
      "output": { "anchor": "bottom", "scale": 1.0, "x": 0, "y": 0, "flip": false }
    }
  ]
}
```
- `mode` — `"simple"` or `"advanced"`. An advanced profile points to a scene in `data/avatars/<avatar>/`; its frames are kept, so switching back to simple loses nothing.
- `bindings` — per scene input, only what differs from the scene's suggestion: `source`, `threshold` (0–1), `smooth` (`attack_ms`, `release_ms`), `curve`, `blink` (`min_ms`, `max_ms`), `hotkey`, `hotkey_mode` (`toggle` / `hold`), `show_in_launch`.
- `output` — where the avatar stands in OBS: `anchor` (`center`, `bottom`, `bottom-left`, `top-right`…), `scale`, `x` and `y` in % of the source, `flip`.
- `images[].path-to-image` — file name in `data/images` (or an absolute path), shown when volume `>= volume-level`.
- `images[].shake-level` — shake amplitude in the OBS widget (0 — none).
- `blink` — interval between blinks and blink duration, in milliseconds.
- `blink-images` — the closed-eyes image for the frame with the same `id`.

Profiles from 3.0 are converted automatically.

#### 4. Scenes (`avatars/<id>/avatar.json`)
A scene is edited in the Studio, but it is plain JSON too: `canvas` (size), `assets` (images in `assets/`), `nodes` (layers with pivot, position, rotation, scale, opacity, tint, blend mode and optional mesh), `params` (inputs: id, name, type, range, suggested source), `clips` (tracks of keys), `machines` (states and transitions), `sequences` and `modifiers`. Fields that are missing get their default values. Every save keeps a snapshot in `history/`.

---

### 🧑‍💻 Development

```bash
python -m pytest            # tests (Qt runs offscreen)
pip install pyinstaller
pyinstaller --noconfirm packaging/pngstreamer.spec   # dist/PNGStreamer
dist/PNGStreamer/PNGStreamer --self-test             # smoke test of the build
```
Releases are built by GitHub Actions: bump `app/version.py`, push a tag `vX.Y.Z` with the same version, and the workflow builds the Windows installer and the Linux AppImage, then creates a **draft** release with `SHA256SUMS`. Users get the update only after the draft is published.

---

### 📜 License
PNG Streamer is distributed under the **GNU General Public License v3** — free to use, including on streams and in videos, and free to modify and share under the same terms. Builds include Qt (PySide6) under the LGPLv3, eSpeak NG under the GPLv3 and the Inter font under the SIL OFL 1.1; see [`licenses/`](licenses/THIRD_PARTY_NOTICES.md). Neural voices are downloaded separately and each keeps its own license.
