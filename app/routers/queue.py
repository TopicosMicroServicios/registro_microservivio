from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
import redis
import json
import uuid
from datetime import datetime
from celery import current_app
from celery.result import AsyncResult

from app.core.database import get_db
from app.core.config import settings
from app.core.celery_app import celery_app
from app.schemas import InscripcionCreate
from app.tasks import (
    create_inscription_task,
    bulk_create_inscriptions_task,
    health_check_task,
    create_single_group_inscription_task,
)

router = APIRouter(prefix="/queue", tags=["Queue Management"])

# Conexión a Redis para información adicional
redis_client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)


# Esquemas para el sistema de colas
class TaskResponse(BaseModel):
    task_id: str
    status: str
    message: str
    progress: Optional[int] = None
    data: Optional[Dict[str, Any]] = None


class MultipleTasksResponse(BaseModel):
    main_task_id: str
    group_tasks: List[Dict[str, str]]  # [{"grupo": "G1MAT207", "task_id": "xxx"}]
    status: str
    message: str


class TaskStatusResponse(BaseModel):
    task_id: str
    status: str
    current: Optional[int] = None
    total: Optional[int] = None
    meta: Optional[Dict[str, Any]] = None
    result: Optional[Dict[str, Any]] = None


class QueueStatsResponse(BaseModel):
    active_tasks: int
    pending_tasks: int
    completed_tasks: int
    failed_tasks: int
    workers_online: int


class WorkerControlRequest(BaseModel):
    action: str  # "start", "stop", "restart"
    worker_name: Optional[str] = None


@router.post(
    "/inscripciones/async",
    response_model=TaskResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Crear inscripción asíncrona",
    description="Encola una tarea para crear una inscripción y retorna el task_id para monitoreo",
)
async def create_inscription_async(
    inscription_data: InscripcionCreate, db: AsyncSession = Depends(get_db)
):
    """Crear inscripción de forma asíncrona usando Celery"""
    try:
        # Convertir a dict para Celery
        data = {
            "registro_academico": inscription_data.registro_academico,
            "codigo_periodo": inscription_data.codigo_periodo,
            "grupos": inscription_data.grupos,
        }

        # Encolar la tarea
        task = create_inscription_task.delay(data)

        return TaskResponse(
            task_id=task.id,
            status="QUEUED",
            message="Inscripción encolada para procesamiento asíncrono",
        )

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al encolar tarea: {str(e)}",
        )


@router.post(
    "/inscripciones/async-by-groups",
    response_model=MultipleTasksResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Crear inscripción con task_id por grupo",
    description="Encola una tarea por cada grupo para mejor granularidad de monitoreo",
)
async def create_inscription_async_by_groups(
    inscription_data: InscripcionCreate, db: AsyncSession = Depends(get_db)
):
    """Crear inscripción con una tarea por grupo para mejor monitoreo individual"""
    try:
        # Generar código de inscripción principal
        main_codigo_inscripcion = (
            f"I{datetime.now().strftime('%y%m%d')}{str(uuid.uuid4())[:3].upper()}"
        )

        # Datos base para todas las tareas
        base_data = {
            "registro_academico": inscription_data.registro_academico,
            "codigo_periodo": inscription_data.codigo_periodo,
            "codigo_inscripcion": main_codigo_inscripcion,
        }

        # Crear una tarea por cada grupo
        group_tasks = []
        for grupo in inscription_data.grupos:
            task = create_single_group_inscription_task.delay(base_data, grupo)
            group_tasks.append({"grupo": grupo, "task_id": task.id})

        return MultipleTasksResponse(
            main_task_id=main_codigo_inscripcion,
            group_tasks=group_tasks,
            status="QUEUED",
            message=f"Inscripción encolada con {len(group_tasks)} tareas (una por grupo)",
        )

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al encolar tareas: {str(e)}",
        )


