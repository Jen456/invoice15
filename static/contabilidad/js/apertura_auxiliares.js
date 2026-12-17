/* Detalle de los saldos de la apertura (auxiliares) dentro del asistente de «Apertura contable» (recorrido contable,
   paquete U4). Lo carga apertura.html detrás de apertura.js y pinta en #fpAperturaAuxiliares.
   API que consume (bajo /contabilidad/api/): GET, POST apertura/<id>/auxiliares/ · POST apertura/auxiliares/<aux>/anular/,
   vincular/, desvincular/, completar/ y partidas/ · POST apertura/partidas/<id>/anular/ · POST apertura/<id>/importar/ con
   tipo=auxiliares · GET kardex/productos/.

   Contrato con apertura.js (paquete U2), por eventos del DOM en `#fpApertura`, para que ninguno edite el archivo del otro:
   - apertura.js emite `fp-apertura:estado` cada vez que lee o cambia la apertura, con
     `detail = {apertura, lineas, capacidades, paso}` (lo que devolvió la API; `apertura` null si la empresa no tiene), y
     antes de emitirlo guarda ese último estado en `#fpApertura` (`raiz.fpEstado`): los dos guiones van con defer y la
     primera respuesta puede llegar antes de que este empiece a escuchar, así que al arrancar se pinta el que ya haya;
   - este archivo emite `fp-apertura:cambio` cuando cambia un auxiliar (`detail = {apertura_id}`), y apertura.js vuelve a
     leer la apertura y sus líneas.
   Su hoja es static/contabilidad/css/apertura_auxiliares.css (todo bajo `.fp-apertura #fpAperturaAuxiliares`).
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js). */
(function () {
    'use strict';
    const fp = window.FpContable;
    const raiz = document.getElementById('fpApertura'), panel = document.getElementById('fpAperturaAuxiliares');
    if (!fp || !raiz || !panel) return;
    function alCambiarLaApertura(detalle) {
        // U4: la pantalla empieza aquí: pintar en `panel` el detalle de los saldos de `detalle`.
    }
    if (raiz.fpEstado) alCambiarLaApertura(raiz.fpEstado);   // lo que apertura.js publicó antes de que este guion cargara
    raiz.addEventListener('fp-apertura:estado', evento => alCambiarLaApertura(evento.detail));
}());
