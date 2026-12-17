"""Exportación CSV de los reportes en flujo (cierre comercial, inicio-reportes).

El archivo se escribe fila a fila desde un iterador de la base (lotes de LOTE filas): no se arma en memoria ni pasa por
el JSON del navegador. La respuesta se consume después de que la vista termina, cuando el middleware ya cerró la
empresa activa: por eso el generador vuelve a abrir el contexto de la empresa de la petición (contextvar y variables
RLS de PostgreSQL) mientras lee, y lo cierra al terminar o si se corta la descarga. Supone WSGI (gunicorn
config.wsgi): el generador corre en el hilo y el contexto de la petición.
Formato como los libros del módulo tributario: separador «;», UTF-8 con BOM, importes con punto y 2 decimales, y
texto protegido contra fórmulas (texto_seguro).
"""
import csv
from datetime import date
from decimal import Decimal

from django.http import StreamingHttpResponse

from core.tenancy.context import company_context
from core.tributario.exportar import texto_seguro

LOTE = 500


class _Eco:
    """Archivo falso: csv.writer devuelve la línea ya escrita y el generador la entrega."""

    def write(self, valor):
        return valor


def _celda(valor):
    if isinstance(valor, Decimal):
        return f'{valor:.2f}'
    if isinstance(valor, date):
        return valor.isoformat()
    return texto_seguro(valor)


def respuesta_csv(company, nombre, encabezados, filas):
    """filas: función sin argumentos que devuelve un iterable de tuplas (se llama dentro del contexto de la empresa)."""
    escritor = csv.writer(_Eco(), delimiter=';')

    def generar():
        yield '﻿' + escritor.writerow(encabezados)
        with company_context(company):
            for fila in filas():
                yield escritor.writerow([_celda(valor) for valor in fila])

    respuesta = StreamingHttpResponse(generar(), content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre}"'
    return respuesta
