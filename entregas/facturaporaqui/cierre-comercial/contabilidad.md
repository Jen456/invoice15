# Cierre comercial · paquete contabilidad (P13 del recorrido contable)

Rama `cc/contabilidad` (desde `fase/cierre-comercial`, punta de partida `6db6c88`). Zona: `core/contabilidad` y sus pruebas.
Criterio de la propietaria: «Apertura mediante saldos o historial, plan de cuentas, asientos, diario, mayor, balances y
trazabilidad.» Todo el recorrido sigue detrás del Complemento Contable (lista de RUC) y de PlanMiddleware; el motor
automático (matriz v4, M1–M37) sigue apagado y sin tocar.

## Lectura (decisión por criterio)

a = ya existe y funciona (no se toca) · b = brecha de backend que se cierra aquí · c = solo interfaz (Codex) · d = pendiente real

| Criterio o punto | Decisión | Sustento |
|---|---|---|
| Apertura mediante saldos | a | `core/contabilidad/apertura.py`, `vistas_apertura.py`, `apertura_importar.py`; `tests/test_apertura*.py` |
| Apertura mediante historial (reconstrucción y documentos anteriores al corte) | a | `historico.py`, `vistas_historico.py` (P11); `tests/test_apertura_historico.py` |
| Plan de cuentas e importación | a | `cuentas.py`, `importar_cuentas.py`; `tests/test_capacidades.py`, `test_paginas_contables.py` |
| Asientos manuales, bandeja y reverso | a | `asientos_manuales.py`, `bandeja.py` (P6/U5); `tests/test_asientos_manuales.py` |
| Asientos por comprobante (motor de reglas) | d | `capacidades.py` función `asientos` con decisión D7; matriz por validar con el contador |
| Diario con paginación en servidor | a | `vistas_diario.py:150-170` (página por `paginacion.tramo`, líneas de la página en una consulta `_con_lineas:81`) |
| Mayor con saldo anterior agregado y paginación | a | `mayor.py:144-233` (`SaldoCuentaMes` por meses enteros + bordes; página con `tramo`) |
| Balance de comprobación con agregados en base | a | `mayor.py:278-313` (acumulados mensuales + bordes por `values().annotate()`) |
| Estados financieros (situación y resultados) | d | `capacidades.py` función `estados_financieros`, decisión D5 (correspondencia con el catálogo de la Superintendencia) |
| Trazabilidad (eventos, auditoría, origen y reverso del asiento) | a | `EventoApertura`, `AuditLog`, `Asiento.reversa_de`; `tests/test_diario.py`, `test_apertura_ajustes.py` |
| Sin complemento no se ve ni se alcanza nada del recorrido | a | `tests/test_complemento_contable.py:100` recorre cada ruta de `core/contabilidad/urls.py` y las páginas |
| P13-1 `ORDEN_BLOQUEOS` sin `producto_no_inventariado` (sale al final) | b | `apertura.py:1188`; nota P2 en puntos-de-extension §P2 |
| P13-2 `_cuentas_sin_auxiliar` no cuenta los detalles fijados de la apertura confirmada | b | `capacidades.py:175`; nota P8 |
| P13-3 `capacidades.sustituir/ajustar/reversar` en `true` con una sustituta ya en preparación | b | `apertura.py:524` frente a `dependientes.py:200` (la ruta responde 409) |
| P13-4 permisos de `historico`: capacidades lee «basta uno» y la API pide todos | b | `capacidades.py:321-325`, `paginas.py:86` frente a `historico.py:366-370` (REV-P0-4) |
| P13-5 textos de los avisos `guarda_importacion_apagada` y `motor_pendiente` | b | `capacidades.py:247-263`; propuesta de la ficha de P7 |
| P13-6 prueba cruzada P4 × P6 sobre un cobro real de la cartera (bandeja, `no_es_manual`, `no_reversable`) | b | §17.3 punto 7 de puntos-de-extension |
| P13-7 MIGRACIONES-FASE-CONTABLE.md (tres migraciones, vuelta de 0018) | a | ya escrito por la unión: `MIGRACIONES-FASE-CONTABLE.md:1272-1301` |
| P13-8 añadidos al contrato V9 | b (documento) | `CONTRATO-CONTABLE-V9.md:265-268` todavía dice que `cartera_inicial` e `historico` están pendientes |
| P13-9 lista única de interfaz con P11, P12, U4, U5 y U6 | c | `INTERFAZ-PENDIENTE-CONTABLE.md` no recoge la Parte E (P12) |
| P13-10 HANDOFF «archivos compartidos que se tocaron» | — | HANDOFF no se edita en este encargo: la lista va abajo, en Notas para el integrador |

## Hecho

(se completa a medida que se cierra cada punto)

## Contratos nuevos para Codex

## Mediciones

## Pendiente real

## Pruebas