@router.post(
    "/inscripciones/bulk-async",
    response_model=TaskResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Crear múltiples inscripciones asíncronas",
    description="Encola una tarea para crear múltiples inscripciones en lote",
)
async def create_bulk_inscriptions_async(
    inscriptions_data: List[InscripcionCreate], db: AsyncSession = Depends(get_db)
):
    """Crear múltiples inscripciones de forma asíncrona"""
    try:
        # Convertir a lista de dicts
        data = []
        for inscription in inscriptions_data:
            data.append(
                {
                    "registro_academico": inscription.registro_academico,
                    "codigo_periodo": inscription.codigo_periodo,
                    "grupos": inscription.grupos,
                }
            )

        # Encolar la tarea de procesamiento en lote
        task = bulk_create_inscriptions_task.delay(data)

        return TaskResponse(
            task_id=task.id,
            status="QUEUED",
            message=f"Procesamiento en lote de {len(data)} inscripciones encolado",
        )

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al encolar tarea en lote: {str(e)}",
        )


@router.get(
    "/tasks/{task_id}/status",
    response_model=TaskStatusResponse,
    summary="Consultar estado de tarea",
    description="Obtiene el estado actual de una tarea específica",
)
async def get_task_status(task_id: str):
    """Obtener el estado de una tarea específica"""
    try:
        task_result = AsyncResult(task_id, app=celery_app)

        response = TaskStatusResponse(
            task_id=task_id, status=task_result.status, meta=None
        )

        # Manejo seguro del estado de la tarea
        try:
            if task_result.successful():
                response.result = task_result.result
            elif task_result.failed():
                # Manejo defensivo de la información de error
                error_info = task_result.info
                if isinstance(error_info, dict):
                    response.meta = error_info
                elif error_info is not None:
                    response.meta = {
                        "error_type": type(error_info).__name__,
                        "error_message": str(error_info),
                    }
                else:
                    response.meta = {
                        "error_type": "UnknownError",
                        "error_message": "Task failed with no error information",
                    }
            elif isinstance(task_result.info, dict):
                response.meta = task_result.info
            else:
                # Para estados PENDING, STARTED, etc.
                response.meta = {"message": f"Task is in {task_result.status} state"}
        except Exception as info_error:
            # Si hay error accediendo a la info de la tarea
            response.meta = {
                "error_type": "TaskInfoError",
                "error_message": f"Error accessing task info: {str(info_error)}",
            }

        return response

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al consultar estado de tarea: {type(e).__name__}: {str(e)}",
        )


@router.post(
    "/tasks/status/multiple",
    response_model=List[TaskStatusResponse],
    summary="Consultar estado de múltiples tareas",
    description="Obtiene el estado de múltiples tareas de una vez",
)
async def get_multiple_tasks_status(task_ids: List[str]):
    """Obtener el estado de múltiples tareas"""
    try:
        results = []
        for task_id in task_ids:
            try:
                task_result = AsyncResult(task_id, app=celery_app)

                response = TaskStatusResponse(
                    task_id=task_id, status=task_result.status, meta=None
                )

                # Manejo seguro de la información de la tarea
                try:
                    if task_result.failed():
                        exc = task_result.info
                        response.meta = {
                            "error_type": type(exc).__name__ if exc else None,
                            "error_message": str(exc),
                        }
                    elif isinstance(task_result.info, dict):
                        response.meta = task_result.info
                    else:
                        response.meta = {
                            "message": f"Task is in {task_result.status} state"
                        }
                except Exception:
                    response.meta = {
                        "error_type": "TaskInfoError",
                        "error_message": "Error accessing task info",
                    }

                # Si la tarea fue exitosa, incluir resultado
                if task_result.successful():
                    response.result = task_result.result

                results.append(response)

            except Exception as task_error:
                # Si hay error con una tarea específica, incluir el error
                results.append(
                    TaskStatusResponse(
                        task_id=task_id,
                        status="ERROR",
                        meta={
                            "error_type": type(task_error).__name__,
                            "error_message": f"Error accessing task: {str(task_error)}",
                        },
                    )
                )

        return results

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al consultar estados: {type(e).__name__}: {str(e)}",
        )


@router.delete(
    "/tasks/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Cancelar tarea",
    description="Cancela una tarea pendiente o en progreso",
)
async def cancel_task(task_id: str):
    """Cancelar una tarea específica"""
    try:
        celery_app.control.revoke(task_id, terminate=True)
        return {"message": f"Tarea {task_id} cancelada"}

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al cancelar tarea: {str(e)}",
        )


