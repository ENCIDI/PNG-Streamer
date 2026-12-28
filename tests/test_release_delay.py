import pytest

from app.modules import logic_manager as lm, storage_manager as sm


@pytest.fixture
def clock(monkeypatch):
    now = {"t": 1000.0}
    monkeypatch.setattr(lm.time, "monotonic", lambda: now["t"])
    lm.reset_holds()
    yield now
    lm.reset_holds()


def _profile(delay=150, profile_id=7):
    return {
        "id": profile_id,
        "mode": "simple",
        "images": [
            {"id": 0, "path-to-image": "a.png", "volume-level": 0, "shake-level": 0},
            {"id": 1, "path-to-image": "b.png", "volume-level": 30, "shake-level": 0},
            {"id": 2, "path-to-image": "c.png", "volume-level": 60, "shake-level": 0},
        ],
        "release-delay-ms": delay,
    }


def _frame(profile, volume, slot="s"):
    return lm.compute_state(volume=volume, profile=profile, slot=slot)["frame"]


def test_going_up_is_immediate(clock):
    profile = _profile()
    assert _frame(profile, 0) == 0
    assert _frame(profile, 40) == 1
    assert _frame(profile, 90) == 2


def test_a_short_dip_does_not_lower_the_frame(clock):
    profile = _profile(delay=150)
    assert _frame(profile, 90) == 2
    clock["t"] += 0.05
    assert _frame(profile, 10) == 2
    clock["t"] += 0.05
    assert _frame(profile, 10) == 2
    clock["t"] += 0.05
    assert _frame(profile, 90) == 2
    clock["t"] += 0.5
    assert _frame(profile, 10) == 2, "the timer starts again after the volume came back"


def test_the_frame_is_lowered_after_the_delay(clock):
    profile = _profile(delay=150)
    assert _frame(profile, 90) == 2
    for _ in range(3):
        clock["t"] += 0.05
        assert _frame(profile, 10) == 2
    clock["t"] += 0.06
    assert _frame(profile, 10) == 0, "all the way down to the frame that fits the volume"


def test_a_partial_drop_goes_to_the_frame_that_fits_when_the_delay_ends(clock):
    profile = _profile(delay=100)
    assert _frame(profile, 90) == 2
    clock["t"] += 0.05
    assert _frame(profile, 40) == 2
    clock["t"] += 0.1
    assert _frame(profile, 40) == 1


def test_zero_delay_keeps_the_old_behavior(clock):
    profile = _profile(delay=0)
    assert _frame(profile, 90) == 2
    assert _frame(profile, 10) == 0


def test_a_long_pause_between_calls_starts_fresh(clock):
    profile = _profile(delay=150)
    assert _frame(profile, 90) == 2
    clock["t"] += 5
    assert _frame(profile, 10) == 0


def test_slots_do_not_share_the_hold(clock):
    profile = _profile(delay=150)
    assert _frame(profile, 90, slot="a") == 2
    assert _frame(profile, 10, slot="b") == 0
    clock["t"] += 0.05
    assert _frame(profile, 10, slot="a") == 2


def test_changing_the_frames_resets_the_hold(clock):
    profile = _profile(delay=150)
    assert _frame(profile, 90) == 2
    other = _profile(delay=150)
    other["images"][2]["volume-level"] = 80
    clock["t"] += 0.05
    assert _frame(other, 10) == 0


def test_the_stateless_pickers_ignore_the_delay(clock):
    profile = _profile(delay=150)
    assert lm.pick_frame(profile, 90)["id"] == 2
    assert lm.pick_frame(profile, 10)["id"] == 0


def test_the_delay_is_stored_and_checked_in_the_profile():
    assert sm.SIMPLE_PROFILE_TEMPLATE["release-delay-ms"] == 150
    old = {"id": 3, "mode": "simple", "images": []}
    assert sm.normalize_image_profile(old)["release-delay-ms"] == 150
    for raw, expected in ((400, 400), (-5, 0), (99999, 2000), ("abc", 150), (float("nan"), 150), (None, 150)):
        profile = sm.normalize_image_profile({**old, "release-delay-ms": raw})
        assert profile["release-delay-ms"] == expected
    assert lm.release_delay_ms(None) == 150 and lm.release_delay_ms({"release-delay-ms": 80}) == 80
