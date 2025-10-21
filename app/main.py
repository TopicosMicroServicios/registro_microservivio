from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy.exc import SQLAlchemyError
from contextlib import asynccontextmanager
import logging

from app.core.config import settings
from app.core.database import engine, Base
from app.core.logging import configure_uvicorn_logging, logger as app_logger
from app.routers import inscripciones, periodos, queue, historial
from app.exceptions import InscripcionBaseException
from app.exception_handlers import (
    inscripcion_exception_handler,
    validation_exception_handler,
    sqlalchemy_exception_handler,
    http_exception_handler,
    general_exception_handler
)

# Configure uvicorn and application logging to stdout
configure_uvicorn_logging()
logger = app_logger

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manejo del ciclo de vida de la aplicación"""
    logger.info("Iniciando microservicio de inscripciones...")
    
    try:
        # Crear tablas si no existen (en producción usar Alembic)
        async with engine.begin() as conn:
            # await conn.run_sync(Base.metadata.create_all)
            logger.info("Base de datos configurada correctamente")
    except Exception as e:
        logger.error(f"Error configurando base de datos: {e}")
    
    yield
    
    logger.info("Cerrando microservicio de inscripciones...")
    await engine.dispose()

# Crear aplicación FastAPI
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.VERSION,
    description="Microservicio asíncrono para la gestión de inscripciones académicas",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

# ===== REGISTRAR MANEJADORES DE EXCEPCIONES =====

# Excepciones personalizadas del sistema
app.add_exception_handler(InscripcionBaseException, inscripcion_exception_handler)

# Errores de validación de Pydantic/FastAPI
app.add_exception_handler(RequestValidationError, validation_exception_handler)

# Errores de base de datos
app.add_exception_handler(SQLAlchemyError, sqlalchemy_exception_handler)

# Errores HTTP estándar
app.add_exception_handler(StarletteHTTPException, http_exception_handler)

# Manejador general para excepciones no capturadas
app.add_exception_handler(Exception, general_exception_handler)

# Configurar CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Incluir routers
app.include_router(inscripciones.router, prefix="/api/v1")
app.include_router(periodos.router, prefix="/api/v1")
app.include_router(queue.router, prefix="/api/v1")
app.include_router(historial.router)

@app.get("/")
async def root():
    """Endpoint raíz del microservicio"""
    return {
        "message": "Microservicio de Inscripciones",
        "version": settings.VERSION,
        "status": "running"
    }

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    try:
        # Verificar conexión a base de datos
        async with engine.begin() as conn:
            await conn.exec_driver_sql("SELECT 1")
        
        return {
            "status": "healthy",
            "database": "connected",
            "version": settings.VERSION
        }
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        raise HTTPException(status_code=503, detail="Service unavailable")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.DEBUG
    )