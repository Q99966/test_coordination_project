from dataclasses import dataclass
import os


@dataclass
class Settings:
    db_host: str = os.getenv("DB_HOST", "127.0.0.1")
    db_port: int = int(os.getenv("DB_PORT", "5432"))
    db_name: str = os.getenv("DB_NAME", "ai_collaboration_test")
    db_user: str = os.getenv("DB_USER", "ai_collaboration")
    db_password: str = os.getenv("DB_PASSWORD", "123456")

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
    print("DSN =", settings.dsn.replace(settings.db_password, "******") if settings.db_password else settings.dsn)