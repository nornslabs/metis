"""Tests for the Settings configuration class."""

import os
from base64 import urlsafe_b64encode
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from metis.core.config import AppSettings, Settings, get_settings


def get_valid_secret() -> str:
    """Return a valid 32-byte base64-encoded secret."""
    return urlsafe_b64encode(b"x" * 32).decode()


class TestSettingsDefaults:
    """Tests for default settings behavior."""

    def test_settings_has_correct_defaults(self) -> None:
        """Verify default values for app settings."""
        settings = Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            redis_url="redis://localhost:6379/0",
            encryption_master_key=get_valid_secret(),
        )

        assert settings.app_env == AppSettings.DEFAULT_APP_ENV
        assert settings.app_version == AppSettings.VERSION
        assert settings.log_level == "INFO"
        assert settings.log_json is False
        assert settings.db_pool_size == 10


class TestSettingsValidation:
    """Tests for Settings validation."""

    def test_missing_required_env_var_raises_validation_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Required env vars that are missing should raise ValidationError."""
        for name in ("DATABASE_URL", "REDIS_URL"):
            monkeypatch.delenv(name, raising=False)
        with pytest.raises(ValidationError) as exc_info:
            Settings()

        errors = exc_info.value.errors()
        # Should have errors for missing required fields
        error_messages = [str(e) for e in errors]
        combined_errors = " ".join(error_messages).lower()

        # Validation aliases use uppercase
        has_error = "database_url" in combined_errors or "redis_url" in combined_errors
        assert has_error

    def test_removed_jwt_settings_in_env_are_ignored(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An old ``.env`` that still sets ``AUTH_JWT_*`` keeps booting."""
        monkeypatch.setenv("AUTH_JWT_SECRET", "left-over-secret")
        monkeypatch.setenv("AUTH_JWT_AUDIENCE", "metis")

        settings = Settings()

        assert not hasattr(settings, "auth_jwt_secret")
        assert not hasattr(settings, "auth_jwt_audience")

    def test_encryption_master_key_must_be_32_bytes(self) -> None:
        """Encryption master key must decode to exactly 32 bytes."""
        # Use a valid base64 key that's NOT 32 bytes when decoded
        # "YWJjZGVmZ2hpamtsbW5vcA==" decodes to 24 bytes
        invalid_key = "YWJjZGVmZ2hpamtsbW5vcA=="  # 24 bytes when decoded

        with pytest.raises(ValidationError) as exc_info:
            Settings(
                database_url="postgresql+asyncpg://test:test@localhost:5432/test",
                redis_url="redis://localhost:6379/0",
                encryption_master_key=invalid_key,
            )

        # Check for either "32 bytes" or "32-byte" in error message
        error_str = str(exc_info.value)
        assert "32" in error_str and ("bytes" in error_str or "byte" in error_str)

    def test_llm_call_timeouts_default_to_60_and_240_seconds(self) -> None:
        settings = Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            redis_url="redis://localhost:6379/0",
            encryption_master_key=get_valid_secret(),
        )

        assert settings.llm_call_timeout_seconds == 60
        assert settings.llm_long_call_timeout_seconds == 240

    def test_the_long_llm_timeout_cannot_be_below_the_short_one(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            Settings(
                database_url="postgresql+asyncpg://test:test@localhost:5432/test",
                redis_url="redis://localhost:6379/0",
                encryption_master_key=get_valid_secret(),
                llm_call_timeout_seconds=120,
                llm_long_call_timeout_seconds=90,
            )

        assert "llm_long_call_timeout_seconds" in str(exc_info.value)

    def test_an_llm_timeout_below_ten_seconds_is_refused(self) -> None:
        with pytest.raises(ValidationError):
            Settings(
                database_url="postgresql+asyncpg://test:test@localhost:5432/test",
                redis_url="redis://localhost:6379/0",
                encryption_master_key=get_valid_secret(),
                llm_call_timeout_seconds=5,
            )

    @staticmethod
    def _flag_settings(**overrides: object) -> Settings:
        base: dict[str, object] = {
            "database_url": "postgresql+asyncpg://test:test@localhost:5432/test",
            "redis_url": "redis://localhost:6379/0",
            "encryption_master_key": get_valid_secret(),
            "web_base_url": "https://metis.example.com",
        }
        return Settings(**{**base, **overrides})  # type: ignore[arg-type]

    def test_feature_flags_default_to_the_static_provider(self) -> None:
        settings = self._flag_settings()

        assert settings.feature_flag_provider == "static"
        assert settings.flagsmith_environment_key is None
        assert settings.flagsmith_api_url == AppSettings.DEFAULT_FLAGSMITH_API_URL

    def test_flagsmith_without_an_environment_key_is_refused(self) -> None:
        with pytest.raises(ValidationError, match="flagsmith_environment_key"):
            self._flag_settings(feature_flag_provider="flagsmith")

    def test_a_client_side_flagsmith_key_is_refused_without_printing_it(self) -> None:
        with pytest.raises(ValidationError, match="server-side") as error:
            self._flag_settings(
                feature_flag_provider="flagsmith", flagsmith_environment_key="client-secret"
            )

        assert "client-secret" not in str(error.value)

    def test_an_unknown_feature_flag_provider_is_refused(self) -> None:
        with pytest.raises(ValidationError):
            self._flag_settings(feature_flag_provider="launchdarkly")

    def test_the_flagsmith_environment_key_is_redacted_in_repr(self) -> None:
        settings = self._flag_settings(
            feature_flag_provider="flagsmith", flagsmith_environment_key="ser.super-secret"
        )

        assert "ser.super-secret" not in repr(settings)

    @pytest.mark.parametrize(
        ("app_env", "url", "accepted"),
        [
            ("development", "http://localhost:8000/api/v1/", True),
            ("development", "http://flagsmith.example.com/api/v1/", False),
            ("staging", "http://localhost:8000/api/v1/", False),
            ("staging", "https://flags.example.com/api/v1/", True),
        ],
    )
    def test_flagsmith_api_url_must_be_https_outside_local_development(
        self, app_env: str, url: str, accepted: bool
    ) -> None:
        if accepted:
            assert (
                self._flag_settings(app_env=app_env, flagsmith_api_url=url).flagsmith_api_url == url
            )
            return
        with pytest.raises(ValidationError, match="flagsmith_api_url"):
            self._flag_settings(app_env=app_env, flagsmith_api_url=url)

    def test_run_recovery_defaults(self) -> None:
        settings = Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            redis_url="redis://localhost:6379/0",
            encryption_master_key=get_valid_secret(),
        )

        assert settings.run_recovery_interval_seconds == 30
        assert settings.run_recovery_max_attempts == 3
        assert settings.run_stall_seconds == 900

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("run_stall_seconds", 299),
            ("run_recovery_interval_seconds", 4),
            ("run_recovery_interval_seconds", 60),
            ("run_recovery_max_attempts", 0),
        ],
    )
    def test_run_recovery_settings_out_of_range_are_refused(self, field: str, value: int) -> None:
        with pytest.raises(ValidationError):
            Settings(
                database_url="postgresql+asyncpg://test:test@localhost:5432/test",
                redis_url="redis://localhost:6379/0",
                encryption_master_key=get_valid_secret(),
                **{field: value},
            )

    def test_production_requires_log_json(self) -> None:
        """Production environment must have log_json=True."""
        with pytest.raises(ValidationError) as exc_info:
            Settings(
                app_env="production",
                web_base_url="https://metis.example.com",
                database_url="postgresql+asyncpg://test:test@localhost:5432/test",
                redis_url="redis://localhost:6379/0",
                encryption_master_key=get_valid_secret(),
                log_json=False,
            )

        assert "log_json" in str(exc_info.value).lower()

    def test_valid_256_b64_key_passes_validation(self) -> None:
        """A valid 32-byte base64 key should pass validation."""
        settings = Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            redis_url="redis://localhost:6379/0",
            encryption_master_key=get_valid_secret(),
        )

        assert settings.encryption_master_key == get_valid_secret()

    def test_production_with_log_json_true_succeeds(self) -> None:
        """Production with log_json=True should succeed."""
        settings = Settings(
            app_env="production",
            web_base_url="https://metis.example.com",
            log_json=True,
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            redis_url="redis://localhost:6379/0",
            encryption_master_key=get_valid_secret(),
        )

        assert settings.app_env == "production"
        assert settings.log_json is True


