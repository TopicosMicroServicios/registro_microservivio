from celery import Celery
from app.core.config import settings

# Crear instancia de Celery
celery_app = Celery(
    "inscription_worker",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=["app.tasks"]
)

# Configuración de Celery
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    
    # Configuración de colas
    task_routes={
        "app.tasks.create_inscription_task": {"queue": "inscripciones"},
        "app.tasks.bulk_create_inscriptions_task": {"queue": "inscripciones_bulk"},
    },
    
    # Configuración de workers
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    worker_max_tasks_per_child=1000,
    
    # Configuración de resultados
    result_expires=3600,  # 1 hora
    task_track_started=True,
    task_ignore_result=False,
    
    # Configuración de retry
    task_default_retry_delay=60,
    task_max_retries=3,
)

# Configuración de colas
celery_app.conf.task_default_queue = settings.DEFAULT_QUEUE_NAME