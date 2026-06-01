from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "sqlite:///./data/store_intelligence.db"
    log_level: str = "INFO"
    pos_csv_path: str = "data/pos_transactions.csv"
    store_layout_path: str = "data/store_layout.json"

    model_config = {"env_file": ".env"}


settings = Settings()
