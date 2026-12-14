"""Start a separate manual test session without changing the personal server or .env."""
import os
from pathlib import Path

import uvicorn


if __name__ == "__main__":
    backend = Path(__file__).resolve().parents[1] / "backend"
    root = backend / "storage" / "test"
    os.environ.update(
        MISTAKE_PROFILE="test", PORT="18765",
        CHAT_DATABASE_PATH=str(root / "chat.sqlite3"), ROLE_DATABASE_PATH=str(root / "roles.sqlite3"),
        LOCAL_SOURCE_WORKSPACE=str(root / "workspace"),
        IMAGE_STORAGE_DIR=str(root / "images"), VIDEO_STORAGE_DIR=str(root / "videos"),
    )
    uvicorn.run("app.main:app", app_dir=str(backend), host="127.0.0.1", port=18765)
