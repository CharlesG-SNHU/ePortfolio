"""
Connection settings for the Grazioso Salvare database layer.

Credentials are read from environment variables so they never live in source
control. A local .env file is supported for development and is listed in
.gitignore.
"""
import os
from dataclasses import dataclass
from urllib.parse import quote_plus


class ConfigError(Exception):
    """Raised when required connection settings are missing."""


@dataclass(frozen=True)
class Settings:
    uri: str
    database: str
    collection: str
    timeout_ms: int

    def __repr__(self):
        # Keep the password out of logs and tracebacks.
        return (f"Settings(database={self.database!r}, collection={self.collection!r}, "
                f"timeout_ms={self.timeout_ms})")


def load_env_file(path=".env"):
    """Load KEY=VALUE lines from a .env file without overriding real environment variables."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_settings(env=None):
    """Build connection settings from the environment.

    AAC_MONGO_URI wins if it is set. Otherwise the URI is assembled from
    AAC_DB_USER and AAC_DB_PASSWORD plus optional host, port, and auth source.
    """
    env = os.environ if env is None else env
    database = env.get("AAC_DB_NAME", "aac")
    collection = env.get("AAC_COLLECTION", "animals")
    timeout_ms = int(env.get("AAC_TIMEOUT_MS", "5000"))

    uri = env.get("AAC_MONGO_URI")
    if not uri:
        user = env.get("AAC_DB_USER")
        password = env.get("AAC_DB_PASSWORD")
        if not user or not password:
            raise ConfigError("Set AAC_DB_USER and AAC_DB_PASSWORD (or AAC_MONGO_URI) "
                              "in the environment or in a .env file.")
        host = env.get("AAC_DB_HOST", "localhost")
        port = int(env.get("AAC_DB_PORT", "27017"))
        auth_source = env.get("AAC_AUTH_SOURCE", database)
        uri = (f"mongodb://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/"
               f"?authSource={quote_plus(auth_source)}")

    return Settings(uri=uri, database=database, collection=collection, timeout_ms=timeout_ms)
