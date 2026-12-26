from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    fast_model: str = "gpt-4o-mini"
    admin_agent_model: str = "gpt-4o"
    embedding_model: str = "text-embedding-3-small"
    local_embeddings: bool = False

    admin_username: str = "admin"
    admin_password_hash: str = ""
    jwt_secret: str = "dev-secret-change-me"
    jwt_expire_minutes: int = 480

    trusted_ips: str = "127.0.0.1"
    lockout_max_attempts: int = 5
    lockout_window_minutes: int = 30

    database_url: str = "sqlite:///./data/alkhidmat.db"
    kb_dir: str = "./data/kb"
    centers_file: str = "./data/kb/centers.json"
    faq_file: str = "./data/faqs.csv"
    faq_similarity_threshold: float = 0.90
    data_dir: str = "./data"
    allowed_origins: str = "*"

    # Advanced RAG
    use_reranker: bool = False  # disabled by default to avoid slow first calls
    reranker_model: str = "BAAI/bge-reranker-base"
    retrieval_k: int = 6
    final_top_n: int = 3

    @property
    def kb_path(self) -> Path:
        p = Path(self.kb_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def trusted_ip_set(self) -> set[str]:
        return {ip.strip() for ip in self.trusted_ips.split(",") if ip.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
