/* «Asientos manuales» (recorrido contable, paquete U5). Pantalla funcional: el diseño lo hace Codex después.
   API que consume (bajo /contabilidad/api/): GET asientos/ · GET asientos/<id>/ · POST asientos/<id>/confirmar/ · POST asientos/manuales/<id>/descartar/.
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON, 409, errores por campo, claves de envío y formato de importes y fechas. Aquí no se
   llama a fetch ni se vuelve a escribir nada de eso. */
(function () {
    'use strict';
    const fp = window.FpContable;
    const raiz = document.getElementById('fpAsientos');
    if (!fp || !raiz) return;
    // U5: la pantalla empieza aquí. `fp.pagina` trae la empresa, las funciones del contrato de capacidades ya
    // resueltas (`fp.pagina.funciones`), la licencia, los límites de los archivos, las URL de las demás páginas
    // (`fp.paginaUrl`) y una clave de envío sugerida.
}());
