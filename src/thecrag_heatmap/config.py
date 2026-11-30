import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    db_path: Path
    api_key: str = field(repr=False)

    @classmethod
    def load(cls):
        load_dotenv(Path.cwd() / ".env")
        return cls(
            Path(os.getenv("THECRAG_DB_PATH") or "data/thecrag.duckdb"),
            os.getenv("THECRAG_API_KEY", "").strip(),
        )
