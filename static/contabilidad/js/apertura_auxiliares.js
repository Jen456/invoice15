/* Detalle de los saldos de la apertura (auxiliares) dentro del asistente de «Apertura contable» (recorrido contable,
   paquete U4). Lo carga apertura.html detrás de apertura.js y pinta en #fpAperturaAuxiliares.
   API que consume (bajo /contabilidad/api/): GET, POST apertura/<id>/auxiliares/ · POST apertura/auxiliares/<aux>/anular/,
   vincular/, desvincular/, completar/ y partidas/ · POST apertura/partidas/<id>/anular/ · POST apertura/<id>/importar/ con
   tipo=auxiliares · GET kardex/productos/.

   Contrato con apertura.js (paquete U2), por eventos del DOM en `#fpApertura`, para que ninguno edite el archivo del otro:
   - apertura.js emite `fp-apertura:estado` cada vez que lee o cambia la apertura, con
     `detail = {apertura, lineas, capacidades, paso}` (lo que devolvió la API; `apertura` null si la empresa no tiene);
   - este archivo emite `fp-apertura:cambio` cuando cambia un auxiliar (`detail = {apertura_id}`), y apertura.js vuelve a
     leer la apertura y sus líneas.
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js). */
(function () {
    'use strict';
    const fp = window.FpContable;
    const raiz = document.getElementById('fpApertura'), panel = document.getElementById('fpAperturaAuxiliares');
    if (!fp || !raiz || !panel) return;
    // U4: la pantalla empieza aquí (escuchar `fp-apertura:estado` en `raiz`).
}());
