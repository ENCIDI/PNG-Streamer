import socket

import pytest
from PySide6.QtWidgets import QApplication

from app.modules import audio_manager as am, logic_manager as lm, storage_manager as sm, web_manager as wm
from app import features
from app.ui import i18n, theme
from app.ui.widgets import dialogs


@pytest.fixture(scope="session")
def qt_app():
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    return app


@pytest.fixture
def application(qt_app, env, monkeypatch):
    monkeypatch.setattr(am, "start_monitor", lambda device_id=None: None)
    monkeypatch.setattr(am, "get_current_volume", lambda: 50.0)
    sm.init_storage()
    i18n.set_language("ru")
    from app.ui.app import Application

    app = Application(qt_app, launched_by_autostart=False, self_test=True)
    yield app
    wm.stop_server()
    app.window.allow_close = True
    app.window.close()
    app.window.deleteLater()
    qt_app.processEvents()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_all_screens_build_and_switch(application, qt_app):
    window = application.window
    for index in range(len(window.screens)):
        window.show_page(index)
        qt_app.processEvents()
        assert window.pages.currentIndex() == index


def test_image_profile_edit_save_and_revert(application, qt_app):
    screen = application.window.screens[2]
    application.window.show_page(2)
    assert not screen.is_dirty()

    screen._rows[1].threshold.slider.setValue(35)
    assert screen.is_dirty()
    assert screen.save_button.isEnabled()

    screen.save()
    assert not screen.is_dirty()
    levels = [img["volume-level"] for img in sm.get_profile_by_id(1)["images"]]
    assert levels == [0, 35, 80]

    screen._rows[0].shake.slider.setValue(40)
    screen.revert()
    assert not screen.is_dirty()
    assert screen._rows[0].shake.value() == 0


def test_image_frames_add_remove(application):
    screen = application.window.screens[2]
    screen._add_frame()
    assert len(screen._rows) == 4
    assert screen._rows[3].threshold.value() == 100
    screen._remove_frame(screen._rows[0])
    screen.save()
    images = sm.get_profile_by_id(1)["images"]
    assert [img["id"] for img in images] == [0, 1, 2]
    assert [img["volume-level"] for img in images] == [30, 80, 100]


def test_leaving_with_unsaved_changes_asks(application, monkeypatch):
    window = application.window
    window.show_page(2)
    window.screens[2]._rows[0].shake.slider.setValue(10)

    monkeypatch.setattr(dialogs, "ask_save", lambda *a: "cancel")
    window.show_page(0)
    assert window.pages.currentIndex() == 2

    monkeypatch.setattr(dialogs, "ask_save", lambda *a: "discard")
    window.show_page(0)
    assert window.pages.currentIndex() == 0
    assert sm.get_profile_by_id(1)["images"][0]["shake-level"] == 0


def test_profile_create_duplicate_delete(application, monkeypatch):
    screen = application.window.screens[1]
    screen._on_create()
    profiles = sm.list_sound_profiles()
    assert len(profiles) == 2
    new_id = profiles[-1]["id"]
    assert screen._selected_id == new_id

    screen._on_duplicate(new_id)
    assert len(sm.list_sound_profiles()) == 3

    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    screen._on_activate(new_id)
    screen._on_delete(new_id)
    remaining = sm.list_sound_profiles()
    assert new_id not in [p["id"] for p in remaining]
    assert application.state.active_sound_profile_id() == remaining[0]["id"]


def test_sound_profile_save(application):
    screen = application.window.screens[1]
    screen.noise_switch.switch.setChecked(True)
    screen.noise_switch.switch.toggled.emit(True)
    assert screen.is_dirty()
    screen.save()
    assert sm.get_sound_profile_by_id(1)["unnoised"] is True


