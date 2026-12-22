"""Start isolated synthetic API + worker for real browser acceptance tests."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet
from platform_api.migrate import migrate
from platform_api.seed import seed


def main():
    with tempfile.TemporaryDirectory() as folder:
        os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(folder) / "browser.db")
        os.environ["APP_ENV"] = "development"
        os.environ["PROVIDER_SECRET_KEY"] = Fernet.generate_key().decode()
        os.environ["AI_PROVIDER"] = "ollama"
        os.environ["OLLAMA_MODEL"] = ""
        os.environ["PUBLIC_WORKSPACE_RUNTIME"] = "external"
        os.environ["DEMO_PASSWORD"] = "synthetic-e2e-password"
        migrate(os.environ["DATABASE_URL"])
        seed()
        from platform_api.app import create_app, passwords
        from platform_api.database import (
            LoginWindow,
            Membership,
            Organization,
            Project,
            PublicWorkspace,
            User,
            connect,
        )

        engine, sessions = connect(os.environ["DATABASE_URL"])
        with sessions.begin() as db:
            user = User(
                email="owner@offload.example",
                password_hash=passwords.hash(os.environ["DEMO_PASSWORD"]),
            )
            org = Organization(name="External runtime acceptance")
            db.add_all([user, org])
            db.flush()
            db.add_all(
                [
                    PublicWorkspace(organization_id=org.id),
                    Membership(user_id=user.id, organization_id=org.id, role="owner"),
                    Project(organization_id=org.id, name="External runtime acceptance"),
                ]
            )
        engine.dispose()
        worker = subprocess.Popen([sys.executable, "-m", "platform_api.worker"])
        try:
            import uvicorn
            from sqlalchemy import delete

            app = create_app(os.environ["DATABASE_URL"])

            @app.middleware("http")
            async def isolate_synthetic_login_budget(request, call_next):
                # The serial browser suite intentionally signs into one loopback
                # test database many times. Its timing must not exhaust the
                # production minute budget; test_foundation exercises that
                # durable limit on the unmodified application.
                if request.method == "POST" and request.url.path == "/v1/sessions":
                    with app.state.sessions.begin() as db:
                        db.execute(delete(LoginWindow).where(LoginWindow.key.like("login:%")))
                return await call_next(request)

            uvicorn.run(app, host="127.0.0.1", port=8000)
        finally:
            worker.terminate()
            worker.wait(timeout=10)


if __name__ == "__main__":
    main()
