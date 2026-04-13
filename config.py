from dataclasses import dataclass
import os


def env_or_default(key: str, default: str) -> str:
    value = os.getenv(key)
    if value is None or value == "":
        return default
    return value.strip()


@dataclass
class Settings:
    db_host: str = env_or_default("DB_HOST", "127.0.0.1")
    db_port: int = int(env_or_default("DB_PORT", "5432"))
    # Use neutral defaults so the repo is safe to publish without local credentials.
    db_name: str = env_or_default("DB_NAME", "coordination")
    db_user: str = env_or_default("DB_USER", "postgres")
    db_password: str = env_or_default("DB_PASSWORD", "change_me")

    @property
    def dsn(self) -> str:
        return (
            f"host={self.db_host} "
            f"port={self.db_port} "
            f"dbname={self.db_name} "
            f"user={self.db_user} "
            f"password={self.db_password}"
        )


settings = Settings()


if __name__ == "__main__":
    print("DB_USER =", repr(settings.db_user))
    print("DB_PASSWORD =", repr(settings.db_password))
    print(
        "DSN =",
        settings.dsn.replace(settings.db_password, "******")
        if settings.db_password
        else settings.dsn,
    )