def test_server_start_stop_from_state(application):
    state = application.state
    port = _free_port()
    assert state.start_server(port)
    assert state.server_running()
    assert state.widget_url() == f"http://127.0.0.1:{port}/widget"
    launch = application.window.screens[0]
    assert launch.url.text() == state.widget_url()
    assert not launch.port.isEnabled()
    state.stop_server()
    assert not state.server_running()
    assert launch.port.isEnabled()


def test_language_switch(application):
    application.state.set_language("en")
    assert application.window.nav_buttons[0].text().strip() == "Launch"
    application.state.set_language("ru")
    assert application.window.nav_buttons[0].text().strip() == "Запуск"


def test_import_images(env, tmp_path):
    sm.init_storage()
    source = tmp_path / "new.png"
    source.write_bytes(b"png")
    (tmp_path / "notes.txt").write_text("x")
    assert lm.import_images([source, tmp_path / "notes.txt"]) == ["new.png"]
    assert lm.import_images([source]) == ["new-2.png"]


def test_all_translation_keys_exist():
    import re
    from pathlib import Path

    from app.ui.i18n import _TRANSLATIONS

    assert set(_TRANSLATIONS["ru"]) == set(_TRANSLATIONS["en"])
    used = set()
    for file in Path("app").rglob("*.py"):
        if not features.STUDIO and ("studio" in file.parts or file.name == "i18n_studio.py"):
            continue
        used |= set(re.findall(r'i18n\.t\(\s*"([a-z_]+\.[a-z_]+)"', file.read_text(encoding="utf-8")))
    missing = used - set(_TRANSLATIONS["ru"])
    assert not missing


def test_locale_files_match_english():
    import json
    import re
    from pathlib import Path

    from app.ui import i18n

    english = i18n._TRANSLATIONS["en"]
    placeholders = lambda text: set(re.findall(r"\{\w*\}", text))
    folders = [Path("app/assets/locales")] + ([Path("app/studio/locales")] if features.STUDIO else [])
    for file in [f for folder in folders for f in folder.glob("*.json")]:
        table = json.loads(file.read_text(encoding="utf-8"))
        assert file.stem in i18n.LANGUAGE_NAMES and file.stem in i18n.LANGUAGES
        assert not set(table) - set(english), file.stem
        for key, text in table.items():
            assert placeholders(text) == placeholders(english[key]), (file.stem, key)


def test_onboarding_with_own_images(application, qt_app, tmp_path, monkeypatch):
    from app.modules import calibration
    from app.ui.onboarding import OnboardingDialog

    files = []
    for name in ("b_talk.png", "a_idle.png"):
        path = tmp_path / name
        path.write_bytes((sm.paths.IMAGES_DIR / "image0.png").read_bytes())
        files.append(path)
    monkeypatch.setattr(application.state, "start_server", lambda port=None: True)
    dialog = OnboardingDialog(application.window, application.state)
    dialog._go(2)
    dialog._add_images(files)
    assert dialog._own_images == ["a_idle.png", "b_talk.png"]
    dialog._on_calibrated(calibration.Calibration(noise_level=5, gate=12, thresholds=[0, 37]))
    dialog._finish()

    active = application.state.active_image_profile()
    frames = active["images"]
    assert [(f["path-to-image"], f["volume-level"]) for f in frames] == [("a_idle.png", 0), ("b_talk.png", 37)]
    assert sm.get_sound_profile_by_id(1)["noise-threshold"] == 12.0
    assert application.state.settings()["onboarding-done"] is True


def test_import_pack_from_screen(application, tmp_path):
    from app.modules import avatar_pack

    pack = avatar_pack.export_pack(sm.get_profile_by_id(1), tmp_path / "sample")
    screen = application.window.screens[2]
    screen.import_pack(pack)

    names = [p["name"] for p in sm.list_profiles()]
    assert names == ["sample", "sample (2)"]
    assert screen._selected_id == sm.list_profiles()[1]["id"]


