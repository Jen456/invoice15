"""Unifica el directorio de clientes de un grupo Multiempresa que comparte clientes (piloto FPA_CLIENTES_COMPARTIDOS).

  manage.py unificar_clientes_grupo --titular RUC [--informe archivo.csv]              informe (no cambia nada)
  manage.py unificar_clientes_grupo --titular RUC [--informe archivo.csv] --aplicar    copia y actualiza

Por cada identificación (sin el consumidor final) gana la ficha más reciente del grupo (la de id mayor) y se crea o
actualiza en todos los RUC. No borra nada. El CSV trae, por RUC y cliente, la acción y los campos que cambian
(antes → después); por pantalla solo salen los totales.
"""
import csv

from django.core.management.base import BaseCommand, CommandError

from core.pos import clientes_compartidos
from core.pos.models import Company


class Command(BaseCommand):
    help = 'Unifica los clientes de los RUC de un plan Multiempresa (informe salvo --aplicar).'

    def add_arguments(self, parser):
        parser.add_argument('--titular', required=True, help='RUC de la empresa titular del plan Multiempresa.')
        parser.add_argument('--informe', help='Archivo CSV con el detalle por RUC y cliente.')
        parser.add_argument('--aplicar', action='store_true', help='Crea y actualiza (sin esto, solo informa).')

    def handle(self, *args, titular, informe=None, aplicar=False, **options):
        empresa = Company.objects.filter(ruc=titular).first()
        if empresa is None:
            raise CommandError(f'No hay una empresa con el RUC {titular}.')
        if clientes_compartidos.titular_de(empresa) != empresa:
            raise CommandError(f'{titular} no es la empresa titular de su plan Multiempresa.')
        grupo = clientes_compartidos.grupo_de(empresa)
        if not grupo:
            raise CommandError(f'El grupo de {titular} no comparte clientes: falta su RUC en FPA_CLIENTES_COMPARTIDOS '
                               'o no tiene RUC adicionales.')
        filas = clientes_compartidos.unificar(empresa, aplicar_cambios=aplicar)
        if informe:
            with open(informe, 'w', newline='', encoding='utf-8') as archivo:
                escritor = csv.writer(archivo)
                escritor.writerow(['ruc', 'empresa_id', 'identificacion', 'cliente', 'accion', 'origen_empresa_id', 'cambios'])
                for fila in filas:
                    if fila['accion'] == 'igual':
                        continue
                    cambios = '; '.join(f'{campo}: «{antes}» → «{despues}»' for campo, (antes, despues) in fila['cambios'].items())
                    escritor.writerow([fila['ruc'], fila['empresa_id'], fila['dni'], fila['nombre'], fila['accion'],
                                       fila['origen_id'], cambios])
        totales = {accion: sum(1 for f in filas if f['accion'] == accion) for accion in ('crear', 'actualizar', 'igual')}
        clientes = len({f['dni'] for f in filas})
        modo = 'APLICADO' if aplicar else 'SIMULACIÓN (nada cambió)'
        self.stdout.write(f'{modo}: {len(grupo)} RUC, {clientes} clientes; fichas a crear {totales["crear"]}, '
                          f'a actualizar {totales["actualizar"]}, iguales {totales["igual"]}.')
