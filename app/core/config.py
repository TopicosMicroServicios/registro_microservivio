import os
from pydantic_settings import BaseSettings
from typing import Optional

class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = "postgresql://micro_servicio_user:2pOkx1DKmKgtmKYUHLwvOGnn6Ud9S042@dpg-d3jhb4mr433s739aj44g-a.oregon-postgres.render.com/inscripcion"
    
    # FastAPI
    APP_NAME: str = "Inscription Microservice"
    VERSION: str = "1.0.0"
    DEBUG: bool = True
    
    # CORS
    ALLOWED_ORIGINS: list = ["*"]
    
    # JWT
    SECRET_KEY: str = "your-secret-key-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    
    # Celery/Redis
    REDIS_URL: str = "redis://redis:6379/0"
    CELERY_BROKER_URL: str = "redis://redis:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://redis:6379/0"
    
    # Queue Management
    MAX_WORKERS: int = 4
    DEFAULT_QUEUE_NAME: str = "inscripciones"
    
    class Config:
        env_file = ".env"

settings = Settings()