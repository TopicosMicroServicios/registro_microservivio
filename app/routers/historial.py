from fastapi import APIRouter, Depends, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional

from app.core.database import get_db
from app.services.historial_service import HistorialAcademicoService
from app.schemas import (
    HistorialAcademicoCreate, HistorialAcademicoUpdate, HistorialAcademicoResponse,
    HistorialAcademicoCompleto, ResumenAcademico, HistorialPorPeriodo
)
from app.exceptions import HistorialNoEncontradoException

router = APIRouter(prefix="/api/v1/historial", tags=["Historial Académico"])

@router.post("/",
            response_model=HistorialAcademicoResponse,
            status_code=status.HTTP_201_CREATED,
            summary="Crear registro de historial académico",
            description="Crea un nuevo registro en el historial académico de un estudiante")
async def create_historial(
    historial_data: HistorialAcademicoCreate,
    db: AsyncSession = Depends(get_db)
):
    """
    Crea un nuevo registro en el historial académico.
    
    - **registro_academico**: Código del estudiante
    - **sigla_materia**: Sigla de la materia
    - **codigo_periodo**: Código del período académico
    - **nota_final**: Nota final (0-100, opcional)
    - **estado**: Estado de la materia (APROBADA, REPROBADA, RETIRADA)
    - **observacion**: Observaciones adicionales (opcional)
    """
    service = HistorialAcademicoService(db)
    return await service.create_historial(historial_data)

@router.get("/{id_historial}",
           response_model=HistorialAcademicoCompleto,
           summary="Obtener registro por ID",
           description="Obtiene un registro específico del historial académico")
async def get_historial_by_id(
    id_historial: int,
    db: AsyncSession = Depends(get_db)
):
    """Obtiene un registro del historial académico por su ID"""
    service = HistorialAcademicoService(db)
    historial = await service.get_historial_by_id(id_historial)
    
    if not historial:
        raise HistorialNoEncontradoException(str(id_historial))
    
    return historial

@router.get("/estudiante/{registro_academico}",
           response_model=List[HistorialAcademicoResponse],
           summary="Obtener historial de estudiante",
           description="Obtiene todo el historial académico de un estudiante")
async def get_historial_estudiante(
    registro_academico: str,
    codigo_periodo: Optional[str] = Query(None, description="Filtrar por período específico"),
    estado: Optional[str] = Query(None, description="Filtrar por estado (APROBADA, REPROBADA, RETIRADA)"),
    db: AsyncSession = Depends(get_db)
):
    """
    Obtiene el historial académico completo de un estudiante.
    
    Parámetros opcionales de filtrado:
    - **codigo_periodo**: Filtrar por un período específico
    - **estado**: Filtrar por estado de materias
    """
    service = HistorialAcademicoService(db)
    return await service.get_historial_estudiante(registro_academico, codigo_periodo, estado)

@router.get("/estudiante/{registro_academico}/por-periodo",
           response_model=List[HistorialPorPeriodo],
           summary="Obtener historial agrupado por período",
           description="Obtiene el historial académico agrupado por períodos")
async def get_historial_por_periodo(
    registro_academico: str,
    db: AsyncSession = Depends(get_db)
):
    """Obtiene el historial académico agrupado por períodos académicos"""
    service = HistorialAcademicoService(db)
    return await service.get_historial_por_periodo(registro_academico)

@router.get("/estudiante/{registro_academico}/resumen",
           response_model=ResumenAcademico,
           summary="Obtener resumen académico",
           description="Obtiene un resumen estadístico del desempeño académico")
async def get_resumen_academico(
    registro_academico: str,
    db: AsyncSession = Depends(get_db)
):
    """
    Obtiene un resumen estadístico del desempeño académico del estudiante.
    
    Incluye:
    - Total de materias cursadas
    - Materias por estado (aprobadas, reprobadas, retiradas)
    - Promedio general
    - Créditos aprobados
    """
    service = HistorialAcademicoService(db)
    return await service.get_resumen_academico(registro_academico)

@router.get("/estudiante/{registro_academico}/estado/{estado}",
           response_model=List[HistorialAcademicoResponse],
           summary="Obtener materias por estado",
           description="Obtiene las materias de un estudiante filtradas por estado")
async def get_materias_por_estado(
    registro_academico: str,
    estado: str,
    db: AsyncSession = Depends(get_db)
):
    """
    Obtiene las materias de un estudiante filtradas por estado específico.
    
    Estados válidos:
    - **APROBADA**: Materias aprobadas
    - **REPROBADA**: Materias reprobadas
    - **RETIRADA**: Materias retiradas
    """
    service = HistorialAcademicoService(db)
    return await service.get_materias_por_estado(registro_academico, estado)

@router.put("/{id_historial}",
           response_model=HistorialAcademicoResponse,
           summary="Actualizar registro de historial",
           description="Actualiza un registro existente del historial académico")
async def update_historial(
    id_historial: int,
    historial_data: HistorialAcademicoUpdate,
    db: AsyncSession = Depends(get_db)
):
    """
    Actualiza un registro del historial académico.
    
    Solo se pueden actualizar:
    - Nota final
    - Estado de la materia
    - Observaciones
    """
    service = HistorialAcademicoService(db)
    return await service.update_historial(id_historial, historial_data)

@router.delete("/{id_historial}",
              status_code=status.HTTP_204_NO_CONTENT,
              summary="Eliminar registro de historial",
              description="Elimina un registro del historial académico")
async def delete_historial(
    id_historial: int,
    db: AsyncSession = Depends(get_db)
):
    """
    Elimina un registro del historial académico.
    
    **Nota**: Esta operación es irreversible.
    """
    service = HistorialAcademicoService(db)
    deleted = await service.delete_historial(id_historial)
    
    if not deleted:
        raise HistorialNoEncontradoException(str(id_historial))

# Endpoints adicionales de estadísticas y reportes

@router.get("/reportes/estudiantes-por-materia/{sigla_materia}",
           summary="Reporte de estudiantes por materia",
           description="Obtiene estadísticas de estudiantes que han cursado una materia")
async def get_reporte_materia(
    sigla_materia: str,
    codigo_periodo: Optional[str] = Query(None, description="Filtrar por período"),
    db: AsyncSession = Depends(get_db)
):
    """
    Obtiene un reporte de estudiantes que han cursado una materia específica.
    
    Incluye estadísticas de aprobación, reprobación y retiros.
    """
    service = HistorialAcademicoService(db)
    # Esta funcionalidad se puede implementar como extensión
    return {"message": "Funcionalidad en desarrollo", "materia": sigla_materia}

@router.get("/reportes/rendimiento-periodo/{codigo_periodo}",
           summary="Reporte de rendimiento por período",
           description="Obtiene estadísticas generales de rendimiento académico por período")
async def get_reporte_periodo(
    codigo_periodo: str,
    db: AsyncSession = Depends(get_db)
):
    """
    Obtiene estadísticas generales de rendimiento académico para un período.
    
    Incluye promedios generales, tasas de aprobación, etc.
    """
    service = HistorialAcademicoService(db)
    # Esta funcionalidad se puede implementar como extensión
    return {"message": "Funcionalidad en desarrollo", "periodo": codigo_periodo}