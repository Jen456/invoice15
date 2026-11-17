/* «Apertura contable» (recorrido contable, paquete U2). Pantalla funcional: el diseño lo hace Codex después.
   API que consume (bajo /contabilidad/api/): GET, POST apertura/ · GET, PATCH apertura/<id>/ · importar, mapear, lineas, respaldos, validar, enviar, devolver, confirmar, descartar.
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON, 409, errores por campo, claves de envío y formato de importes y fechas. Aquí no se
   llama a fetch ni se vuelve a escribir nada de eso. */
(function () {
    'use strict';
    const fp = window.FpContable;
    const raiz = document.getElementById('fpApertura');
    if (!fp || !raiz) return;
    // U2: la pantalla empieza aquí. `fp.pagina` trae la empresa, las funciones del contrato de capacidades ya
    // resueltas (`fp.pagina.funciones`), la licencia, los límites de los archivos, las URL de las demás páginas
    // (`fp.paginaUrl`) y una clave de envío sugerida.

    /* Contrato con apertura_auxiliares.js (U4; puntos-de-extension.md §8). Cada vez que se lee o cambia la apertura:
       publicarEstado({apertura, lineas, capacidades, paso}) con lo que devolvió la API (`apertura` null si la empresa no
       tiene). Guarda el último en `raiz.fpEstado` ANTES de emitir: los dos guiones van con defer y la primera respuesta
       de la API puede llegar antes de que apertura_auxiliares.js empiece a escuchar; al arrancar, pinta ese. Al recibir
       `fp-apertura:cambio` (`detail = {apertura_id}`), volver a leer la apertura y sus líneas y publicar otra vez. */
    function publicarEstado(detalle) {
        raiz.fpEstado = detalle;
        raiz.dispatchEvent(new CustomEvent('fp-apertura:estado', {detail: detalle}));
    }
}());
