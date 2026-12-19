# 🎙️ PNG Streamer 🚀

![Python Version](https://img.shields.io/badge/Python-3.13%2B-blue?logo=python&logoColor=white)
![Framework](https://img.shields.io/badge/UI-Qt%20(PySide6)-41CD52?logo=qt&logoColor=white)
![Backend](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)
![Platforms](https://img.shields.io/badge/Platforms-Windows%20%7C%20Linux-informational)
![License](https://img.shields.io/badge/License-GPL--3.0-blue.svg)

**PNG Streamer** is a desktop program for streamers and content creators. It animates your PNG avatar (PNGTuber / VTuber overlay) from your microphone in real time. It also serves a transparent web widget. You add the widget to OBS Studio as a Browser Source. Start with a few frames that change with volume. Or build a fully rigged avatar in the built-in **Studio** (beta). The Studio has layers, keyframed clips, a state machine graph with timed transitions, physics and mesh deformation. The program also has a control panel for your phone and a Twitch chat overlay.

> [!NOTE]
> The interface has 13 languages. They are English, Russian, Ukrainian, Spanish, Portuguese (Brazil), German, French, Italian, Polish, Turkish, Japanese, Korean and Simplified Chinese. The program detects the language from your system. You can change it in **Settings**.

---

### 🌟 Key Features

*   🖥️ **Native Qt interface:** dark graphite theme with a lime accent. It works the same on Windows and Linux (X11 and Wayland). It has eight sections: **Launch**, **Sound**, **Images**, **Chat**, **Rewards**, **Voice**, **Web panel**, **Settings**.
*   🎭 **Image profiles in two modes:**
    *   **Simple**: frames by volume, random blinking and shake.
    *   **Advanced** (beta): the avatar is a scene made in the **Studio** (see below).
    *   **In OBS** sets the position of the avatar in the Browser source.
*   🎬 **Studio (beta):** layer rig with pivots and keyframed clips with curves on a timeline. It has layered **state machines** drawn as a graph. You edit the transitions on their own timeline (exit time, markers, cross-fade, curves). It also has sequences and parameters. The microphone, blinking, keyboard, mouse or hotkeys drive the parameters. It has **physics and modifiers** (spring, look, noise, wave, drive) and **mesh deformation** (warp grid and blend shapes). It has undo/redo, autosave and version history.
*   🧩 **ORA import with auto-rig:** export your layers from Krita, GIMP or another editor as `.ora`. The program connects the mouth, eyes, hair, ears and tails automatically by layer names.
*   📱 **Web control panel:** use your phone, tablet or laptop as a Stream Deck. It has reactions, toggles, sliders, sequences and profile switches. It also shows the live avatar, the microphone level and chat. Scan the QR code in the program. You do not need to look up IP addresses. The screen stays on while the panel is open.
*   💬 **Twitch chat overlay:** a separate browser source for OBS with names, colors, Twitch and 7TV emotes. Messages that moderators remove disappear. You set the font, colors, layout and animation. The program reads the chat anonymously. You do not log in.
*   🧠 **Events:** a node graph of "when this happens, do that". Twitch events, keys, timers and the microphone drive the avatar, widgets, chat, rewards and speech (beta).
*   🧩 **Widgets for OBS:** animated alerts and live overlays (boss health, auctions, votes) with their own timelines (beta).
*   🔊 **Chat speech:** offline neural voices that you download once. It also has your own voices from Piper models, system voices and cloud voices.
*   🔌 **Plugins:** OBS, StreamElements, Streamlabs, HTTP, ElevenLabs, Piper, and your own.
*   🟣 **Twitch account:** follows, subs, cheers, raids and channel point rewards become events. You manage rewards from the program.
*   🖥️ **Several avatars at once** and an audio source of your choice: microphone, system audio or one program.
*   👀 **Live preview:** see exactly what OBS shows. The volume meter shows the thumbnail of every frame on its threshold. It highlights the active frame.
*   🎤 **Microphone monitoring:** real-time RMS volume capture.
*   🎧 **Sound profiles:** audio system, device, noise suppression (adaptive or fixed) and a compressor that reduces screams and laughs. The changes apply live while you edit.
*   🧙 **Setup wizard** and 🎯 **thresholds from your voice:** stay quiet for 3 seconds. Then talk for 6 seconds. The program sets the noise gate and frame thresholds automatically.
*   ⌨️ **Global hotkeys** (Windows) and a 🎛️ **remote control API** for Stream Deck, Touch Portal, Bitfocus Companion or system shortcuts.
*   📦 **Avatar packs:** export a simple or Studio avatar into one `.pga` file (a Studio scene alone is a `.pgs`). Import it with a double click. It is easy to share or sell.
*   🌐 **Real-time OBS widget:** the program sends data over WebSocket (60 frames per second for Studio avatars). It preloads all images. There is no lag and no flicker.
*   📥 **System tray**, 🔄 **automatic updates** from GitHub Releases that never change your data, and ⚙️ **start with the system**.

---

### 📦 Installation

Download the latest version from the [Releases](https://github.com/ENCIDI/PNG-Streamer/releases) page.

#### 💻 Windows
Run `PNGStreamer-Setup-X.Y.Z.exe`. The installer does not need administrator rights. You choose a folder (by default `%LOCALAPPDATA%\Programs\PNGStreamer`). You also choose whether to create Start menu and desktop shortcuts.

> [!NOTE]
> The installer has no code signature yet. On the first run, Windows SmartScreen can show a warning about an unknown publisher. Click **More info → Run anyway**.

#### 🐧 Linux
Download `PNGStreamer-X.Y.Z-x86_64.AppImage`. Make it executable and run it:
```bash
chmod +x PNGStreamer-*-x86_64.AppImage
./PNGStreamer-*-x86_64.AppImage
```
On the first start, the program offers to move itself into a permanent folder (by default `~/Applications/PNGStreamer`). It also offers to add itself to the applications menu and the desktop. You can also choose **Run from here**.

> [!TIP]
> *   On **GNOME**, the tray icon needs the [AppIndicator](https://extensions.gnome.org/extension/615/appindicator-support/) extension (preinstalled on Ubuntu). Without a tray, closing the window quits the program.
> *   If the AppImage does not start because FUSE is missing, install `libfuse2` / `fuse`. Or run the AppImage with `--appimage-extract-and-run`.

#### 🛠️ From source (development)
This method needs Python 3.13+.
```bash
python -m venv .venv
# Windows: .\.venv\Scripts\activate    Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
python main.py
```
On Windows, `PNGStreamer.bat` does all of this automatically (including the installation of Python 3.13 with winget). On Linux, first install `libportaudio2` from your distribution.

---

### 🎬 Setting Up OBS Studio

1. Open **Launch**. Pick a sound profile and an image profile. Click **Start**.
2. Click **Copy** next to the address (default `http://127.0.0.1:8642/widget`).
3. In OBS Studio, add a **Browser** source. Paste the address into the URL field.
4. Set the size, for example `600` × `600`. The background is transparent.

---

### 🖼️ In OBS: where the avatar stands

In **Images**, the **In OBS** card of every profile sets the position of the avatar in the Browser source. It has an anchor (for example bottom center), a scale, an offset and a horizontal flip. Drag the preview to move the avatar. Use the wheel to change the scale. Double-click to reset the position. When you switch between profiles with images of different sizes, the avatar stays in place.

### 🎬 Advanced profiles and the Studio (beta)

> [!WARNING]
> The Studio, including its **Events** and **Widgets** modes, is in **beta**. The work is not finished. Expect bugs and changes. Scenes save automatically. **History** restores earlier versions.

An advanced profile uses a **scene** made in the **Studio**. The profile decides how the scene is driven on stream. The scene only describes what the avatar can do. One scene can serve several profiles with different settings.

**In the profile (Images → Advanced):**
*   **Scene** — pick a scene from the library or create a new one. You can create it from the frames of the profile, from an `.ora` file or empty. **Open in the Studio** edits the scene.
*   **Control** — a row for each input of the scene, with its source. The sources are:
    *   Microphone volume. It has the response (even, sensitive to quiet or loud only). It also has the volume where it starts, the volume where it is full, attack and release.
    *   Speaking, start of a phrase and end of a phrase (with a volume threshold).
    *   The blink timer (with its interval).
    *   The mouse, the keyboard or time.
    *   **Manual**: a hotkey (Windows; toggle or hold), a button on **Launch**, the web panel and the API.
*   **In OBS** works as in simple mode (see above).

**The Studio** is a separate window. Click the **Studio** button in the sidebar or **Open in the Studio** in a profile. Its layout is like DaVinci Resolve. The pages are at the bottom (`Shift+1…5`). Each page has its own panels around one viewer:
*   **Media** — the scene library and the images of the scene. In the library, you create, import and export `.pgs`, duplicate, rename and delete scenes. You cannot delete a scene that profiles use.
*   **Rig** — layers, pivots, rest pose, meshes and modifiers.
    *   Drop images onto the viewer or the layers to add them.
    *   Drag a layer to move it. Drag the corners of the gizmo to scale. Drag its handle to rotate. Drag its cross to move the pivot.
    *   Shift+click or a box selects several layers. `Delete`, `Ctrl+C` / `Ctrl+V` and `Ctrl+D` work on the selection.
    *   Moving snaps to the canvas and to other layers with guides (**Snap**). `Alt` turns snapping off. `Ctrl+0` sets 100%.
    *   **Canvas size** has presets, "fit the content" and an anchor.
*   **Animation** — the clip bin (length, repeat, where each clip plays) and a large timeline grouped by layer.
    *   With **Auto-key** on, every change writes a key at the playhead of the selected clip. With **Auto-key** off, only properties that are already animated get keys.
    *   `I` (or the **Key** button) adds keys for the position, rotation and scale of the selected layer.
    *   The ◆ beside each property in the inspector adds or removes its key. It also shows if the property is animated.
    *   Click a key on the timeline to edit its time, value and easing in the inspector. `[` / `]` jump between keys.
    *   You can select keys with a box, drag keys, and copy and paste keys. You can also use sequences.
    *   **Curves** shows the values over time as curves. Drag key points in time and value. Double-click to add a key. Beside the curves is the easing of the selected segment.
    *   **Onion skin** shows the layer at its previous and next key.
    *   The transport keys are the same as in a video editor: `L` play, `K` stop, `J` back, `,` / `.` one frame, `Home` / `End`, `Ctrl+Space` play/pause.
*   **Logic** — the state machine graph.
    *   Drag from the output dot of a state to another state. This creates a transition.
    *   Click the arrow of a transition to open its timeline. It has the exit (any time, end of clip, marker or exact time). It also has the cross-fade length, the curve and the offset.
    *   The timeline opens as a floating panel. The × closes it. Dock it like any other panel to keep it in view.
    *   The avatar runs live with your microphone.
*   **Test** — the whole avatar with the live microphone, buttons for every input and a **Now** panel. The **Now** panel shows the current state of every logic layer, the running sequences and the input values. Pick a profile that uses the scene to preview the scene with the controls of that profile (thresholds, blinking). The preview is exactly as in OBS. The mouse is real. **Typing** simulates the keyboard.

The **?** button offers the **interface tour** and hands-on **lessons** (first animation, a reaction on a button, mesh deformation). Each lesson runs on a copy of the scene. It rings the place to act. It moves on by itself when you complete the step. The first time the Studio opens, the tour shows where everything is. If the library is empty, the program makes a tutorial scene from the sample frames. The **?** button replays the tour. In **Rig**, **+** adds a layer from an image, imports images as layers or adds a group. The eye and lock icons hide and protect layers.

Scene concepts:
1. **Inputs** connect the scene to the profile. An input is a number, a toggle or a reaction. It has a suggested source. The program uses the suggested source for the preview and as the starting setting in profiles.
2. **State machines** are layers. Each state machine can override or add to the layers below. A mask can limit it to a part of the rig (for example only the mouth). Blend states mix clips by an input.
3. **Sequences** are short timelines of clips, for example a wave or a dance. A trigger or the panel plays them.
4. **Modifiers** run on top of the animation:
    *   *spring* (hair, ears and tails swing by themselves)
    *   *look* (follows the mouse)
    *   *noise*
    *   *wave* (breathing)
    *   *drive* (any property from an input)
5. **Mesh:** pick the mesh tool. Select a layer. Click **Enable mesh** in the tool bar.
    *   In **Points** mode, click a point. Shift adds points. Drag a box to select several points. Drag points, edges or the whole selection.
    *   The selection box scales from its corners and rotates from its handle. Arrows nudge the points. `Ctrl+A` selects all.
    *   **Softness** lets the neighbors follow. **Reset** puts the points back.
    *   **Brush** mode pushes the points under the brush. `Alt`+wheel changes the size.
    *   Each shape is a saved deformation. Its weight has keys like any other property.

`Ctrl+Z` / `Ctrl+Shift+Z` undo and redo every change. `F` fits the viewer. `Space`+drag pans. The program saves every change within a second. It also saves when you switch scenes and when the Studio or the program closes. **History** restores earlier versions. If you close the main window to the tray, the Studio stays open. If you quit the program from the tray, the Studio closes.

**ORA auto-rig by layer names** (English or Russian):
*   A group or layers with *mouth* + *open*/*closed* become a mouth that volume drives. Several *open* layers become stages (a little open, wide open…).
*   *eye* + *open*/*closed* becomes blinking.
*   *hair*, *ear*, *tail* and *braid* become spring physics.

### 🧠 Events (Studio mode)

**Events** is a node graph of "when this happens, do that". You draw it in the **Events** mode of the Studio. One board serves the whole program.

*   **Triggers:** chat message and command, follow, subscription, gift subs and cheer (bits). Also raid, channel point reward, donation, channel event and banned user. More triggers are a key, the API, custom events, a timer, the microphone and the program. For a key, press the key instead of typing its name. You can use `Ctrl+`/`Alt+` combinations or a random key.
*   **Flow:** if, cooldown, chance, random, sequence, switch, loops (including while), wait, once, gate. Also counter, functions, try, stop, wait for an event.
*   **Data:** text, compare, logic, math, lists and for-each, viewer, field, time, typed variables.
*   **Actions:** the avatar (a reaction, a sequence, which avatar), switch the profile and write to the chat. More actions: grant or refund a reward, show a widget, speak aloud, log and publish an event. A plugin can add more actions.
*   Wires carry values. The program refuses impossible wires and gives a reason. The wires show the values. You can replay a run. One button switches groups off. You can save a group as a **template** or export it as a `.pgg` file (widgets travel inside it). The library has ready-made boards (a chat boss, an auction, a yes/no vote).
*   Buttons on the web control panel can fire the same events.

The **?** button has a short tour and hands-on lessons. Events from Twitch need a sign-in (see below).

### 🧩 Widgets for OBS (Studio mode)

**Widgets** are overlays for OBS. You make them in the **Widgets** mode of the Studio from text, images, shapes, progress bars and sounds. A widget is either an **alert** or an **overlay**. An alert appears for a moment. An overlay stays on screen and shows live values. Examples are the health of a chat boss, an auction bid or a vote count. Each widget has its own keyframed animation with a timeline, easing curves and presets. A widget can pick a random image from a pool. Each widget has its own address (`/w/<name>`) that you add as a Browser source. The Studio preview and OBS draw widgets by the same rules. The Events graph drives widgets (the **Widget** action and the marker trigger). You share widgets as `.pgw` packs.

### 🔊 Chat speech

The **Voice** section reads chat messages, donations and rewards aloud.

*   **Neural voices** (built in, offline): download a voice once. The sherpa-onnx engine then speaks it on your computer without the internet. The **Voice catalog** reads the list of available voices from GitHub each time. It has search and filters by language and license. The program reads the license of each voice from its card. SHA-256 checks the downloads. You can resume a download.
*   **Your own voices:** drop a Piper model (`.onnx` with `.onnx.json`) onto the catalog. You can also drop an archive, a folder or a `.pgvoice` file. The program checks it, converts it when necessary and speaks a test phrase. You can export voices as `.pgvoice`. See [`docs/custom-voices.md`](docs/custom-voices.md). A voice that you add has an unknown license. Rights protect voices of real people and game characters. You use them at your own risk.
*   **System voices** (Windows, SAPI, RHVoice, speech-dispatcher, eSpeak NG) and cloud voices through plugins.
*   The program prepares the next phrase while one phrase plays. The voice follows the script of the message (Cyrillic or Latin). There are word replacements, a banned-word list, emoji removal and queue limits. The program skips messages that waited too long. Moderators can skip with `!skip`.

### 🔌 Plugins

A plugin is a small program that the program starts as its own process. A plugin adds events, actions or voices. These plugins are built in: OBS control, StreamElements, Streamlabs, an HTTP request, ElevenLabs voices and the Piper program. To install more plugins, use a `.pgx` file in **Settings → Plugins**. A plugin has the same rights as the program. Install plugins only from sources that you trust. To write your own plugin, see [`docs/plugins.md`](docs/plugins.md).

### 🟣 Twitch sign-in and rewards

**Settings → Twitch account** signs you in with a code. You confirm the code on twitch.tv. You do not type a password into the program. The sign-in gives the Events graph follows, subscriptions, cheers, raids and reward redemptions. It also gives the right to write to the chat. The **Rewards** section lists every channel point reward with its full settings. You can edit and delete the rewards that this program made. The program stores tokens in the system keychain (DPAPI on Windows). The chat overlay below needs no sign-in.

### 🖥️ Several avatars and the audio source

The **Launch** section has a tab for each avatar. Several avatars can run at once. Each avatar has its own sound profile, microphone, blinking and Studio setup. A sound profile takes its input from a microphone, from **system audio** or from **one program**. The one-program source works on Windows. On Linux, it works through PipeWire.

### ⌨️ Hotkeys and the API

**Windows:** in the **Control** card of the profile, set the source of an input to **manual**. Press a combination in its **Hotkey** field (for example `Ctrl+Shift+1`). The hotkey works while the program is minimized. **Linux:** click **Copy command**. Bind the copied command to a shortcut in your keyboard settings (KDE, GNOME…).

While the OBS server runs, any tool that can open a URL can control the avatar. Use GET or POST. Names are not case-sensitive. An id or a number also works:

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

**Stream Deck:** use a "Website" / HTTP request action (for example the *API Ninja* or *Web Requests* plugin). **Bitfocus Companion:** use the *Generic HTTP* module. **Touch Portal:** use the *HTTP GET* action.

### 📱 Web control panel

1. Open **Web panel → Connect**. Turn on **Access from other devices**. It is off by default.
2. Scan the QR code with the camera of your phone (or open the link). The device must be on the same Wi-Fi network. If the computer has several networks, pick the correct address in the list.
3. On Windows, the firewall can ask one time if the program is allowed. Allow it for **private networks**.

The link contains a secret key. After the first visit, the device remembers the key. **Disconnect all devices** creates a new key. Old links stop working. The panel shows the reactions, toggles, sliders and sequences of the active avatar. It also shows the image and sound profiles. If you enable the chat, the panel shows the chat. The **⛶** button in the header of the panel switches to full screen. If you add the panel to the home screen, it opens like a program. The screen stays on while the panel is open (tap once if the browser asks).

**Your own layout** (**Web panel → Layout**): until you change anything, the panel shows everything that the active avatar has. The editor is a grid like a Stream Deck.
*   Drag widgets from the list onto the cells. Move them. Resize them by the corner (a slider that is taller than wide becomes vertical).
*   Split the widgets into pages. Each page has its own number of columns.
*   The widgets are reaction, toggle and sequence buttons, sliders and headings. More widgets are image and sound profile buttons or switchers, the microphone level, the Twitch chat and the live **avatar**.
*   Buttons get their own labels and colors.
*   The program saves everything at once. The changes appear on connected devices right away.
*   **Ctrl+Z** undoes. **Open panel** shows the result in your browser.
*   Buttons point at parameter ids. One layout can work for several avatars. The cells for items that the active avatar does not have stay empty.

### 💬 Twitch chat overlay

1. In **Chat**, enter your channel name (or paste its link). Turn on **Connect chat**.
2. In OBS, add another **Browser** source with `http://127.0.0.1:8642/chat` (for example `400` × `600`).
3. Set up the overlay next to a live preview. Changes reach the overlay in OBS without a reload.
    *   **Twitch chat** — the channel, the connection and the OBS link.
    *   **Appearance** — font and size, text and background colors, background opacity, corner radius and emote size. Also text shadow and Twitch name colors. You set if new messages go at the bottom or the top. You set the left or right alignment and the full width. You also set the entrance animation (slide, fade or none). **Reset** brings back the default look.
    *   **Messages** — how many messages show and how long they stay (0 — forever). You can hide bots (Nightbot, StreamElements…), !commands, messages with links and chosen users.

The **Events** graph (above) handles chat commands, bits, subs, gift subs and raids. The chat settings do not handle them.

The program reads the chat anonymously, without a login. Messages that moderators remove and users with a timeout disappear from the overlay. The overlay, the preview and the web panel show **7TV** emotes. These are global emotes and the emotes of the channel. They include zero-width emotes like RainTime. You can turn them off.

### 📦 Avatar packs

In **Images**, open the **⋯** menu of a profile. Click **Export avatar…**. The program saves the profile with all its images (or the whole Studio project) into one `.pga` file. To import a pack, use the download button above the profile list. You can also drop the file onto the window. On Windows, you can double-click the file. Hotkeys are personal. The program does not export them.

---

### 🔄 Updates and your data

*   Profiles, images and logs are in the `data` folder **next to the program**. Updates and reinstalls never change it. The uninstaller asks before it deletes the folder.
*   The program checks [Releases](https://github.com/ENCIDI/PNG-Streamer/releases) one time each day. You can turn this off in **Settings**. A banner shows when a new version is available. SHA-256 verifies the download. The program saves a backup of your settings in `data/backups/`. Then the program restarts into the new version.
*   The program offers updates only if its version exactly matches a published release. A program that runs from source never updates itself. A build of an unreleased version also never updates itself.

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

Repository layout:
*   `app/ui` — Qt interface (`app/ui/studio` — the Studio editor).
*   `app/studio` — the animation engine.
*   `app/modules` — audio, storage, web server, LAN access, Twitch chat, updates and autostart.
*   `app/assets/panel` — the web panel and chat overlay pages.
*   `app/defaults` — the sample profile. The program copies it into `data` on the first start.
*   `packaging` — PyInstaller, Inno Setup and AppImage build files.
*   `tests` — pytest suite.

---

### ⚙️ Configuration File Schema

You can edit everything in the program. The files in `data/` are plain JSON. The program fills missing fields with defaults automatically.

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
- `schema-version` — data format version. The program uses it to migrate files after updates.
- `active-image-profile-id` / `active-sound-profile-id` — the active profiles.
- `server-port` — port of the OBS widget server.
- `language` — `"en"`, `"ru"`, `"uk"`, `"es"`, `"pt"`, `"de"`, `"fr"`, `"it"`, `"pl"`, `"tr"`, `"ja"`, `"ko"` or `"zh"`.
- `minimize-to-tray-on-close`, `start-minimized`, `start-server-on-launch`, `check-updates` — the switches from **Settings**.
- `lan-access` — other devices can reach the web panel. The program stores the pairing key in `lan-token`.
- `twitch-channel`, `chat-enabled`, `chat-max`, `chat-fade-seconds` (0 — never hide), `chat-font-size`, `chat-bg-opacity` (0–100), `chat-hide-commands`, `chat-hide-links`, `chat-hidden-users`, `chat-7tv` — the chat overlay.
- `chat-font-family` (`Inter`, `Segoe UI`, `Arial`, `Verdana`, `Trebuchet MS`, `Georgia`, `Comic Sans MS`, `Consolas`, `Impact`) — the font.
- `chat-text-color`, `chat-bg-color` — the colors of the chat overlay.
- `chat-radius` (0–30 px), `chat-shadow`, `chat-name-colors`, `chat-emote-size` (100–300 %), `chat-full-width` — the look of the chat overlay.
- `chat-direction` (`up` — new messages at the bottom, `down` — at the top) — the order of messages.
- `chat-align` (`left` / `right`) — the alignment of the chat overlay.
- `chat-animation` (`slide`, `fade`, `none`) — the entrance animation of the chat overlay.
- `panel-layout` — the layout of the web panel. It has pages with `cols` and widgets with the cell position `x`, `y` and the size `w`, `h`. `null` — automatic.
- The program also stores the window geometry and update-check data here.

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
- `host-api` — audio system index in PortAudio. `null` — automatic.
- `microphone` / `microphone-name` — device ID and name. The program uses the name when the ID changes (for example after you replug a USB microphone).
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
- `mode` — `"simple"` or `"advanced"`. An advanced profile points to a scene in `data/avatars/<avatar>/`. The program keeps the frames of the profile. If you switch back to simple, you lose nothing.
- `bindings` — for each scene input. It has only the values that differ from the suggestion of the scene. The keys are `source`, `threshold` (0–1), `smooth` (`attack_ms`, `release_ms`), `curve`, `blink` (`min_ms`, `max_ms`), `hotkey`, `hotkey_mode` (`toggle` / `hold`), `show_in_launch`.
- `output` — the position of the avatar in OBS. The keys are `anchor` (`center`, `bottom`, `bottom-left`, `top-right`…), `scale`, `x`, `y` and `flip`. `x` and `y` are in % of the source.
- `images[].path-to-image` — file name in `data/images` (or an absolute path). The program shows the image when the volume is `>= volume-level`.
- `images[].shake-level` — shake amplitude in the OBS widget (0 — none).
- `blink` — interval between blinks and blink duration, in milliseconds.
- `blink-images` — the closed-eyes image for the frame with the same `id`.

The program converts profiles from 3.0 automatically.

#### 4. Scenes (`avatars/<id>/avatar.json`)
You edit a scene in the Studio. A scene is also plain JSON. It has these fields:
- `canvas` (size)
- `assets` (images in `assets/`)
- `nodes` (layers with pivot, position, rotation, scale, opacity, tint, blend mode and optional mesh)
- `params` (inputs: id, name, type, range, suggested source)
- `clips` (tracks of keys)
- `machines` (states and transitions)
- `sequences` and `modifiers`

Missing fields get their default values. Every save keeps a snapshot in `history/`.

---

### 🧑‍💻 Development

```bash
python -m pytest            # tests (Qt runs offscreen)
pip install pyinstaller
pyinstaller --noconfirm packaging/pngstreamer.spec   # dist/PNGStreamer
dist/PNGStreamer/PNGStreamer --self-test             # smoke test of the build
```
GitHub Actions builds the releases. Increase the version in `app/version.py`. Push a tag `vX.Y.Z` with the same version. The workflow builds the Windows installer and the Linux AppImage. Then it creates a **draft** release with `SHA256SUMS`. Users get the update only after you publish the draft.

---

### 📜 License
PNG Streamer is distributed under the **GNU General Public License v3**. You can use it free of charge, including on streams and in videos. You can modify and share it under the same terms. Builds include Qt (PySide6) under the LGPLv3 and eSpeak NG under the GPLv3. They also include the Inter font under the SIL OFL 1.1. See [`licenses/`](licenses/THIRD_PARTY_NOTICES.md). Neural voices are downloaded separately. Each voice keeps its own license.
