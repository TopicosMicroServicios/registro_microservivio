import concurrent.futures

# Helper para ejecutar funciones async en un subproceso y evitar conflicto de event loop
def run_async_in_process(func, *args, **kwargs):
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(lambda: asyncio.run(func(*args, **kwargs)))
        return future.result()
import asyncio

# Helper para ejecutar funciones async correctamente según el estado del event loop
def run_async(func, *args, **kwargs):
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        # Si ya hay un loop, ejecuta la función en el loop actual
        coro = func(*args, **kwargs)
        fut = asyncio.ensure_future(coro)
        # Si se llama desde sync, se debe esperar el resultado
        # pero en Celery estándar esto no es lo ideal, así que solo retorna el resultado si ya está terminado
        # Si no, lanza excepción clara
        if fut.done():
            return fut.result()
        else:
            raise RuntimeError("No se puede ejecutar función async en un loop ya corriendo desde sync. Usa await en workers async.")
    else:
        return asyncio.run(func(*args, **kwargs))
from celery import current_task
from typing import Dict, Any, List
import asyncio
import uuid
from datetime import datetime, date
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy import select, and_
from app.core.celery_app import celery_app
from app.core.config import settings
from app.models import (
    Inscripcion, DetalleInscripcion, Estudiante, 
    PeriodoAcademico, Grupo, Materia, Horario
)
from app.exceptions import (
    EstudianteNoEncontradoException,
    EstudianteBloqueadoException,
    PeriodoNoEncontradoException,
    PeriodoInactivoException,
    GrupoNoEncontradoException,
    GrupoSinCupoException,
    ConflictoHorarioException,
    InscripcionDuplicadaException,
    GrupoDuplicadoException
)

# Configurar motor de base de datos para las tareas
engine = create_async_engine(
    settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"),
    pool_pre_ping=True
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False
)

@celery_app.task(bind=True, name="app.tasks.create_inscription_task")

@celery_app.task(bind=True, name="app.tasks.create_inscription_task")
def create_inscription_task(self, inscription_data: Dict[str, Any]) -> Dict[str, Any]:
    """Tarea para crear una inscripción"""
    try:
        if hasattr(self, 'request') and getattr(self.request, 'id', None):
            self.update_state(
                state="STARTED",
                meta={
                    "message": "Iniciando creación de inscripción...",
                    "registro_academico": inscription_data.get("registro_academico"),
                    "codigo_periodo": inscription_data.get("codigo_periodo"),
                    "total_grupos": len(inscription_data.get("grupos", []))
                }
            )
        result = run_async_in_process(_create_inscription_async, inscription_data, self)
        return {
            "status": "SUCCESS",
            "message": "Inscripción creada exitosamente",
            "data": result
        }
    except Exception as exc:
        raise exc

@celery_app.task(bind=True, name="app.tasks.bulk_create_inscriptions_task")