def test_widget_socket_on_live_server(application):
    import asyncio
    import json

    import websockets

    port = _free_port()
    assert application.state.start_server(port)

    async def receive():
        async with websockets.connect(f"ws://127.0.0.1:{port}/ws") as ws:
            return json.loads(await ws.recv()), json.loads(await ws.recv())

    profile, state = asyncio.run(receive())
    application.state.stop_server()
    assert profile["type"] == "simple" and profile["images"]
    assert state["type"] == "state" and state["image"] in ("image2.png", "image1.png"), "talking frame or its blink"


def test_panel_layout_editor(application, qt_app):
    from app.modules import panel_layout as pl

    from app.ui.screens.stream import PanelScreen

    screen = next(s for s in application.window.screens if isinstance(s, PanelScreen))
    application.window.show_page(application.window.screens.index(screen))
    screen.show_tab(0)
    model = screen.editor.model
    assert model.auto and sm.load_settings()["settings"]["panel-layout"] is None

    first = model.add({"type": "meter"})
    assert not model.auto, "the first change makes the layout the user's own"
    second = model.add({"type": "button", "action": "profile", "target": 1}, at=(3, 3))
    page = model.page()
    assert model.item(second)["x"] == 3 and model.item(second)["y"] == 3
    assert not model.update_item(second, x=model.item(first)["x"], y=model.item(first)["y"]), "no overlapping"
    assert model.update_item(second, x=0, y=5)
    model.update_item(second, merge="text", label="Л")
    model.update_item(second, merge="text", label="Лис")
    assert model.item(second)["label"] == "Лис"
    model.undo()
    assert model.item(second)["label"] == "", "typing is one undo step"
    model.redo()
    model.save()
    stored = sm.load_settings()["settings"]["panel-layout"]
    assert any(i.get("label") == "Лис" for i in stored["pages"][0]["items"])

    model.set_cols(2)
    assert all(i["x"] + i["w"] <= 2 for i in model.page()["items"])
    model.add_page()
    assert model.page_index == 1 and len(model.layout["pages"]) == 2
    model.reset_auto()
    assert model.auto and sm.load_settings()["settings"]["panel-layout"] is None
    del page, pl
    chat_screen = application.window.screens[3]
    application.window.show_page(3)
    qt_app.processEvents()
    assert chat_screen.preview.sample, "sample messages until the chat has some"


def test_grid_canvas_mouse_move_and_resize(application, qt_app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from app.ui.screens.stream import PanelScreen

    screen = next(s for s in application.window.screens if isinstance(s, PanelScreen))
    application.window.show_page(application.window.screens.index(screen))
    screen.show_tab(0)
    application.window.resize(1280, 800)
    application.window.show()
    qt_app.processEvents()
    model, canvas = screen.editor.model, screen.editor.canvas
    for item in list(model.page()["items"]):
        model.delete(item["id"])
    item_id = model.add({"type": "meter"}, at=(0, 0))
    model.update_item(item_id, w=1, h=1)
    qt_app.processEvents()

    def center(x, y):
        return canvas.rect_of(x, y, 1, 1).center().toPoint()

    QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, center(0, 0))
    QTest.mouseMove(canvas, center(1, 0))
    QTest.mouseMove(canvas, center(2, 1))
    QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, center(2, 1))
    assert (model.item(item_id)["x"], model.item(item_id)["y"]) == (2, 1)

    handle = canvas._handle(model.item(item_id)).center().toPoint()
    QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, handle)
    QTest.mouseMove(canvas, center(3, 2) + QPoint(0, 0))
    QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, center(3, 2))
    assert (model.item(item_id)["w"], model.item(item_id)["h"]) == (2, 2)

    canvas.setFocus()
    QTest.keyClick(canvas, Qt.Key_Delete)
    assert model.item(item_id) is None
    model.undo()
    assert model.item(item_id) is not None


