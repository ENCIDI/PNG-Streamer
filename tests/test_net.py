import ssl

import pytest

from app.modules import net


def test_context_uses_certifi():
    context = net.ssl_context()
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname


def block_certifi(monkeypatch):
    import builtins

    real = builtins.__import__

    def fake(name, *args, **kwargs):
        if name == "certifi":
            raise ImportError("no certifi")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake)


def test_missing_certifi_falls_back_and_logs_once(monkeypatch):
    block_certifi(monkeypatch)
    monkeypatch.setattr(net, "_warned", False)
    warnings = []
    monkeypatch.setattr(net._LOGGER, "warning", lambda *a, **k: warnings.append(a))
    first = net.ssl_context()
    second = net.ssl_context()
    assert isinstance(first, ssl.SSLContext) and isinstance(second, ssl.SSLContext)
    assert len(warnings) == 1


def test_strict_context_fails_without_certifi(monkeypatch):
    block_certifi(monkeypatch)
    with pytest.raises(ImportError):
        net.ssl_context(strict=True)


def test_update_manager_context_is_strict(monkeypatch):
    from app.modules import update_manager

    block_certifi(monkeypatch)
    with pytest.raises(ImportError):
        update_manager._ssl_context()


def test_open_url_passes_the_context(monkeypatch):
    seen = {}

    def fake(request, timeout=None, context=None):
        seen.update(request=request, timeout=timeout, context=context)
        return "response"

    monkeypatch.setattr(net.urllib.request, "urlopen", fake)
    assert net.open_url("req", timeout=5) == "response"
    assert seen["timeout"] == 5 and isinstance(seen["context"], ssl.SSLContext)