class TestCorsOriginsParsing:
    """Tests for CORS_ORIGINS parsing from environment variables."""

    def test_cors_origins_default_is_list(self) -> None:
        """Default cors_origins should return a list with localhost:3000."""
        settings = Settings(
            database_url="postgresql://test:5432/db",
            redis_url="redis://localhost",
            encryption_master_key=get_valid_secret(),
        )
        assert settings.get_cors_origins() == ["http://localhost:3000"]

    def test_cors_origins_single_origin_from_env(self) -> None:
        """Single origin string from env should be parsed as a list."""
        with patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgresql://test:5432/db",
                "REDIS_URL": "redis://localhost",
                "ENCRYPTION_MASTER_KEY": get_valid_secret(),
                "CORS_ORIGINS": "http://localhost:3000",
            },
        ):
            get_settings.cache_clear()
            settings = get_settings()
            assert settings.get_cors_origins() == ["http://localhost:3000"]

    def test_cors_origins_comma_separated_from_env(self) -> None:
        """Comma-separated origins should be parsed as a list."""
        with patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgresql://test:5432/db",
                "REDIS_URL": "redis://localhost",
                "ENCRYPTION_MASTER_KEY": get_valid_secret(),
                "CORS_ORIGINS": "http://localhost:3000,http://localhost:8000",
            },
        ):
            get_settings.cache_clear()
            settings = get_settings()
            assert settings.get_cors_origins() == [
                "http://localhost:3000",
                "http://localhost:8000",
            ]

    def test_cors_origins_stored_as_string(self) -> None:
        """cors_origins should be stored as a string (not a list) to avoid env parsing issues."""
        settings = Settings(
            database_url="postgresql://test:5432/db",
            redis_url="redis://localhost",
            encryption_master_key=get_valid_secret(),
        )
        assert isinstance(settings.cors_origins, str)
        assert settings.cors_origins == "http://localhost:3000"