@celery_app.task(bind=True, name="app.tasks.bulk_create_inscriptions_task")
def bulk_create_inscriptions_task(self, inscriptions_data: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Tarea para crear múltiples inscripciones en lote"""
    try:
        total_inscriptions = len(inscriptions_data)
        processed = 0
        successful = 0
        failed = 0
        results = []
        if hasattr(self, 'request') and getattr(self.request, 'id', None):
            self.update_state(
                state="STARTED", 
                meta={
                    "message": f"Procesando {total_inscriptions} inscripciones...",
                    "total": total_inscriptions,
                    "processed": 0,
                    "successful": 0,
                    "failed": 0
                }
            )
        for i, inscription_data in enumerate(inscriptions_data):
            try:
                result = run_async_in_process(_create_inscription_async, inscription_data, self)
                results.append({
                    "status": "success",
                    "data": result,
                    "registro_academico": inscription_data.get("registro_academico")
                })
                successful += 1
            except Exception as e:
                results.append({
                    "status": "error",
                    "error": str(e),
                    "registro_academico": inscription_data.get("registro_academico")
                })
                failed += 1
            processed += 1
            if processed % 5 == 0 or processed == total_inscriptions:
                if hasattr(self, 'request') and getattr(self.request, 'id', None):
                    self.update_state(
                        state="PROGRESS",
                        meta={
                            "message": f"Procesadas {processed}/{total_inscriptions} inscripciones",
                            "total": total_inscriptions,
                            "processed": processed,
                            "successful": successful,
                            "failed": failed,
                            "progress": int((processed / total_inscriptions) * 100)
                        }
                    )
        return {
            "status": "SUCCESS",
            "message": f"Procesamiento completado: {successful} exitosas, {failed} fallidas",
            "total": total_inscriptions,
            "successful": successful,
            "failed": failed,
            "results": results
        }
    except Exception as exc:
        if hasattr(self, 'request') and getattr(self.request, 'id', None):
            self.update_state(
                state="FAILURE",
                meta={
                    "message": f"Error en procesamiento en lote: {str(exc)}",
                    "error": str(exc)
                }
            )
        raise exc

async def _create_inscription_async(inscription_data: Dict[str, Any], task=None) -> Dict[str, Any]:
    """Función auxiliar para crear inscripción de forma asíncrona"""
    
    # Inicializar motor y sesión dentro del subproceso para evitar problemas de event loop
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
    from app.core.config import settings
    engine = create_async_engine(
        settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"),
        pool_pre_ping=True
    )
    AsyncSessionLocal = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False
    )
    async with AsyncSessionLocal() as db:
        try:
            # Generar código único para la inscripción (max 10 caracteres)
            codigo_inscripcion = f"I{datetime.now().strftime('%y%m%d')}{str(uuid.uuid4())[:3].upper()}"
            
            if task:
                task.update_state(
                    state="PROGRESS",
                    meta={
                        "message": "Validando estudiante y período...",
                        "codigo_inscripcion": codigo_inscripcion
                    }
                )
            
            # Verificar que el estudiante existe y no esté bloqueado
            result = await db.execute(
                select(Estudiante).where(Estudiante.registro_academico == inscription_data["registro_academico"])
            )
            estudiante = result.scalar_one_or_none()
            
            if not estudiante:
                raise EstudianteNoEncontradoException(inscription_data["registro_academico"])
            
            if estudiante.estado_academico == "BLOQUEADO":
                raise EstudianteBloqueadoException(inscription_data["registro_academico"])
            
            # Verificar que el período académico existe y está activo
            result = await db.execute(
                select(PeriodoAcademico).where(PeriodoAcademico.codigo_periodo == inscription_data["codigo_periodo"])
            )
            periodo = result.scalar_one_or_none()
            
            if not periodo:
                raise PeriodoNoEncontradoException(inscription_data["codigo_periodo"])
            
            if periodo.estado != "ACTIVO":
                raise PeriodoInactivoException(inscription_data["codigo_periodo"], periodo.estado)
            
            # Verificar que no existe una inscripción previa para este período
            result = await db.execute(
                select(Inscripcion).where(
                    and_(
                        Inscripcion.registro_academico == inscription_data["registro_academico"],
                        Inscripcion.codigo_periodo == inscription_data["codigo_periodo"]
                    )
                )
            )
            if result.scalar_one_or_none():
                raise InscripcionDuplicadaException(
                    inscription_data["registro_academico"], 
                    inscription_data["codigo_periodo"]
                )
            
            if task:
                task.update_state(
                    state="PROGRESS",
                    meta={
                        "message": "Validando disponibilidad de grupos...",
                        "codigo_inscripcion": codigo_inscripcion
                    }
                )
            
            # Validar grupos y disponibilidad
            grupos = inscription_data.get("grupos", [])
            await _validate_grupos_disponibilidad(db, grupos)
            await _validate_horarios_conflicto(db, grupos)
            
            if task:
                task.update_state(
                    state="PROGRESS",
                    meta={
                        "message": "Creando inscripción...",
                        "codigo_inscripcion": codigo_inscripcion
                    }
                )
            
            # Crear la inscripción
            nueva_inscripcion = Inscripcion(
                codigo_inscripcion=codigo_inscripcion,
                registro_academico=inscription_data["registro_academico"],
                codigo_periodo=inscription_data["codigo_periodo"],
                fecha_inscripcion=date.today()
            )
            
            db.add(nueva_inscripcion)
            await db.flush()
            
            # Crear los detalles de inscripción
            detalles_creados = []
            for codigo_grupo in grupos:
                codigo_detalle = f"D{datetime.now().strftime('%y%m%d')}{str(uuid.uuid4())[:3].upper()}"
                
                detalle = DetalleInscripcion(
                    codigo_detalle=codigo_detalle,
                    codigo_inscripcion=codigo_inscripcion,
                    codigo_grupo=codigo_grupo
                )
                
                db.add(detalle)
                detalles_creados.append({
                    "codigo_detalle": codigo_detalle,
                    "codigo_grupo": codigo_grupo
                })
                
                # Actualizar contador de inscritos en el grupo
                await _increment_grupo_inscritos(db, codigo_grupo)
            
            await db.commit()
            
            return {
                "codigo_inscripcion": codigo_inscripcion,
                "registro_academico": inscription_data["registro_academico"],
                "codigo_periodo": inscription_data["codigo_periodo"],
                "fecha_inscripcion": date.today().isoformat(),
                "detalles": detalles_creados
            }
            
        except Exception as e:
            await db.rollback()
            raise e

async def _validate_grupos_disponibilidad(db: AsyncSession, codigos_grupos: List[str]):
    """Validar que los grupos tengan cupo disponible"""
    # Usar SELECT ... FOR UPDATE para bloquear la fila del grupo y evitar sobre-inscripción
    for codigo_grupo in codigos_grupos:
        result = await db.execute(
            select(Grupo).where(Grupo.codigo_grupo == codigo_grupo).with_for_update()
        )
        grupo = result.scalar_one_or_none()
        if not grupo:
            raise GrupoNoEncontradoException(codigo_grupo)
        if grupo.inscritos_actuales >= grupo.cupo:
            raise GrupoSinCupoException(codigo_grupo, grupo.cupo, grupo.inscritos_actuales)

async def _validate_horarios_conflicto(db: AsyncSession, codigos_grupos: List[str]):
    """Validar que no haya conflictos de horarios entre grupos"""
    # Obtener horarios de todos los grupos
    result = await db.execute(
        select(Grupo, Horario)
        .join(Horario)
        .where(Grupo.codigo_grupo.in_(codigos_grupos))
    )
    
    grupos_horarios = [(grupo, horario) for grupo, horario in result]
    
    # Verificar conflictos entre todos los grupos
    for i, (grupo1, horario1) in enumerate(grupos_horarios):
        for j, (grupo2, horario2) in enumerate(grupos_horarios):
            if i >= j:
                continue
            
            # Verificar si hay días en común
            dias_comunes = set(horario1.dias_semana) & set(horario2.dias_semana)
            if not dias_comunes:
                continue
            
            # Verificar solapamiento de horarios
            if _horarios_se_solapan(horario1.hora_inicio, horario1.hora_fin, 
                                   horario2.hora_inicio, horario2.hora_fin):
                raise ConflictoHorarioException(
                    grupo2.codigo_grupo,
                    f"{horario2.dias_semana} {horario2.hora_inicio}-{horario2.hora_fin}"
                )

async def _validate_horario_conflicto_individual(db: AsyncSession, registro_academico: str, 
                                               codigo_periodo: str, nuevo_grupo_codigo: str):
    """Validar que el nuevo grupo no tenga conflictos con grupos ya inscritos del estudiante"""
    
    # Obtener todos los grupos ya inscritos del estudiante en este período
    result = await db.execute(
        select(DetalleInscripcion.codigo_grupo)
        .join(Inscripcion)
        .where(
            and_(
                Inscripcion.registro_academico == registro_academico,
                Inscripcion.codigo_periodo == codigo_periodo
            )
        )
    )
    grupos_existentes = [row[0] for row in result]
    
    if not grupos_existentes:
        return  # No hay grupos existentes, no puede haber conflictos
    
    # Obtener horarios del nuevo grupo y grupos existentes
    todos_los_grupos = grupos_existentes + [nuevo_grupo_codigo]
    result = await db.execute(
        select(Grupo, Horario)
        .join(Horario)
        .where(Grupo.codigo_grupo.in_(todos_los_grupos))
    )
    
    grupos_horarios = [(grupo, horario) for grupo, horario in result]
    
    # Encontrar el horario del nuevo grupo
    nuevo_grupo_horario = None
    for grupo, horario in grupos_horarios:
        if grupo.codigo_grupo == nuevo_grupo_codigo:
            nuevo_grupo_horario = (grupo, horario)
            break
    
    if not nuevo_grupo_horario:
        raise GrupoNoEncontradoException(nuevo_grupo_codigo)
    
    # Verificar conflictos con grupos existentes
    nuevo_grupo, nuevo_horario = nuevo_grupo_horario
    for grupo, horario in grupos_horarios:
        if grupo.codigo_grupo == nuevo_grupo_codigo:
            continue  # Skip self
        
        # Verificar si hay días en común
        dias_comunes = set(nuevo_horario.dias_semana) & set(horario.dias_semana)
        if not dias_comunes:
            continue
        
        # Verificar solapamiento de horarios
        if _horarios_se_solapan(nuevo_horario.hora_inicio, nuevo_horario.hora_fin, 
                               horario.hora_inicio, horario.hora_fin):
            raise ConflictoHorarioException(
                grupo.codigo_grupo,
                f"{horario.dias_semana} {horario.hora_inicio}-{horario.hora_fin}"
            )

def _horarios_se_solapan(inicio1, fin1, inicio2, fin2) -> bool:
    """Verificar si dos horarios se solapan"""
    return not (fin1 <= inicio2 or fin2 <= inicio1)

async def _increment_grupo_inscritos(db: AsyncSession, codigo_grupo: str):
    """Incrementar el contador de inscritos de un grupo"""
    # Usar SELECT ... FOR UPDATE para asegurar que el incremento sea atómico
    result = await db.execute(
        select(Grupo).where(Grupo.codigo_grupo == codigo_grupo).with_for_update()
    )
    grupo = result.scalar_one()
    grupo.inscritos_actuales += 1


@celery_app.task(name="app.tasks.create_single_group_inscription_task", bind=True)
def create_single_group_inscription_task(self, inscription_data: Dict[str, Any], grupo_codigo: str) -> Dict[str, Any]:
    """Tarea para inscribir un grupo específico, con manejo de concurrencia y errores mejorado"""
    if hasattr(self, 'request') and getattr(self.request, 'id', None):
        self.update_state(
            state="PROGRESS",
            meta={
                "message": f"Procesando inscripción para grupo {grupo_codigo}...",
                "grupo": grupo_codigo,
                "registro_academico": inscription_data.get("registro_academico")
            }
        )
    single_group_data = inscription_data.copy()
    single_group_data["grupos"] = [grupo_codigo]
    try:
        # Ejecutar la función async en subproceso, sin pasar self
        result = run_async_in_process(_add_group_to_inscription_async, inscription_data, grupo_codigo)
        if hasattr(self, 'request') and getattr(self.request, 'id', None):
            self.update_state(
                state="SUCCESS",
                meta={
                    "message": f"Inscripción para grupo {grupo_codigo} creada exitosamente",
                    "grupo": grupo_codigo,
                    "registro_academico": inscription_data.get("registro_academico")
                }
            )
        return {
            "status": "SUCCESS",
            "message": f"Inscripción para grupo {grupo_codigo} creada exitosamente",
            "grupo": grupo_codigo,
            "data": result
        }
    except GrupoDuplicadoException as exc:
        return {
            "status": "ERROR",
            "message": f"El estudiante ya está inscrito en el grupo {grupo_codigo} en el periodo {inscription_data.get('codigo_periodo')}",
            "error": str(exc)
        }
    except EstudianteNoEncontradoException as exc:
        return {
            "status": "ERROR",
            "message": f"Estudiante no encontrado: {inscription_data.get('registro_academico')}",
            "error": str(exc)
        }
    except EstudianteBloqueadoException as exc:
        return {
            "status": "ERROR",
            "message": f"Estudiante bloqueado: {inscription_data.get('registro_academico')}",
            "error": str(exc)
        }
    except PeriodoNoEncontradoException as exc:
        return {
            "status": "ERROR",
            "message": f"Periodo académico no encontrado: {inscription_data.get('codigo_periodo')}",
            "error": str(exc)
        }
    except PeriodoInactivoException as exc:
        return {
            "status": "ERROR",
            "message": f"Periodo académico inactivo: {inscription_data.get('codigo_periodo')}",
            "error": str(exc)
        }
    except Exception as exc:
        return {
            "status": "ERROR",
            "message": f"Error inesperado al inscribir grupo {grupo_codigo}",
            "error": str(exc)
        }

async def _add_group_to_inscription_async(inscription_data: Dict[str, Any], grupo_codigo: str, task=None) -> Dict[str, Any]:
    """Función auxiliar para agregar un grupo a una inscripción (crear inscripción si no existe)"""
    
    # Inicializar motor y sesión dentro del subproceso para evitar problemas de event loop
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
    from app.core.config import settings
    engine = create_async_engine(
        settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"),
        pool_pre_ping=True
    )
    AsyncSessionLocal = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False
    )
    async with AsyncSessionLocal() as db:
        try:
            # Generar código único para la inscripción (si no existe)
            codigo_inscripcion = inscription_data.get("codigo_inscripcion")
            if not codigo_inscripcion:
                codigo_inscripcion = f"I{datetime.now().strftime('%y%m%d')}{str(uuid.uuid4())[:3].upper()}"
            
            if task:
                task.update_state(
                    state="PROGRESS",
                    meta={
                        "message": f"Validando grupo {grupo_codigo}...",
                        "grupo": grupo_codigo,
                        "codigo_inscripcion": codigo_inscripcion
                    }
                )
            
            # Validar que el estudiante existe
            result = await db.execute(
                select(Estudiante).where(Estudiante.registro_academico == inscription_data["registro_academico"])
            )
            estudiante = result.scalar_one_or_none()
            if not estudiante:
                raise EstudianteNoEncontradoException(inscription_data["registro_academico"])
            if estudiante.estado_academico == "BLOQUEADO":
                raise EstudianteBloqueadoException(inscription_data["registro_academico"])
            
            # Validar que el período existe
            result = await db.execute(
                select(PeriodoAcademico).where(PeriodoAcademico.codigo_periodo == inscription_data["codigo_periodo"])
            )
            periodo = result.scalar_one_or_none()
            if not periodo:
                raise PeriodoNoEncontradoException(inscription_data["codigo_periodo"])
            if periodo.estado != "ACTIVO":
                raise PeriodoInactivoException(inscription_data["codigo_periodo"], periodo.estado)
            
            # Validar que el grupo tiene cupo disponible
            await _validate_grupos_disponibilidad(db, [grupo_codigo])

            # Validar que el estudiante no esté inscrito en otro grupo de la misma materia en este periodo
            # Obtener la materia del grupo actual
            grupo_result = await db.execute(
                select(Grupo).where(Grupo.codigo_grupo == grupo_codigo)
            )
            grupo_actual = grupo_result.scalar_one_or_none()
            if not grupo_actual:
                raise GrupoNoEncontradoException(grupo_codigo)

            materia_actual = grupo_actual.sigla_materia

            # Buscar todas las materias inscritas por el estudiante en el periodo
            grupos_inscritos_result = await db.execute(
                select(Grupo.sigla_materia)
                .select_from(DetalleInscripcion)
                .join(Inscripcion, DetalleInscripcion.codigo_inscripcion == Inscripcion.codigo_inscripcion)
                .join(Grupo, DetalleInscripcion.codigo_grupo == Grupo.codigo_grupo)
                .where(
                    and_(
                        Inscripcion.registro_academico == inscription_data["registro_academico"],
                        Inscripcion.codigo_periodo == inscription_data["codigo_periodo"]
                    )
                )
            )
            materias_inscritas = [row[0] for row in grupos_inscritos_result]
            if materia_actual in materias_inscritas:
                raise GrupoDuplicadoException(
                    inscription_data["registro_academico"],
                    grupo_codigo,
                    inscription_data["codigo_periodo"]
                )

            # Validar conflictos de horarios con grupos ya inscritos del estudiante
            await _validate_horario_conflicto_individual(db, inscription_data["registro_academico"], 
                                                       inscription_data["codigo_periodo"], grupo_codigo)

            # Validar que el estudiante no esté ya inscrito en este grupo en este período
            existing_group_inscription = await db.execute(
                select(DetalleInscripcion)
                .join(Inscripcion)
                .where(
                    and_(
                        Inscripcion.registro_academico == inscription_data["registro_academico"],
                        Inscripcion.codigo_periodo == inscription_data["codigo_periodo"],
                        DetalleInscripcion.codigo_grupo == grupo_codigo
                    )
                )
            )
            if existing_group_inscription.scalar_one_or_none():
                raise GrupoDuplicadoException(
                    inscription_data["registro_academico"],
                    grupo_codigo,
                    inscription_data["codigo_periodo"]
                )
            
            # Buscar o crear la inscripción principal
            result = await db.execute(
                select(Inscripcion).where(
                    and_(
                        Inscripcion.registro_academico == inscription_data["registro_academico"],
                        Inscripcion.codigo_periodo == inscription_data["codigo_periodo"]
                    )
                )
            )
            inscripcion = result.scalar_one_or_none()
            
            if not inscripcion:
                # Crear nueva inscripción
                inscripcion = Inscripcion(
                    codigo_inscripcion=codigo_inscripcion,
                    registro_academico=inscription_data["registro_academico"],
                    codigo_periodo=inscription_data["codigo_periodo"],
                    fecha_inscripcion=date.today()
                )
                db.add(inscripcion)
                await db.flush()
                
                if task:
                    task.update_state(
                        state="PROGRESS",
                        meta={
                            "message": f"Inscripción creada, agregando grupo {grupo_codigo}...",
                            "grupo": grupo_codigo,
                            "codigo_inscripcion": inscripcion.codigo_inscripcion
                        }
                    )
            else:
                codigo_inscripcion = inscripcion.codigo_inscripcion
                if task:
                    task.update_state(
                        state="PROGRESS",
                        meta={
                            "message": f"Agregando grupo {grupo_codigo} a inscripción existente...",
                            "grupo": grupo_codigo,
                            "codigo_inscripcion": codigo_inscripcion
                        }
                    )
            
            # Crear el detalle para este grupo específico
            codigo_detalle = f"D{datetime.now().strftime('%y%m%d')}{str(uuid.uuid4())[:3].upper()}"
            
            detalle = DetalleInscripcion(
                codigo_detalle=codigo_detalle,
                codigo_inscripcion=codigo_inscripcion,
                codigo_grupo=grupo_codigo
            )
            
            db.add(detalle)
            
            # Actualizar contador de inscritos en el grupo
            await _increment_grupo_inscritos(db, grupo_codigo)
            
            await db.commit()
            
            return {
                "codigo_inscripcion": codigo_inscripcion,
                "codigo_detalle": codigo_detalle,
                "grupo": grupo_codigo,
                "fecha_inscripcion": date.today().isoformat()
            }
            
        except Exception as e:
            await db.rollback()
            raise e

@celery_app.task(name="app.tasks.health_check_task")
def health_check_task() -> Dict[str, Any]:
    """Tarea de health check para verificar que los workers están funcionando"""
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "worker_id": current_task.request.hostname
    }