def test_chat_appearance_settings(application, qt_app, monkeypatch):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog

    from app.modules import chat_style
    from app.ui.screens.stream import ChatScreen

    window = application.window
    index = next(i for i, s in enumerate(window.screens) if isinstance(s, ChatScreen))
    window.show_page(index)
    qt_app.processEvents()
    screen = window.screens[index]
    look = screen.look_card
    settings = lambda: sm.load_settings()["settings"]  # noqa: E731

    look.direction._buttons[1].click()
    look.align._buttons[1].click()
    look.animation._buttons[2].click()
    look.full_width.switch.click()
    look.radius.slider.setValue(4)
    look.family.setCurrentIndex(look.family.findData("Georgia"))
    monkeypatch.setattr(QColorDialog, "getColor", staticmethod(lambda *a, **k: QColor("#ffe08a")))
    look.text_color.click()
    saved = chat_style.style(settings())
    assert (saved["direction"], saved["align"], saved["animation"], saved["full_width"]) == ("down", "right", "none", True)
    assert saved["radius"] == 4 and saved["family"] == "Georgia" and saved["text"] == "#FFE08A"
    assert screen.preview.settings.get("chat-direction") == "down", "the preview follows at once"

    screen.messages_card.links.switch.click()
    assert settings()["chat-hide-links"] is True

    look.reset.click()
    assert chat_style.style(settings()) == chat_style.style({**settings(), **chat_style.DEFAULTS}), "Reset brings back the look"
    assert settings()["chat-hide-links"] is True, "but keeps the filters"
    assert look.direction.value() == "up" and look.text_color.color() == "#FFFFFF"


def test_launch_screen_works_on_each_avatar(application, qt_app, monkeypatch):
    from app.modules import slots
    from app.ui.screens.launch import LaunchScreen

    monkeypatch.setattr(am.AudioSource, "start", lambda self, kind="mic", device=None, target="": None)
    window = application.window
    index = next(i for i, s in enumerate(window.screens) if isinstance(s, LaunchScreen))
    window.show_page(index)
    screen = window.screens[index]
    assert list(screen.slot_bar.buttons) == [1] and not screen.slot_off.isVisible()
    fox = sm.create_profile("Fox", {})
    screen.slot_bar._add()
    qt_app.processEvents()
    assert screen.slot_id == 2 and list(screen.slot_bar.buttons) == [1, 2]
    screen.image_combo.setCurrentIndex(screen.image_combo.findData(fox["id"]))
    assert slots.get(2)["image-profile"] == fox["id"] and lm.active_image_profile_id() == 1, "only the second avatar"
    application.state.start_server(_free_port())
    assert screen.url.text().endswith("/widget/2")
    application.state.update_slot(2, enabled=False)
    qt_app.processEvents()
    assert screen.slot_off.text() == i18n.t("slots.off_hint")
    screen.slot_bar.choose(1)
    assert screen.url.text().endswith("/widget") and screen.image_combo.currentData() == 1
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    monkeypatch.setattr("app.ui.screens.launch.confirm", lambda *a, **k: True)
    screen.slot_bar.choose(2)
    screen.slot_bar._remove(slots.get(2))
    qt_app.processEvents()
    assert slots.get(2) is None and screen.slot_id == 1 and list(screen.slot_bar.buttons) == [1]