class TestSecretsRedaction:
    """Tests for secret value redaction."""

    def test_secrets_are_redacted_in_repr(self) -> None:
        """Secrets should be redacted in repr() output."""
        secret = get_valid_secret()
        settings = Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            redis_url="redis://localhost:6379/0",
            encryption_master_key=secret,
        )

        repr_str = repr(settings)
        # Secrets should be redacted (not show the actual secret value)
        assert secret not in repr_str
        # The field name should be present
        assert "encryption_master_key" in repr_str


class TestSettingsCaching:
    """Tests for Settings caching behavior."""

    def test_get_settings_caches_result(self) -> None:
        """get_settings() should cache results."""
        # This test verifies the cache works by calling twice
        # Note: get_settings() reads from env, so we test with env vars
        with patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgresql+asyncpg://test:test@localhost:5432/test",
                "REDIS_URL": "redis://localhost:6379/0",
                "ENCRYPTION_MASTER_KEY": get_valid_secret(),
            },
        ):
            get_settings.cache_clear()
            settings1 = get_settings()
            settings2 = get_settings()

            assert settings1 is settings2

    def test_cache_can_be_cleared(self) -> None:
        """Settings cache can be cleared for testing."""
        with patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgresql+asyncpg://test:test@localhost:5432/test",
                "REDIS_URL": "redis://localhost:6379/0",
                "ENCRYPTION_MASTER_KEY": get_valid_secret(),
            },
        ):
            get_settings.cache_clear()
            _ = get_settings()
            get_settings.cache_clear()  # Should not raise

    def test_clear_cache_returns_new_instance(self) -> None:
        """Clearing cache should allow returning a new instance."""
        with patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgresql+asyncpg://test:test@localhost:5432/test",
                "REDIS_URL": "redis://localhost:6379/0",
                "ENCRYPTION_MASTER_KEY": get_valid_secret(),
            },
        ):
            get_settings.cache_clear()
            settings1 = get_settings()
            get_settings.cache_clear()
            settings2 = get_settings()

            # After clearing cache, get_settings() should return a new instance
            # But with lru_cache, it will be the same object again
            assert settings1 != settings2 or id(settings1) != id(settings2)


