import pytest
import start


@pytest.fixture
def railway(monkeypatch):
    for key, value in {
        "RAILWAY_PROJECT_ID": "test", "RAILWAY_VOLUME_MOUNT_PATH": "/data",
        "CHROMA_PATH": "/data/chroma", "UPLOAD_PATH": "/data/uploads",
        "APP_ENV": "production", "PORT": "9137",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(start.os, "geteuid", lambda: 10001)
    monkeypatch.setattr(start.os, "access", lambda path, mode: True)


@pytest.mark.parametrize("key,value", [
    ("RAILWAY_VOLUME_MOUNT_PATH", ""), ("CHROMA_PATH", "/tmp/chroma"),
    ("UPLOAD_PATH", "/tmp/uploads"), ("APP_ENV", "local"),
])
def test_unsafe_railway_settings(railway, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(RuntimeError):
        start.configure_volume()


def test_start_syncs_before_launch(railway, monkeypatch):
    calls = []
    monkeypatch.setattr("rag_core.import_faqs", lambda: calls.append("sync") or 0)
    monkeypatch.setattr(start.os, "execvp", lambda exe, args: calls.append(args))
    start.main()
    assert calls[0] == "sync"
    args = calls[1]
    assert args[args.index("--port") + 1] == "9137"
    assert args[args.index("--workers") + 1] == "1"
