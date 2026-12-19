import io
import json
import sys
import tarfile
import zipfile

import pytest

from test_tts import fake_sherpa, neural_dir

PHONEMES = {"_": [0], "^": [1], "$": [2], " ": [3], "a": [4], "b": [5], "aɪ": [6], "x": [7, 8]}


def config(**changes):
    data = {"audio": {"sample_rate": 22050, "quality": "medium"}, "espeak": {"voice": "en-us"}, "phoneme_type": "espeak",
            "num_speakers": 1, "phoneme_id_map": PHONEMES, "language": {"code": "en_US"}}
    data.update(changes)
    return json.dumps(data)


@pytest.fixture
def raw(tmp_path):
    folder = tmp_path / "download"
    folder.mkdir()
    (folder / "zeus-medium.onnx").write_bytes(b"MODEL-BYTES" * 100)
    (folder / "zeus-medium.onnx.json").write_text(config(), encoding="utf-8")
    return folder


def test_a_raw_piper_model_is_made_readable_and_test_spoken(neural_dir, fake_sherpa, raw):
    from app.modules.tts import custom_voices as cv, engines, voices_store

    voice_id = cv.import_voice(raw / "zeus-medium.onnx")
    assert voice_id == "en_US-zeus-custom"
    folder = neural_dir / voice_id
    assert sorted(p.name for p in folder.iterdir()) == ["MODEL_CARD", "custom.json", "model.onnx", "tokens.txt"]
    lines = (folder / "tokens.txt").read_text(encoding="utf-8").splitlines()
    assert lines == ["_ 0", "^ 1", "$ 2", "  3", "a 4", "b 5", "x 7"], "multi-letter symbols are dropped, the first id is kept"
    model = (folder / "model.onnx").read_bytes()
    assert model.startswith(b"MODEL-BYTES") and b"model_type" in model[-400:] and b"piper" in model[-400:]
    assert b"has_espeak" in model and b"n_speakers" in model and b"sample_rate" in model
    mark = cv.info(voice_id)
    assert mark["converted"] is True and mark["name"] == "zeus" and mark["language"] == "en_US"
    assert voices_store.license_of({"id": voice_id}, allow_network=False)["usage"] == "unknown"
    assert fake_sherpa and fake_sherpa[-1].calls[0][0] == cv.TEST_PHRASE
    assert {"id": "neural:" + voice_id, "name": "Zeus (custom)", "language": "en-US"} in engines.ENGINES["neural"].voices()
    assert cv.is_custom(voice_id) and not cv.is_custom("ru_RU-dmitri-medium")

    again = cv.import_voice(raw / "zeus-medium.onnx")
    assert again == "en_US-zeus_2-custom"


def test_an_already_prepared_model_is_not_changed(neural_dir, fake_sherpa, tmp_path):
    from app.modules.tts import custom_voices as cv

    folder = tmp_path / "ready"
    folder.mkdir()
    body = b"X" * 5000 + b"model_type" + b"vits" + b"comment" + b"piper"
    (folder / "m.onnx").write_bytes(body)
    (folder / "tokens.txt").write_text("a 1\n", encoding="utf-8")
    (folder / "MODEL_CARD").write_text("* License: CC0\n", encoding="utf-8")
    voice_id = cv.import_voice(folder, name="Свой Голос")
    assert voice_id == "und-voice-custom"
    assert (neural_dir / voice_id / "model.onnx").read_bytes() == body
    assert cv.info(voice_id)["converted"] is False
    assert (neural_dir / voice_id / "MODEL_CARD").read_text(encoding="utf-8") == "* License: CC0\n"


def test_a_model_that_does_not_run_is_removed_again(neural_dir, fake_sherpa, raw, monkeypatch):
    from app.modules.tts import custom_voices as cv, engines, voices_store

    engines.ENGINES["neural"].unload()

    def broken(self, text, sid=0, speed=1.0):
        raise RuntimeError("bad graph")

    monkeypatch.setattr(sys.modules["sherpa_onnx"].OfflineTts, "generate", broken)
    with pytest.raises(voices_store.VoiceError) as caught:
        cv.import_voice(raw / "zeus-medium.onnx")
    assert caught.value.reason == "model"
    assert not any(p.name.endswith("-custom") or p.name.startswith(".") for p in neural_dir.iterdir())