class TestEnvExampleMatchesFields:
    """Tests verifying .env.example keys match Settings fields."""

    def test_env_example_keys_match_settings_fields(self) -> None:
        """Assert .env.example keys equal the Settings fields with validation aliases."""
        # Parse .env.example
        env_example_path = Path(__file__).parent.parent.parent.parent / ".env.example"
        assert env_example_path.exists(), ".env.example file not found"

        env_keys = set()
        with open(env_example_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key = line.split("=")[0]
                    env_keys.add(key.lower())

        # Map env keys to field names (only for fields with validation aliases)
        field_env_mapping: dict[str, str] = {}
        for field_name, field_info in Settings.model_fields.items():
            if field_info.validation_alias:
                alias = field_info.validation_alias
                if isinstance(alias, str):
                    field_env_mapping[alias.lower()] = field_name
                # Note: handling AliasPath/AliasChoices is complex, skip for now

        # Check all fields with validation aliases have corresponding .env keys
        missing_from_env_example = []
        for env_key in field_env_mapping:
            if env_key not in env_keys:
                missing_from_env_example.append(env_key)

        assert not missing_from_env_example, (
            f"Fields missing from .env.example: {missing_from_env_example}"
        )

    def test_all_non_optional_fields_in_env_example(self) -> None:
        """All required (non-optional) fields should be in .env.example."""
        env_example_path = Path(__file__).parent.parent.parent.parent / ".env.example"
        assert env_example_path.exists()

        with open(env_example_path) as f:
            env_content = f.read()

        # Check that required fields are present (not empty comments)
        required_fields = [
            "DATABASE_URL",
            "REDIS_URL",
            "ENCRYPTION_MASTER_KEY",
        ]

        for field in required_fields:
            assert field in env_content, f"{field} missing from .env.example"


class TestSettingsFromEnvFile:
    """Tests for Settings loading from .env file."""

    def test_settings_loadable_from_env_file(self, tmp_path: Path) -> None:
        """Settings can be loaded from a .env file.

        pydantic-settings precedence is env vars > .env file > defaults, so the
        relevant env vars must be cleared for the file to be the source.
        """
        env_file = tmp_path / ".env"
        env_file.write_text(
            "DATABASE_URL=postgresql://from-dotenv:5432/db\n"
            "REDIS_URL=redis://from-dotenv\n"
            f"ENCRYPTION_MASTER_KEY={get_valid_secret()}\n"
        )

        # Clear env vars so the .env file is the source of truth.
        # pydantic-settings uses _env_file as a private argument.
        keys = ["DATABASE_URL", "REDIS_URL"]
        saved = {k: os.environ.pop(k, None) for k in keys}
        try:
            settings = Settings(_env_file=str(env_file))  # type: ignore[call-arg, unused-ignore]
            assert settings.database_url == "postgresql://from-dotenv:5432/db"
            assert settings.redis_url == "redis://from-dotenv"
        finally:
            for k, v in saved.items():
                if v is not None:
                    os.environ[k] = v

    def test_env_vars_override_env_file(self, tmp_path: Path) -> None:
        """Environment variables should override .env file values."""
        env_file = tmp_path / ".env"
        env_file.write_text("DATABASE_URL=postgresql://from-dotenv:5432/db\n")

        with patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgresql://from-env:5432/db",
                "REDIS_URL": "redis://localhost:6379/0",
                "ENCRYPTION_MASTER_KEY": get_valid_secret(),
            },
        ):
            get_settings.cache_clear()
            settings = get_settings()

            # Env var should override .env
            assert settings.database_url == "postgresql://from-env:5432/db"


class TestValidationAlias:
    """Tests for validation alias behavior."""

    def test_validation_aliases_case_insensitive(self) -> None:
        """Validation aliases should work regardless of case when case_sensitive=False."""
        settings = Settings(
            database_url="postgresql://test:5432/db",
            redis_url="redis://localhost",
            encryption_master_key=get_valid_secret(),
        )

        assert settings.database_url == "postgresql://test:5432/db"

    def test_validation_alias_uppercase(self) -> None:
        """Uppercase validation aliases should work via environment."""
        with patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgresql://test:5432/db",
                "REDIS_URL": "redis://localhost",
                "ENCRYPTION_MASTER_KEY": get_valid_secret(),
            },
        ):
            get_settings.cache_clear()
            settings = get_settings()

            assert settings.database_url == "postgresql://test:5432/db"


class TestSessionSettings:
    """Session cookie settings: defaults, bounds and the derived ``cookie_secure``."""

    @staticmethod
    def _settings(**overrides: object) -> Settings:
        base: dict[str, object] = {
            "database_url": "postgresql://test:5432/db",
            "redis_url": "redis://localhost",
            "encryption_master_key": get_valid_secret(),
        }
        return Settings(**{**base, **overrides})  # type: ignore[arg-type]

    def test_session_defaults(self) -> None:
        settings = self._settings()

        assert settings.session_cookie_name == "metis_session"
        assert settings.session_ttl_days == 30
        assert settings.session_idle_days == 7
        assert settings.cookie_domain is None
        assert settings.web_base_url == "http://localhost:3000"

    def test_idle_window_longer_than_lifetime_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="session_idle_days"):
            self._settings(session_ttl_days=5, session_idle_days=6)

    def test_non_positive_session_days_are_rejected(self) -> None:
        with pytest.raises(ValidationError):
            self._settings(session_ttl_days=0)

    @pytest.mark.parametrize(
        ("app_env", "override", "expected"),
        [
            ("development", None, False),
            ("staging", None, True),
            ("development", True, True),
            ("staging", False, False),
        ],
    )
    def test_cookie_secure_defaults_to_not_development(
        self, app_env: str, override: bool | None, expected: bool
    ) -> None:
        settings = self._settings(app_env=app_env, cookie_secure=override)

        assert settings.secure_cookies is expected

    def test_blank_cookie_domain_means_unset(self) -> None:
        assert self._settings(cookie_domain="  ").cookie_domain is None

    def test_wildcard_cors_origin_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="explicit origins"):
            self._settings(cors_origins="http://localhost:3000, *")


