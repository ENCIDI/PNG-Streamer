import pytest

from app.modules import storage_manager as sm

LOCAL = ("127.0.0.1", 5000)
PHONE = ("192.168.1.50", 5000)


@pytest.fixture
def data(env):
    sm.init_storage()


def test_each_slot_runs_its_own_avatar(data):
    from app.modules import slots
    from app.studio import convert
    from app.studio.service import service, service_for, stop_all, sync_slots

    avatar = convert.create_from_simple(sm.get_profile_by_id(1), "classic")
    fox = sm.create_profile("Fox", {"mode": "advanced", "avatar": avatar})
    slots.add("Fox", image=fox["id"])
    second = service_for(2)
    assert second is service_for(2) and second is not service and second.slot_id == 2
    second._tick(16)
    service._tick(16)
    assert second.frame() is not None and second.avatar_id() == avatar
    assert service.frame() is None, "slot 1 still shows the simple sample profile"
    sync_slots([1])
    assert service_for(2) is not second, "a stopped slot gets a fresh avatar next time"
    stop_all()


def test_every_avatar_follows_the_mouse(data):
    from app.studio.service import service, service_for

    service.set_mouse(0.5, -0.25)
    assert service_for(3)._shared_mouse() == (0.5, -0.25)
