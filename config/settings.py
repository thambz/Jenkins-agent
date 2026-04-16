"""
config/settings.py
"""
from __future__ import annotations
from typing import List, Optional
from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Jenkins
    jenkins_url: str = Field(..., env="JENKINS_URL")
    jenkins_user: str = Field(..., env="JENKINS_USER")
    jenkins_api_token: str = Field(..., env="JENKINS_API_TOKEN")
    jenkins_crumb_enabled: bool = Field(True, env="JENKINS_CRUMB_ENABLED")

    # Google Chat
    gchat_bot_name: str = Field("JenkinsBot", env="GCHAT_BOT_NAME")
    gchat_service_account_file: str = Field("service-account.json", env="GCHAT_SERVICE_ACCOUNT_FILE")
    gchat_allowed_spaces: Optional[str] = Field(default="", env="GCHAT_ALLOWED_SPACES")
    gchat_allowed_users: Optional[str] = Field(default="", env="GCHAT_ALLOWED_USERS")

    # Groq
    groq_api_key: str = Field(..., env="GROQ_API_KEY")
    groq_model: str = Field("openai/gpt-oss-120b", env="GROQ_MODEL")

    # Redis
    redis_url: str = Field("redis://redis:6379/0", env="REDIS_URL")
    redis_ttl_seconds: int = Field(3600, env="REDIS_TTL_SECONDS")

    # App
    app_host: str = Field("0.0.0.0", env="APP_HOST")
    app_port: int = Field(3000, env="APP_PORT")
    log_level: str = Field("INFO", env="LOG_LEVEL")
    environment: str = Field("production", env="ENVIRONMENT")

    # Security
    max_log_lines: int = Field(500, env="MAX_LOG_LINES")
    job_timeout_seconds: int = Field(3600, env="JOB_TIMEOUT_SECONDS")

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

    @staticmethod
    def _parse_csv(value: Optional[str]) -> List[str]:
        if not value:
            return []
        value = value.split("#")[0]
        return [i.strip() for i in value.split(",") if i.strip()]

    def get_allowed_spaces(self) -> List[str]:
        return self._parse_csv(self.gchat_allowed_spaces)

    def get_allowed_users(self) -> List[str]:
        return self._parse_csv(self.gchat_allowed_users)

    @property
    def jenkins_base_url(self) -> str:
        return self.jenkins_url.rstrip("/")


settings = Settings()
