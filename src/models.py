from datetime import date
from typing import Optional
from pydantic import BaseModel, Field

class CuotaRegistro(BaseModel):
    fecha: str = Field(description="Fecha en formato ISO YYYY-MM-DD")
    fondo: str = Field(description="Tipo de fondo: A, B, C, D, E")
    afp: str = Field(description="Nombre de la AFP en mayúsculas (CAPITAL, CUPRUM, etc.)")
    valor_cuota: float = Field(description="Valor cuota diario en pesos chilenos")
    patrimonio: float = Field(description="Patrimonio total administrado en pesos chilenos")
    es_provisorio: int = Field(default=0, description="1 si es valor provisorio sujeto a confirmación, 0 si confirmado")

class CuotaSummary(BaseModel):
    fecha: str
    fondo: str
    afp: str
    valor_cuota: float
    patrimonio: float
    es_provisorio: int
    rentabilidad_dia_pct: Optional[float] = None
    rentabilidad_mes_pct: Optional[float] = None
    rentabilidad_anio_pct: Optional[float] = None

class FondoResumen(BaseModel):
    fondo: str
    fecha_reciente: str
    afp_mayor_rentabilidad_mes: Optional[str] = None
    rentabilidad_promedio_dia: Optional[float] = None
    patrimonio_total: float


class MiInversionConfig(BaseModel):
    tipo: str = Field(default="obligatorio", description="Tipo de inversión: obligatorio o apv")
    afp: str = Field(default="HABITAT", description="AFP seleccionada")
    fondo: str = Field(default="B", description="Multifondo seleccionado (A, B, C, D, E)")
    monto_clp: Optional[float] = Field(default=None, ge=0, description="Inversión base en pesos chilenos")
    cuotas_fijas: Optional[float] = Field(default=None, ge=0, description="Número de cuotas fijas")
