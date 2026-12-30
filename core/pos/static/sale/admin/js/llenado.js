/* Alta contextual con el formulario y los endpoints existentes: el diálogo «Crear producto aquí» es el módulo común
   static/js/fp-producto-rapido.js (lo usa también la cotización). No emite ni reserva números. */
(function () {
    'use strict';
    document.addEventListener('DOMContentLoaded', function () {
        const editor = document.querySelector('.fp-sale-editor');
        if (!editor || !window.fpProductoRapido) return;
        window.fpProductoRapido.iniciar({
            documento: 'factura', empresa: editor.dataset.company,
            buscador: document.querySelector('[name=search_product]'),
            // Un producto inventariado nace sin existencias: no se añade a la factura hasta registrar su entrada.
            exigeExistencias: true,
            agregar: function (product) {
                product.cant = 1; window.sale.addProduct(product);
                // La ayuda «no encontramos productos» de la búsqueda anterior ya no aplica.
                document.getElementById('fp-sale-no-results').hidden = true;
            },
            textoAgregado: 'Revisa la cantidad y la tarifa antes de emitir.'
        });
    });
    // La búsqueda existente conserva sus endpoints, productos y cálculo de importes.
    if (window.jQuery) jQuery(function ($) {
        function documentLabel() {
            const invoice = $('[name=receipt]').val() === '01';
            $('#fp-sale-title').text(invoice ? 'Nueva factura' : 'Nuevo ticket de venta');
            $('#fp-sale-submit-label').text(invoice ? 'Emitir factura' : 'Generar ticket de venta');
        }
        $('[name=receipt]').on('change', documentLabel); documentLabel();
        $('[name=search_product]').on('autocompleteresponse', function (_, ui) {
            document.getElementById('fp-sale-no-results').hidden = !this.value.trim() || ui.content.length !== 0;
        }).on('input autocompleteselect', function () {document.getElementById('fp-sale-no-results').hidden = true;});
    });
})();
