"""Configuration fails closed outside the test environment."""

import os
import subprocess
import sys
import textwrap


def _run(source: str, **env):
    completed = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(source)],
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout


def test_unset_environment_is_production():
    env = os.environ.copy()
    env.pop("APP_ENV", None)
    env.pop("SECRET_KEY", None)
    _run(
        """
        import os
        os.environ.pop("APP_ENV", None)
        os.environ.pop("SECRET_KEY", None)
        import importlib
        import config
        config = importlib.reload(config)
        assert config.APP_ENV == "production"
        try:
            config.validate_runtime_config()
        except RuntimeError as exc:
            assert "SECRET_KEY" in str(exc)
        else:
            raise SystemExit("production should reject an empty secret")
        """,
        APP_ENV="",
        SECRET_KEY="",
    )


def test_development_generates_a_secret_and_rejects_admin123():
    _run(
        """
        import os
        os.environ["APP_ENV"] = "development"
        os.environ.pop("SECRET_KEY", None)
        os.environ["INITIAL_ADMIN_PASSWORD"] = "admin123"
        import importlib
        import config
        config = importlib.reload(config)
        assert len(config.SECRET_KEY) >= 32
        assert config.SECRET_KEY != "novaledger-dev-secret-change-me"
        try:
            config.validate_initial_admin_credentials()
        except RuntimeError as exc:
            assert "admin123" in str(exc)
        else:
            raise SystemExit("development should reject admin123")
        """,
        APP_ENV="development",
        SECRET_KEY="",
        INITIAL_ADMIN_PASSWORD="admin123",
    )


def test_admin123_is_allowed_for_tests():
    _run(
        """
        import os
        os.environ["APP_ENV"] = "test"
        os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-isolated-tests"
        os.environ["INITIAL_ADMIN_PASSWORD"] = "admin123"
        import importlib
        import config
        config = importlib.reload(config)
        config.validate_runtime_config()
        config.validate_initial_admin_credentials()
        """,
        APP_ENV="test",
        SECRET_KEY="test-secret-key-that-is-long-enough-for-isolated-tests",
        INITIAL_ADMIN_PASSWORD="admin123",
    )
