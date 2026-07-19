from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/pce"
    raw_ref_root: Path | None = None

    # step-5 写入端点（WRITE_CONTRACT v0）
    write_token: SecretStr | None = Field(None, validation_alias="PCE_WRITE_TOKEN")
    write_bind_host: str = Field("127.0.0.1", validation_alias="PCE_WRITE_BIND_HOST")
    write_endpoints_enabled: bool = Field(True, validation_alias="PCE_WRITE_ENDPOINTS_ENABLED")
    write_max_body_bytes: int = Field(16 * 1024 * 1024, validation_alias="PCE_WRITE_MAX_BODY_BYTES")


settings = Settings()
