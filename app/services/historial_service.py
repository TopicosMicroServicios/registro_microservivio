from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, desc, distinct
from sqlalchemy.orm import selectinload
from typing import List, Optional, Dict, Any
from datetime import date
from decimal import Decimal

from app.models import (
    HistorialAcademico, Estudiante, Materia, PeriodoAcademico
)
from app.schemas import (
    HistorialAcademicoCreate, HistorialAcademicoUpdate, HistorialAcademicoResponse,
    HistorialAcademicoCompleto, ResumenAcademico, HistorialPorPeriodo
)
from app.exceptions import (
    EstudianteNoEncontradoException, MateriaNoEncontradaException,
    PeriodoNoEncontradoException, HistorialNoEncontradoException,
    ValidationException
)

ESTADOS_VALIDOS = ['APROBADA', 'REPROBADA', 'RETIRADA']

class HistorialAcademicoService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_historial(self, historial_data: HistorialAcademicoCreate) -> HistorialAcademicoResponse:
        """Crear un nuevo registro en el historial académico"""
        
        # Validar estado
        if historial_data.estado not in ESTADOS_VALIDOS:
            raise ValidationException(
                f"Estado '{historial_data.estado}' no válido. Estados permitidos: {', '.join(ESTADOS_VALIDOS)}"
            )
        
        # Validar que existe el estudiante
        result = await self.db.execute(
            select(Estudiante).where(Estudiante.registro_academico == historial_data.registro_academico)
        )
        if not result.scalar_one_or_none():
            raise EstudianteNoEncontradoException(historial_data.registro_academico)
        
        # Validar que existe la materia
        result = await self.db.execute(
            select(Materia).where(Materia.sigla == historial_data.sigla_materia)
        )
        if not result.scalar_one_or_none():
            raise MateriaNoEncontradaException(historial_data.sigla_materia)
        
        # Validar que existe el período
        result = await self.db.execute(
            select(PeriodoAcademico).where(PeriodoAcademico.codigo_periodo == historial_data.codigo_periodo)
        )
        if not result.scalar_one_or_none():
            raise PeriodoNoEncontradoException(historial_data.codigo_periodo)
        
        # Verificar que no existe un registro duplicado
        result = await self.db.execute(
            select(HistorialAcademico).where(
                and_(
                    HistorialAcademico.registro_academico == historial_data.registro_academico,
                    HistorialAcademico.sigla_materia == historial_data.sigla_materia,
                    HistorialAcademico.codigo_periodo == historial_data.codigo_periodo
                )
            )
        )
        if result.scalar_one_or_none():
            raise ValidationException(
                f"Ya existe un registro para el estudiante {historial_data.registro_academico} "
                f"en la materia {historial_data.sigla_materia} del período {historial_data.codigo_periodo}"
            )
        
        # Crear el registro
        historial = HistorialAcademico(**historial_data.dict())
        self.db.add(historial)
        await self.db.commit()
        await self.db.refresh(historial)
        
        return HistorialAcademicoResponse.from_orm(historial)

    async def get_historial_by_id(self, id_historial: int) -> Optional[HistorialAcademicoCompleto]:
        """Obtener un registro del historial por ID"""
        
        result = await self.db.execute(
            select(HistorialAcademico)
            .options(
                selectinload(HistorialAcademico.estudiante),
                selectinload(HistorialAcademico.materia),
                selectinload(HistorialAcademico.periodo)
            )
            .where(HistorialAcademico.id_historial == id_historial)
        )
        historial = result.scalar_one_or_none()
        
        if not historial:
            return None
            
        return HistorialAcademicoCompleto.from_orm(historial)

    async def get_historial_estudiante(
        self, 
        registro_academico: str,
        codigo_periodo: Optional[str] = None,
        estado: Optional[str] = None
    ) -> List[HistorialAcademicoResponse]:
        """Obtener el historial académico de un estudiante"""
        
        query = select(HistorialAcademico).where(
            HistorialAcademico.registro_academico == registro_academico
        )
        
        if codigo_periodo:
            query = query.where(HistorialAcademico.codigo_periodo == codigo_periodo)
        
        if estado:
            if estado not in ESTADOS_VALIDOS:
                raise ValidationException(f"Estado '{estado}' no válido")
            query = query.where(HistorialAcademico.estado == estado)
        
        query = query.order_by(desc(HistorialAcademico.fecha_registro))
        
        result = await self.db.execute(query)
        historiales = result.scalars().all()
        
        return [HistorialAcademicoResponse.from_orm(h) for h in historiales]

    async def get_historial_por_periodo(self, registro_academico: str) -> List[HistorialPorPeriodo]:
        """Obtener historial agrupado por período"""
        
        # Obtener períodos únicos del estudiante
        result = await self.db.execute(
            select(distinct(HistorialAcademico.codigo_periodo))
            .where(HistorialAcademico.registro_academico == registro_academico)
            .order_by(HistorialAcademico.codigo_periodo)
        )
        periodos = result.scalars().all()
        
        historial_por_periodo = []
        
        for codigo_periodo in periodos:
            # Obtener materias del período
            materias_resultado = await self.db.execute(
                select(HistorialAcademico)
                .where(
                    and_(
                        HistorialAcademico.registro_academico == registro_academico,
                        HistorialAcademico.codigo_periodo == codigo_periodo
                    )
                )
                .order_by(HistorialAcademico.sigla_materia)
            )
            materias = materias_resultado.scalars().all()
            
            # Calcular promedio del período
            notas_validas = [m.nota_final for m in materias if m.nota_final is not None and m.estado == 'APROBADA']
            promedio_periodo = sum(notas_validas) / len(notas_validas) if notas_validas else None
            
            # Obtener nombre del período
            periodo_resultado = await self.db.execute(
                select(PeriodoAcademico).where(PeriodoAcademico.codigo_periodo == codigo_periodo)
            )
            periodo = periodo_resultado.scalar_one_or_none()
            periodo_nombre = f"{periodo.gestion} - {periodo.semestre}" if periodo else codigo_periodo
            
            historial_por_periodo.append(HistorialPorPeriodo(
                codigo_periodo=codigo_periodo,
                periodo_nombre=periodo_nombre,
                materias=[HistorialAcademicoResponse.from_orm(m) for m in materias],
                promedio_periodo=promedio_periodo
            ))
        
        return historial_por_periodo

    async def get_resumen_academico(self, registro_academico: str) -> ResumenAcademico:
        """Obtener resumen académico del estudiante"""
        
        # Contar materias por estado
        result = await self.db.execute(
            select(
                func.count(HistorialAcademico.id_historial).label('total'),
                func.sum(func.case((HistorialAcademico.estado == 'APROBADA', 1), else_=0)).label('aprobadas'),
                func.sum(func.case((HistorialAcademico.estado == 'REPROBADA', 1), else_=0)).label('reprobadas'),
                func.sum(func.case((HistorialAcademico.estado == 'RETIRADA', 1), else_=0)).label('retiradas'),
                func.avg(func.case((HistorialAcademico.estado == 'APROBADA', HistorialAcademico.nota_final))).label('promedio')
            )
            .where(HistorialAcademico.registro_academico == registro_academico)
        )
        stats = result.one()
        
        # Calcular créditos aprobados
        result = await self.db.execute(
            select(func.sum(Materia.creditos))
            .select_from(HistorialAcademico.join(Materia))
            .where(
                and_(
                    HistorialAcademico.registro_academico == registro_academico,
                    HistorialAcademico.estado == 'APROBADA'
                )
            )
        )
        creditos_aprobados = result.scalar() or 0
        
        return ResumenAcademico(
            registro_academico=registro_academico,
            total_materias=stats.total or 0,
            materias_aprobadas=stats.aprobadas or 0,
            materias_reprobadas=stats.reprobadas or 0,
            materias_retiradas=stats.retiradas or 0,
            promedio_general=stats.promedio,
            creditos_aprobados=creditos_aprobados
        )

    async def update_historial(
        self, 
        id_historial: int, 
        historial_data: HistorialAcademicoUpdate
    ) -> HistorialAcademicoResponse:
        """Actualizar un registro del historial"""
        
        result = await self.db.execute(
            select(HistorialAcademico).where(HistorialAcademico.id_historial == id_historial)
        )
        historial = result.scalar_one_or_none()
        
        if not historial:
            raise HistorialNoEncontradoException(str(id_historial))
        
        # Validar estado si se está actualizando
        if historial_data.estado and historial_data.estado not in ESTADOS_VALIDOS:
            raise ValidationException(
                f"Estado '{historial_data.estado}' no válido. Estados permitidos: {', '.join(ESTADOS_VALIDOS)}"
            )
        
        # Actualizar campos
        update_data = historial_data.dict(exclude_unset=True)
        for field, value in update_data.items():
            setattr(historial, field, value)
        
        await self.db.commit()
        await self.db.refresh(historial)
        
        return HistorialAcademicoResponse.from_orm(historial)

    async def delete_historial(self, id_historial: int) -> bool:
        """Eliminar un registro del historial"""
        
        result = await self.db.execute(
            select(HistorialAcademico).where(HistorialAcademico.id_historial == id_historial)
        )
        historial = result.scalar_one_or_none()
        
        if not historial:
            return False
        
        await self.db.delete(historial)
        await self.db.commit()
        
        return True

    async def get_materias_por_estado(
        self, 
        registro_academico: str, 
        estado: str
    ) -> List[HistorialAcademicoResponse]:
        """Obtener materias de un estudiante filtradas por estado"""
        
        if estado not in ESTADOS_VALIDOS:
            raise ValidationException(f"Estado '{estado}' no válido")
        
        result = await self.db.execute(
            select(HistorialAcademico)
            .where(
                and_(
                    HistorialAcademico.registro_academico == registro_academico,
                    HistorialAcademico.estado == estado
                )
            )
            .order_by(desc(HistorialAcademico.fecha_registro))
        )
        historiales = result.scalars().all()
        
        return [HistorialAcademicoResponse.from_orm(h) for h in historiales]