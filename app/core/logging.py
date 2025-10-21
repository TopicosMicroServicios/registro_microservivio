import logging
import sys
from logging import Logger
from app.core.config import settings


# Central logger for the application
def get_logger(name: str) -> Logger:
    logger = logging.getLogger(name)
    # Avoid adding handlers multiple times in interactive/reload environments
    if not logger.handlers:
        level = getattr(settings, 'LOG_LEVEL', 'INFO').upper()
        logger.setLevel(logging.getLevelName(level))

        # StreamHandler to stdout so Docker captures logs
        handler = logging.StreamHandler(stream=sys.stdout)
        fmt = '%(asctime)s %(levelname)s [%(name)s] %(message)s'
        formatter = logging.Formatter(fmt)
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.propagate = False
    return logger


# Helper to configure uvicorn loggers to use our formatter/level so they appear in the same stream
def configure_uvicorn_logging():
    uvicorn_loggers = ('uvicorn', 'uvicorn.access', 'uvicorn.error')
    for name in uvicorn_loggers:
        uv_logger = logging.getLogger(name)
        # Remove existing handlers and attach a StreamHandler to stdout
        if uv_logger.handlers:
            uv_logger.handlers.clear()
        handler = logging.StreamHandler(stream=sys.stdout)
        fmt = '%(asctime)s %(levelname)s [%(name)s] %(message)s'
        handler.setFormatter(logging.Formatter(fmt))
        level = getattr(settings, 'LOG_LEVEL', 'INFO').upper()
        uv_logger.setLevel(logging.getLevelName(level))
        uv_logger.addHandler(handler)
        uv_logger.propagate = False


# default app logger
logger = get_logger('app')