def test_sound_screen_picks_a_source(application, qt_app, monkeypatch):
    from app.modules import audio_capture
    from app.ui.screens.sound import SoundScreen

    started = []
    monkeypatch.setattr(audio_capture, "supported", lambda: {"system": True, "app": True})
    monkeypatch.setattr(audio_capture, "list_apps", lambda: [{"app": "Discord.exe", "name": "Discord"}])
    monkeypatch.setattr(audio_capture, "list_outputs", lambda: [{"id": "x", "name": "Speakers"}])
    monkeypatch.setattr(am.AudioSource, "start", lambda self, kind="mic", device=None, target="": started.append((kind, target)))
    window = application.window
    index = next(i for i, s in enumerate(window.screens) if isinstance(s, SoundScreen))
    window.show_page(index)
    screen = window.screens[index]
    assert screen.mic_box.isVisible() and not screen.target_box.isVisible()
    screen.source_switch._choose("app")
    assert screen.target_box.isVisible() and screen.target_combo.currentData() == "Discord.exe"
    assert started[-1] == ("app", "Discord.exe"), "the live level follows the choice at once"
    data = screen.editor_data()
    assert data["source"] == "app" and data["app"] == "Discord.exe"
    screen.source_switch._choose("system")
    assert screen.target_combo.currentData() == "" and "Speakers" in [screen.target_combo.itemText(i) for i in range(screen.target_combo.count())]
    screen.source_switch._choose("app")
    assert screen.target_combo.currentData() == "Discord.exe", "each source keeps its own choice"
    monkeypatch.setattr(audio_capture, "supported", lambda: {"system": True, "app": False})
    screen._fill_targets()
    assert not screen.target_combo.isEnabled() and screen.target_hint.text() == i18n.t("source.unsupported_app")


def test_panel_widgets_follow_their_avatar(application, qt_app):
    from app.modules import panel_layout as pl, slots

    fox = sm.create_profile("Fox", {})
    slots.add("Friend", image=fox["id"])
    layout = {"pages": [{"cols": 4, "items": [
        {"type": "profiles", "x": 0, "y": 0, "slot": 2},
        {"type": "avatar", "x": 0, "y": 1, "slot": 2},
        {"type": "button", "action": "profile", "target": 1, "x": 0, "y": 3, "slot": 2},
        {"type": "sounds", "x": 0, "y": 4, "slot": 5},
    ]}]}
    sm.update_settings({"panel-layout": layout})
    state = wm.panel_state()
    widgets = state["pages"][0]["widgets"]
    assert [(w["kind"], w.get("slot")) for w in widgets] == [("chips", 2), ("avatar", 2), ("button", 2)], \
        "a widget of a removed avatar disappears"
    assert widgets[0]["title"].endswith("· Friend")
    assert {s["id"]: s["profile"] for s in state["slots"]} == {1: 1, 2: fox["id"]}
    assert pl.normalize_item({"type": "avatar", "slot": "99"}, 4)["slot"] == pl.MAX_SLOT


def _wait(qt_app, condition):
    import time

    for _ in range(100):
        qt_app.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return False


def test_twitch_login_is_in_settings(application, qt_app, monkeypatch):
    from app.modules.twitch.account import account
    from app.ui.screens.settings import SettingsScreen
    from app.ui.screens.stream import ChatScreen

    window = application.window
    chat = next(s for s in window.screens if isinstance(s, ChatScreen))
    assert not hasattr(chat, "twitch_card") and not hasattr(chat, "rewards_card")
    settings_index = next(i for i, s in enumerate(window.screens) if isinstance(s, SettingsScreen))
    window.show_page(settings_index)
    card = window.screens[settings_index].twitch_card
    assert card.button.text() == i18n.t("twitch.sign_in") and card.who.text() == i18n.t("twitch.not_signed_in")
    monkeypatch.setattr(account, "begin_sign_in", lambda: None)
    card._toggle()
    assert card.error.isVisible() and card.error.text() == i18n.t("twitch.no_code")
    monkeypatch.setattr(account, "user", lambda: {"id": "1", "login": "me", "name": "Me"})
    monkeypatch.setattr(account, "signed_in", lambda: True)
    account.eventsub.status = "connected"
    card.refresh()
    assert card.who.text() == "Me" and card.button.text() == i18n.t("twitch.sign_out")
    account.eventsub.status = "off"


