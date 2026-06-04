from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "sqlite:///./data/store_intelligence.db"
    log_level: str = "INFO"
    pos_csv_path: str = "data/pos_transactions.csv"
    pos_csv_fallback: str = "data/POS - sample transactions.csv"
    pos_store_map: dict = {"ST1008": "STORE_BLR_002"}
    store_layout_path: str = "data/store_layout.json"

    model_config = {"env_file": ".env"}


settings = Settings()
