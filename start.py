"""Container entry point. Initialize the mounted volume before serving requests."""
import os
from pathlib import Path


def configure_volume():
    data = Path("/data")
    railway = bool(os.getenv("RAILWAY_PROJECT_ID"))
    if railway:
        if os.getenv("RAILWAY_VOLUME_MOUNT_PATH") != str(data):
            raise RuntimeError("Attach a persistent Railway volume at /data")
        if os.getenv("APP_ENV") == "local":
            raise RuntimeError("Railway requires secure cookies. Remove APP_ENV=local")
        for key, subdir in (("CHROMA_PATH", "chroma"), ("UPLOAD_PATH", "uploads")):
            if os.getenv(key) != str(data / subdir):
                raise RuntimeError(f"Expected {key}=/data/{subdir}")
    if os.geteuid() == 0:
        # Railway may mount a new volume owned by root. Do not run the API as root.
        import pwd

        user = pwd.getpwnam("rag")
        os.chown(data, user.pw_uid, user.pw_gid)
        os.setgroups([])
        os.setgid(user.pw_gid)
        os.setuid(user.pw_uid)
        os.environ["HOME"] = user.pw_dir
    if not os.access(data, os.W_OK | os.X_OK):
        raise RuntimeError("The rag user needs write access to /data")
    return railway


def main():
    port = int(os.getenv("PORT", "8000"))
    if not 1 <= port <= 65535:
        raise ValueError("Invalid PORT")
    if configure_volume():
        from auth import Auth
        from rag_core import import_faqs

        Auth()  # Validate credentials before any paid calls.
        print(f"FAQ sync: {import_faqs()} new or changed chunks", flush=True)
    os.execvp("uvicorn", ["uvicorn", "api_server:app", "--host", "0.0.0.0",
                           "--port", str(port), "--workers", "1", "--no-access-log"])


if __name__ == "__main__":
    main()