def test_rewards_tab_edits_our_rewards_and_only_shows_the_others(application, qt_app, monkeypatch):
    from app.modules.twitch import helix
    from app.modules.twitch.account import account
    from app.ui.screens.rewards import RewardsScreen

    window = application.window
    index = next(i for i, s in enumerate(window.screens) if isinstance(s, RewardsScreen))
    screen = window.screens[index]
    window.show_page(index)
    assert screen.signed_out.isVisible() and not screen.body.isVisible()
    rewards = [
        {"id": "r1", "title": "Hat", "cost": 50, "manageable": True, "is_enabled": True, "prompt": "a hat",
         "background_color": "#112233", "max_per_stream_setting": {"is_enabled": True, "max_per_stream": 7},
         "global_cooldown_setting": {"is_enabled": True, "global_cooldown_seconds": 90}},
        {"id": "r2", "title": "Theirs", "cost": 10, "manageable": False, "is_enabled": True}]
    saved, removed = [], []
    monkeypatch.setattr(account, "user", lambda: {"id": "1", "login": "me", "name": "Me"})
    monkeypatch.setattr(account, "signed_in", lambda: True)
    monkeypatch.setattr(account, "rewards", lambda: rewards)
    monkeypatch.setattr(account, "save_reward", lambda reward_id, options: saved.append((reward_id, options)) or "")
    monkeypatch.setattr(account, "delete_reward", lambda reward_id: removed.append(reward_id) or "")
    from app.ui.widgets import dialogs

    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    account.eventsub.status = "connected"
    screen.refresh()
    assert _wait(qt_app, lambda: screen.list.count() == 2)
    assert screen.body.isVisible() and screen.fields.isEnabled()
    assert screen.title_edit.text() == "Hat" and screen.cost.value() == 50
    assert screen.max_stream.check.isChecked() and screen.max_stream.number.value() == 7
    assert not screen.max_user.check.isChecked() and screen.cooldown.number.value() == 90
    screen.cost.setValue(75)
    screen.max_user.check.setChecked(True)
    screen.max_user.number.setValue(2)
    screen.paused.setChecked(True)
    screen._save()
    assert _wait(qt_app, lambda: bool(saved))
    reward_id, options = saved[0]
    assert reward_id == "r1" and options["cost"] == 75 and options["max_user"] == 2 and options["max_stream"] == 7
    assert options["paused"] is True and options["cooldown"] == 90 and options["color"].lower() == "#112233"
    body = helix.reward_body({"max_stream": 0, "cooldown": 30, "max_user": 3, "enabled": False})
    assert body == {"is_max_per_stream_enabled": False, "is_global_cooldown_enabled": True,
                    "global_cooldown_seconds": 30, "is_max_per_user_per_stream_enabled": True,
                    "max_per_user_per_stream": 3, "is_enabled": False}
    screen.list.setCurrentRow(1)
    assert not screen.fields.isEnabled() and not screen.save.isEnabled() and not screen.delete.isEnabled()
    screen.list.setCurrentRow(0)
    screen._delete()
    assert _wait(qt_app, lambda: bool(removed)) and removed == ["r1"]
    screen._new()
    screen.title_edit.setText("Fresh")
    screen._save()
    assert _wait(qt_app, lambda: len(saved) == 2) and saved[1][0] == "" and saved[1][1]["title"] == "Fresh"
    account.eventsub.status = "off"