def test_unusable_files_are_refused_with_a_reason(neural_dir, fake_sherpa, raw, tmp_path):
    from app.modules.tts import custom_voices as cv, voices_store

    def reason(path):
        with pytest.raises(voices_store.VoiceError) as caught:
            cv.import_voice(path)
        return caught.value.reason

    lonely = tmp_path / "lonely.onnx"
    lonely.write_bytes(b"x" * 100)
    assert reason(lonely) == "unsupported"
    assert reason(tmp_path / "missing.onnx") == "unsupported"
    notes = tmp_path / "notes.txt"
    notes.write_text("hi", encoding="utf-8")
    assert reason(notes) == "unsupported"
    (raw / "zeus-medium.onnx.json").write_text(config(phoneme_type="text"), encoding="utf-8")
    assert reason(raw / "zeus-medium.onnx") == "phonemizer"
    (raw / "zeus-medium.onnx.json").write_text("{not json", encoding="utf-8")
    assert reason(raw / "zeus-medium.onnx") == "unsupported"
    (raw / "zeus-medium.onnx.json").write_text(config(phoneme_id_map={}), encoding="utf-8")
    assert reason(raw / "zeus-medium.onnx") == "unsupported"
    assert not [p for p in neural_dir.iterdir() if p.name.startswith(".")]


def test_archives_are_unpacked_safely(neural_dir, fake_sherpa, tmp_path):
    from app.modules.tts import custom_voices as cv, voices_store

    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as archive:
        archive.writestr("pack/zeus-medium.onnx", b"M" * 300)
        archive.writestr("pack/zeus-medium.onnx.json", config())
        archive.writestr("pack/readme.exe", b"ignored")
        archive.writestr("pack/MODEL_CARD", "* License: CC BY 4.0\n")
    voice_id = cv.import_voice(good)
    assert voice_id == "en_US-zeus-custom"
    assert sorted(p.name for p in (neural_dir / voice_id).iterdir()) == ["MODEL_CARD", "custom.json", "model.onnx", "tokens.txt"]

    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as archive:
        archive.writestr("../escape.onnx", b"M")
    with pytest.raises(voices_store.VoiceError) as caught:
        cv.import_voice(evil)
    assert caught.value.reason == "unsafe"
    assert not (tmp_path / "escape.onnx").exists()

    tarred = tmp_path / "pack.tar.bz2"
    with tarfile.open(tarred, "w:bz2") as archive:
        for name, data in (("v/a.onnx", b"M" * 300), ("v/a.onnx.json", config().encode())):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    assert cv.import_voice(tarred).endswith("-custom")

    linked = tmp_path / "link.tar"
    with tarfile.open(linked, "w") as archive:
        info = tarfile.TarInfo("v/a.onnx")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        archive.addfile(info)
    with pytest.raises(voices_store.VoiceError) as caught:
        cv.import_voice(linked)
    assert caught.value.reason == "unsafe"

    huge = tmp_path / "huge.zip"
    with zipfile.ZipFile(huge, "w") as archive:
        for index in range(cv.MAX_FILES + 5):
            archive.writestr(f"f{index}.txt", b"x")
    with pytest.raises(voices_store.VoiceError) as caught:
        cv.import_voice(huge)
    assert caught.value.reason == "unsafe"


def test_a_voice_can_be_exported_and_imported_again(neural_dir, fake_sherpa, raw, tmp_path):
    from app.modules.tts import custom_voices as cv, voices_store

    voice_id = cv.import_voice(raw / "zeus-medium.onnx", name="Zeus")
    target = cv.export_voice(voice_id, tmp_path / "zeus")
    assert target.suffix == ".pgvoice"
    with zipfile.ZipFile(target) as archive:
        assert sorted(archive.namelist()) == ["MODEL_CARD", "model.onnx", "tokens.txt", "voice.json"]
        manifest = json.loads(archive.read("voice.json"))
    assert manifest["format"] == 1 and manifest["name"] == "Zeus" and manifest["language"] == "en_US"
    voices_store.remove(voice_id)
    assert cv.import_voice(target) == voice_id
    assert cv.info(voice_id)["converted"] is False
    with pytest.raises(voices_store.VoiceError):
        cv.export_voice("en_US-nothing-custom", tmp_path / "x")