class TestGoogleSettings:
    @staticmethod
    def _settings(**overrides: object) -> Settings:
        base: dict[str, object] = {
            "database_url": "postgresql://test:5432/db",
            "redis_url": "redis://localhost",
            "encryption_master_key": get_valid_secret(),
            "log_json": True,
            "web_base_url": "https://metis.example.com",
        }
        return Settings(**{**base, **overrides})  # type: ignore[arg-type]

    @pytest.mark.parametrize("missing", ["google_client_id", "google_client_secret"])
    def test_google_settings_are_required_outside_development(self, missing: str) -> None:
        with pytest.raises(ValidationError, match=missing):
            self._settings(app_env="staging", **{missing: ""})

    def test_google_settings_are_optional_in_development(self) -> None:
        settings = self._settings(
            app_env="development",
            google_client_id="",
            google_client_secret="",
            google_redirect_uri="",
        )

        assert settings.google_configured is False

    def test_google_is_configured_when_id_secret_and_redirect_are_set(self) -> None:
        settings = self._settings(
            app_env="production",
            google_client_id="id.apps.googleusercontent.com",
            google_client_secret="shh-google",
            google_redirect_uri="https://api.metis.app/v1/auth/google/callback",
        )

        assert settings.google_configured is True

    def test_google_client_secret_is_redacted(self) -> None:
        settings = self._settings(google_client_secret="shh-google")

        assert "shh-google" not in repr(settings)
        assert "shh-google" not in str(settings.model_dump())
        assert settings.google_client_secret is not None
        assert settings.google_client_secret.get_secret_value() == "shh-google"

    def test_google_callback_is_derived_from_the_web_base_url(self) -> None:
        settings = self._settings(web_base_url="https://metis.example.com/", google_redirect_uri="")

        assert settings.google_callback_url == "https://metis.example.com/v1/auth/google/callback"

    def test_an_explicit_google_redirect_uri_wins(self) -> None:
        settings = self._settings(google_redirect_uri="https://api.metis.app/cb")

        assert settings.google_callback_url == "https://api.metis.app/cb"

    def test_public_base_url_is_an_alias_of_web_base_url(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("WEB_BASE_URL", raising=False)
        monkeypatch.setenv("PUBLIC_BASE_URL", "https://metis.example.com")

        settings = Settings(_env_file=None)  # type: ignore[call-arg]

        assert settings.web_base_url == "https://metis.example.com"

    @pytest.mark.parametrize("url", ["http://localhost:3000", "http://127.0.0.1:3000"])
    def test_a_local_web_base_url_is_rejected_outside_development(self, url: str) -> None:
        with pytest.raises(ValidationError, match="web_base_url"):
            self._settings(app_env="staging", web_base_url=url)

    def test_a_local_web_base_url_is_allowed_in_development(self) -> None:
        settings = self._settings(app_env="development", web_base_url="http://localhost:3000")

        assert settings.web_base_url == "http://localhost:3000"


class TestLlmPrices:
    """``LLM_PRICES`` is optional JSON of per-model prices."""

    def test_no_prices_by_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("LLM_PRICES", raising=False)

        assert Settings(_env_file=None).llm_prices == {}  # type: ignore[call-arg]

    def test_prices_are_read_from_json(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(
            "LLM_PRICES",
            '{"m": {"input_per_million_usd": "0.15", "output_per_million_usd": "0.60"}}',
        )

        prices = Settings(_env_file=None).llm_prices  # type: ignore[call-arg]

        assert str(prices["m"].output_per_million_usd) == "0.60"

    def test_a_negative_price_fails_at_startup(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(
            "LLM_PRICES", '{"m": {"input_per_million_usd": -1, "output_per_million_usd": 1}}'
        )

        with pytest.raises(ValidationError):
            Settings(_env_file=None)  # type: ignore[call-arg]