def test_voice_catalog_searches_filters_downloads_and_the_card_removes(application, qt_app, monkeypatch, tmp_path):
    import time

    from app.modules.tts import engines, neural, voices_store as store
    from app.ui.screens.tts import TtsScreen
    from app.ui.screens.tts_voices import VoiceCatalog

    root = tmp_path / "voices"
    monkeypatch.setattr(neural, "voices_dir", lambda: root)
    base = store.DOWNLOAD_BASE
    listing = [{"id": "ru_RU-one-medium", "language": "ru-RU", "name": "One", "quality": "medium", "size": 18000000,
                "url": base + "a", "sha256": "a" * 64, "license": "", "usage": "unknown"},
               {"id": "en_US-two-medium", "language": "en-US", "name": "Two", "quality": "medium", "size": 19000000,
                "url": base + "b", "sha256": "b" * 64, "license": "", "usage": "unknown"},
               {"id": "de_DE-three-low", "language": "de-DE", "name": "Three", "quality": "low", "size": 17000000,
                "url": base + "c", "sha256": "c" * 64, "license": "", "usage": "unknown"}]
    outcome = {"fail": "", "list_fail": ""}

    def fake_refresh():
        if outcome["list_fail"]:
            raise store.VoiceError(outcome["list_fail"])
        return [dict(v) for v in listing]

    def fake_install(voice, progress=None, cancel=None):
        for done in (50, 100):
            progress(done, 100)
        if outcome["fail"]:
            raise store.VoiceError(outcome["fail"])
        (root / voice["id"]).mkdir(parents=True)
        (root / voice["id"] / "m.onnx").write_bytes(b"x")
        (root / voice["id"] / "tokens.txt").write_text("a 1", encoding="utf-8")
        (root / voice["id"] / "MODEL_CARD").write_text("* License: CC0", encoding="utf-8")
        engines.refresh("neural")

    cached = {"voices": []}
    monkeypatch.setattr(store, "catalog", lambda: [dict(v) for v in cached["voices"]])

    def fake_refresh_and_cache():
        cached["voices"] = fake_refresh()
        return store.catalog()

    monkeypatch.setattr(store, "refresh", fake_refresh_and_cache)
    monkeypatch.setattr(store, "install", fake_install)
    attempts = {"de": 0}

    def fake_license(voice, allow_network=True):
        if not allow_network or voice["id"].startswith("ru"):
            return {"license": "CC0", "usage": "free"}
        if voice["id"].startswith("en"):
            return {"license": "CC BY-NC-SA 4.0", "usage": "noncommercial"}
        attempts["de"] += 1
        if attempts["de"] == 1:
            raise store.VoiceError("network", "down")
        return {"license": "See URL", "usage": "unknown"}

    monkeypatch.setattr(store, "license_of", fake_license)

    def settle(dialog, until):
        deadline = time.time() + 5
        while not until() and time.time() < deadline:
            qt_app.processEvents()
            time.sleep(0.01)
        qt_app.processEvents()

    dialog = VoiceCatalog(application.window, application.state)
    settle(dialog, lambda: not dialog._refreshing)
    assert len(dialog._voices) == 3 and dialog.rows.count() == 4

    dialog.search.setText("three")
    dialog._fill()
    assert dialog.rows.count() == 2
    dialog.search.setText("русск")
    dialog._fill()
    assert dialog.rows.count() == 2
    dialog.search.setText("")
    dialog.language.setCurrentIndex(dialog.language.findData("en-US"))
    assert dialog.rows.count() == 2
    dialog.language.setCurrentIndex(0)

    settle(dialog, lambda: not dialog._checking)
    assert [v["usage"] for v in dialog._voices[:2]] == ["free", "noncommercial"]
    assert dialog._failed == {"de_DE-three-low"} and not dialog._voices[2]["license"]
    dialog._check_license(dialog._voices[2])
    settle(dialog, lambda: not dialog._checking)
    assert dialog._voices[2]["license"] == "See URL" and not dialog._failed
    dialog._fill()
    dialog.usage.setCurrentIndex(dialog.usage.findData("noncommercial"))
    assert dialog.rows.count() == 2
    dialog.usage.setCurrentIndex(0)

    outcome["fail"] = "hash"
    dialog._download(dialog._voices[0])
    settle(dialog, lambda: not dialog._downloading)
    assert dialog._error and not store.is_installed("ru_RU-one-medium")
    outcome["fail"] = ""
    dialog._download(dialog._voices[0])
    assert dialog._downloading == "ru_RU-one-medium"
    dialog._download(dialog._voices[2])
    assert dialog._downloading == "ru_RU-one-medium", "one download at a time"
    settle(dialog, lambda: not dialog._downloading)
    assert dialog._error == "" and store.is_installed("ru_RU-one-medium") and dialog.changed
    assert sm.load_settings()["settings"]["tts-voice"] == "neural:ru_RU-one-medium"

    sm.update_settings({"tts-voice": "sapi:other"})
    dialog._download(dialog._voices[1])
    settle(dialog, lambda: not dialog._downloading)
    assert sm.load_settings()["settings"]["tts-voice"] == "neural:en_US-two-medium", "a fresh neural voice replaces a system one"
    dialog._download(dialog._voices[2])
    settle(dialog, lambda: not dialog._downloading)
    assert sm.load_settings()["settings"]["tts-voice"] == "neural:en_US-two-medium", "a chosen neural voice is kept"

    dialog.only_installed.setChecked(True)
    assert dialog.rows.count() == 4
    dialog.platform.setCurrentIndex(dialog.platform.findData("system"))
    assert dialog.rows.count() >= 1
    dialog.close()

    outcome["list_fail"] = "network"
    offline = VoiceCatalog(application.window, application.state)
    settle(offline, lambda: not offline._refreshing)
    assert offline.message.text() == i18n.t("tts.catalog_offline_cached")
    offline.close()

    screen = next(s for s in application.window.screens if isinstance(s, TtsScreen))
    application.window.show_page(application.window.screens.index(screen))
    qt_app.processEvents()
    screen._fill_catalog()
    assert screen.voices_list.count() == 3
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    sm.update_settings({"tts-voice": "neural:en_US-two-medium"})
    screen._remove_voice({"id": "en_US-two-medium", "name": "Two"})
    assert not store.is_installed("en_US-two-medium") and sm.load_settings()["settings"]["tts-voice"] == ""