@router.get(
    "/stats",
    response_model=QueueStatsResponse,
    summary="Estadísticas de colas",
    description="Obtiene estadísticas generales del sistema de colas",
)
async def get_queue_stats():
    """Obtener estadísticas del sistema de colas"""
    try:
        # Obtener estadísticas de Celery
        inspect = celery_app.control.inspect()

        # Tareas activas
        active_tasks = inspect.active()
        active_count = sum(len(tasks) for tasks in (active_tasks or {}).values())

        # Tareas pendientes (scheduled + reserved)
        scheduled_tasks = inspect.scheduled()
        reserved_tasks = inspect.reserved()

        scheduled_count = sum(len(tasks) for tasks in (scheduled_tasks or {}).values())
        reserved_count = sum(len(tasks) for tasks in (reserved_tasks or {}).values())
        pending_count = scheduled_count + reserved_count

        # Workers online
        stats = inspect.stats()
        workers_online = len(stats or {})

        # Estadísticas adicionales desde Redis
        try:
            completed_tasks = int(redis_client.get("completed_tasks") or 0)
            failed_tasks = int(redis_client.get("failed_tasks") or 0)
        except:
            completed_tasks = 0
            failed_tasks = 0

        return QueueStatsResponse(
            active_tasks=active_count,
            pending_tasks=pending_count,
            completed_tasks=completed_tasks,
            failed_tasks=failed_tasks,
            workers_online=workers_online,
        )

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al obtener estadísticas: {str(e)}",
        )


@router.get(
    "/workers",
    summary="Listar workers",
    description="Obtiene información de todos los workers activos",
)
async def get_workers():
    """Obtener información de workers"""
    try:
        inspect = celery_app.control.inspect()

        # Información de workers
        stats = inspect.stats() or {}
        active = inspect.active() or {}

        workers_info = []
        for worker_name, worker_stats in stats.items():
            workers_info.append(
                {
                    "name": worker_name,
                    "status": "online",
                    "active_tasks": len(active.get(worker_name, [])),
                    "processed_tasks": worker_stats.get("total", {}).get(
                        "tasks.inscription_worker.create_inscription_task", 0
                    ),
                    "load_avg": worker_stats.get("rusage", {}).get("utime", 0),
                    "pool": worker_stats.get("pool", {}),
                }
            )

        return {"workers": workers_info}

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al obtener información de workers: {str(e)}",
        )


@router.post(
    "/workers/control",
    summary="Controlar workers",
    description="Permite iniciar, detener o reiniciar workers",
)
async def control_workers(control_request: WorkerControlRequest):
    """Controlar workers (iniciar, detener, reiniciar)"""
    try:
        action = control_request.action.lower()
        worker_name = control_request.worker_name

        if action == "stop":
            if worker_name:
                celery_app.control.shutdown([worker_name])
                message = f"Worker {worker_name} detenido"
            else:
                celery_app.control.shutdown()
                message = "Todos los workers detenidos"

        elif action == "restart":
            # Restart individual workers is complex, usually done at system level
            message = "Reinicio de workers debe hacerse a nivel de sistema"

        elif action == "ping":
            pong = celery_app.control.ping()
            return {"action": "ping", "response": pong}

        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Acción no válida: {action}",
            )

        return {"action": action, "message": message}

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al controlar workers: {str(e)}",
        )


@router.post(
    "/health-check",
    summary="Health check de workers",
    description="Ejecuta una tarea de health check para verificar que los workers están funcionando",
)
async def health_check_workers():
    """Ejecutar health check en workers"""
    try:
        task = health_check_task.delay()

        return TaskResponse(
            task_id=task.id, status="QUEUED", message="Health check encolado"
        )

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error en health check: {str(e)}",
        )


@router.get(
    "/queues",
    summary="Estado de colas",
    description="Obtiene información detallada de todas las colas",
)
async def get_queues_info():
    """Obtener información de las colas"""
    try:
        inspect = celery_app.control.inspect()

        # Información de colas activas
        active_queues = inspect.active_queues() or {}

        queues_info = {}
        for worker_name, queues in active_queues.items():
            for queue in queues:
                queue_name = queue.get("name", "unknown")
                if queue_name not in queues_info:
                    queues_info[queue_name] = {
                        "name": queue_name,
                        "workers": [],
                        "routing_key": queue.get("routing_key"),
                        "exchange": queue.get("exchange", {}).get("name"),
                    }
                queues_info[queue_name]["workers"].append(worker_name)

        return {"queues": list(queues_info.values())}

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al obtener información de colas: {str(e)}",
        )