def test_voice_catalog_imports_own_voices_and_reports_why_a_file_is_refused(application, qt_app, monkeypatch, tmp_path):
    import time
    from pathlib import Path

    from app.modules.tts import custom_voices as cv, engines, neural, voices_store as store
    from app.ui.screens.tts_voices import VoiceCatalog

    root = tmp_path / "voices"
    monkeypatch.setattr(neural, "voices_dir", lambda: root)
    monkeypatch.setattr(store, "catalog", lambda: [])
    monkeypatch.setattr(store, "is_stale", lambda: False)
    outcome = {"fail": ""}

    def fake_import(path, name=""):
        if outcome["fail"]:
            raise store.VoiceError(outcome["fail"], "details")
        folder = root / "en_US-zeus-custom"
        folder.mkdir(parents=True)
        (folder / "model.onnx").write_bytes(b"x")
        (folder / "tokens.txt").write_text("a 1", encoding="utf-8")
        (folder / "MODEL_CARD").write_text("* License: Unknown", encoding="utf-8")
        (folder / "custom.json").write_text('{"name": "Zeus", "language": "en_US"}', encoding="utf-8")
        engines.refresh("neural")
        return "en_US-zeus-custom"

    monkeypatch.setattr(cv, "import_voice", fake_import)
    dialog = VoiceCatalog(application.window, application.state)

    def settle():
        deadline = time.time() + 5
        while dialog._importing and time.time() < deadline:
            qt_app.processEvents()
            time.sleep(0.01)
        qt_app.processEvents()

    for reason, key in (("unsupported", "tts.custom_err_unsupported"), ("unsafe", "tts.custom_err_unsafe"),
                        ("phonemizer", "tts.custom_err_phonemizer"), ("model", "tts.custom_err_model")):
        outcome["fail"] = reason
        dialog.import_file(Path("x.onnx"))
        settle()
        assert dialog.message.text() == i18n.t(key)
    outcome["fail"] = ""
    dialog.import_file(Path("x.onnx"))
    assert dialog._importing and not dialog.add_button.isEnabled()
    settle()
    assert dialog.changed and dialog.add_button.isEnabled()
    assert sm.load_settings()["settings"]["tts-voice"] == "neural:en_US-zeus-custom"
    assert dialog.message.text() == i18n.t("tts.custom_added", name="Zeus (custom)")
    assert dialog.rows.count() == 2
    dialog.close()
