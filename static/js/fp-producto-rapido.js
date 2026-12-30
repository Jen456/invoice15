/* Alta de un producto sin salir del documento que se está preparando (factura o cotización). Reutiliza el formulario y los
   endpoints del catálogo (product_create: GET del formulario, validate_data y add) y la consulta por código de la pantalla
   que lo abre (search_product_code). No emite ni reserva números.

   Cada pantalla lo inicia una vez: fpProductoRapido.iniciar({documento, empresa, buscador, agregar, exigeExistencias,
   textoAgregado}). Necesita el botón .fp-open-product (con data-product-url), el diálogo de
   sale/admin/_producto_rapido.html y el aviso #fp-product-status. Los textos nombran el documento de la pantalla. */
window.fpProductoRapido = (function () {
    'use strict';

    function iniciar(opciones) {
        const opener = document.querySelector('.fp-open-product');
        const dialog = document.getElementById('fp-product-dialog');
        if (!opener || !dialog || !dialog.showModal) return false;
        const doc = opciones.documento || 'factura';              // «factura» o «cotización»
        const empresa = String(opciones.empresa);                 // empresa para la que se armó la pantalla
        const buscador = opciones.buscador;                       // campo de búsqueda de productos de la pantalla
        // La factura no vende un producto inventariado sin existencias; en la cotización el stock solo se informa.
        const exigeExistencias = opciones.exigeExistencias !== false;
        const textoAgregado = opciones.textoAgregado || 'Revisa la cantidad y la tarifa antes de emitir.';
        const form = document.getElementById('fp-product-form');
        const fields = document.getElementById('fp-product-fields');
        const extras = document.getElementById('fp-product-extra-fields');
        const error = document.getElementById('fp-product-error');
        const loading = document.getElementById('fp-product-loading');
        const save = document.getElementById('fp-product-save');
        const status = document.getElementById('fp-product-status');
        const sourceURL = new URL(opener.dataset.productUrl, location.href);
        const meta = document.querySelector('meta[name="fpa-empresa"]');
        let busy = false, loaded = false, lookupCode = null, saved = false;
        // El precio de venta se escribe CON IVA: `precio_con_iva` si el formulario lo trae, si no `pvp` (contrato «precios con IVA»).
        const essentials = ['name', 'code', 'category', 'pvp', 'precio_con_iva', 'tarifa_iva', 'inventoried'];
        const salePrice = () => form.elements.namedItem('precio_con_iva') || form.elements.namedItem('pvp');
        function note(text) { status.textContent = text; status.hidden = false; }
        function failure(text) { error.textContent = text; error.hidden = false; error.focus(); }
        function working(value) {
            busy = value; save.disabled = value;
            form.setAttribute('aria-busy', String(value));
            dialog.querySelectorAll('.fp-product-close').forEach(b => b.disabled = value);
        }
        function stockNote() {
            const stock = form.elements.namedItem('inventoried');
            const cost = form.elements.namedItem('price'), price = salePrice();
            if (price && cost) price.min = String(Math.max(0.01, Number(cost.value) || 0));
            document.getElementById('fp-product-stock-note').hidden = !stock || !stock.checked;
            save.textContent = lookupCode ? 'Comprobar producto guardado' :
                exigeExistencias && stock && stock.checked ? 'Guardar producto' : 'Guardar y añadir a la ' + doc;
        }
        function clearErrors() {
            error.hidden = true;
            form.querySelectorAll('.fp-field-error').forEach(e => e.remove());
            form.querySelectorAll('[aria-invalid]').forEach(e => {e.removeAttribute('aria-invalid'); e.classList.remove('is-invalid'); e.removeAttribute('aria-describedby');});
        }
        function showErrors(errors) {
            if (!errors || typeof errors !== 'object' || Array.isArray(errors)) { failure(String(errors || 'No se pudo guardar el producto.')); return; }
            let first = null, general = [];
            Object.entries(errors).forEach(([name, messages]) => {
                const input = form.elements.namedItem(name);
                const text = Array.isArray(messages) ? messages.join(' ') : String(messages);
                if (!input || !input.closest) { general.push(text); return; }
                const message = document.createElement('div'); message.className = 'invalid-feedback fp-field-error'; message.id = 'fp-error-' + input.id; message.textContent = text;
                input.closest('.form-group').append(message); input.setAttribute('aria-invalid', 'true'); input.setAttribute('aria-describedby', message.id); input.classList.add('is-invalid');
                if (input.closest('details')) input.closest('details').open = true;
                if (!first) first = input;
            });
            if (general.length) failure(general.join(' '));
            else { failure('Revisa los campos indicados. Tu ' + doc + ' sigue abierta.'); if (first) first.focus(); }
        }
        // Cada petición dice para qué empresa se armó la pantalla (X-FPA-Empresa, core/tenancy/pestanas.py): si la empresa
        // activa cambió en otra pestaña, el servidor responde 409 y no crea ni muestra nada de la otra empresa.
        async function request(url, options) {
            const controller = new AbortController(); const timer = setTimeout(() => controller.abort(), 20000);
            const headers = Object.assign({}, options.headers);
            if (meta && meta.content) headers['X-FPA-Empresa'] = meta.content;
            try { return await fetch(url, {...options, headers:headers, credentials:'same-origin', signal:controller.signal}); }
            finally { clearTimeout(timer); }
        }
        // Texto del servidor si rechazó la petición porque la empresa activa ya es otra; null en cualquier otro caso.
        async function otraEmpresa(response) {
            if (response.status !== 409) return null;
            try { const body = await response.clone().json(); return body && body.codigo === 'empresa_cambiada' ? String(body.error) : null; }
            catch (_) { return null; }
        }
        async function loadForm() {
            loading.hidden = false; form.hidden = true; clearErrors(); working(true);
            try {
                const response = await request(sourceURL, {method:'GET'});
                const cambio = await otraEmpresa(response);
                if (cambio) throw new Error(cambio + ' No se ha creado ningún producto.');
                if (!response.ok || response.redirected || new URL(response.url).pathname !== sourceURL.pathname) throw new Error('No se pudo abrir el formulario. Comprueba tu sesión y el permiso para crear productos.');
                const html = new DOMParser().parseFromString(await response.text(), 'text/html');
                const original = html.getElementById('frmForm'); const context = html.getElementById('fp-product-context');
                if (!original || !context || context.dataset.company !== empresa) throw new Error('La empresa activa cambió o el formulario no está disponible. No se ha creado ningún producto.');
                fields.replaceChildren(); extras.replaceChildren();
                original.querySelectorAll('input[type=hidden]').forEach(input => fields.append(input.cloneNode(true)));
                original.querySelectorAll('.card-body .form-group').forEach(group => {
                    const copy = group.cloneNode(true); const control = copy.querySelector('input,select,textarea');
                    if (!control) return;
                    copy.querySelectorAll('script').forEach(e => e.remove());
                    copy.querySelectorAll('[id]').forEach(e => e.id = 'fp-quick-' + e.id);
                    copy.querySelectorAll('label[for]').forEach(e => e.htmlFor = 'fp-quick-' + e.htmlFor);
                    // La ayuda del campo (p. ej. «Precio de venta (con IVA)») sigue enlazada a su texto, que también cambió de id.
                    copy.querySelectorAll('[aria-describedby]').forEach(e => e.setAttribute('aria-describedby',
                        e.getAttribute('aria-describedby').split(/\s+/).filter(Boolean).map(i => 'fp-quick-' + i).join(' ')));
                    copy.querySelectorAll('[autofocus]').forEach(e => e.removeAttribute('autofocus'));
                    // Selects nativos: no se ejecutan los scripts de la página descargada.
                    copy.querySelectorAll('.select2').forEach(e => e.classList.remove('select2'));
                    if (['name','code'].includes(control.name)) control.minLength = 2;
                    if (['price','pvp','precio_con_iva'].includes(control.name)) {
                        control.type = 'number'; control.inputMode = 'decimal'; control.step = '0.01';
                        control.min = control.name === 'price' ? '0' : '0.01';
                        control.max = control.name === 'precio_con_iva' ? '999999.99' : '1000000';   // el máximo del servidor
                    }
                    if (control.name === 'inventoried') copy.querySelector('label').textContent = 'Controlar existencias de este producto';
                    (essentials.includes(control.name) ? fields : extras).append(copy);
                });
                if (!form.elements.namedItem('csrfmiddlewaretoken') || !form.elements.namedItem('code')) throw new Error('No se recibieron los campos necesarios. Cierra y vuelve a intentarlo.');
                form.elements.namedItem('name').value = buscador ? buscador.value.trim() : '';
                loaded = true; form.hidden = false; stockNote(); form.elements.namedItem('name').focus();
            } catch (e) { failure(e.message || 'No se pudo cargar el formulario. Tu ' + doc + ' se conserva.'); }
            finally { loading.hidden = true; working(false); }
        }
        async function retrieveProduct() {
            const data = new FormData(); data.set('action','search_product_code'); data.set('code',lookupCode);
            const csrf = document.querySelector('#frmForm [name=csrfmiddlewaretoken]').value;
            const response = await request(location.pathname, {method:'POST',body:data,headers:{'X-CSRFToken':csrf}});
            if (!response.ok || response.redirected) throw new Error('No pudimos consultar el producto. Tu ' + doc + ' se conserva; compruébalo de nuevo.');
            const product = await response.json();
            if (!product.id || product.code !== lookupCode || product.error) throw new Error(saved ? 'El producto se guardó, pero no pudimos recuperarlo. Compruébalo de nuevo, sin repetir el alta.' : 'No pudimos confirmar el registro. Revisa el catálogo antes de intentar crear otro producto con el mismo código.');
            if (!saved) {
                // Una respuesta de guardado perdida no prueba que este registro lo haya creado esta petición.
                note('Encontramos un producto con ese código. Búscalo y revisa sus datos antes de agregarlo. No repetimos el guardado.');
                if (buscador) buscador.value = product.code;
            } else if (exigeExistencias && product.inventoried && Number(product.stock) <= 0) {
                note('Producto creado: ' + product.name + '. No se añadió porque no tiene existencias. Registra su entrada en Bodega antes de venderlo. Los datos de esta ' + doc + ' se conservan.');
            } else if (opciones.agregar(product) === false) {
                // La pantalla no lo aceptó (p. ej. la cotización ya tiene el máximo de líneas) y ya dijo por qué.
                note('Producto creado: ' + product.name + '. Quedó en el catálogo, pero no se añadió a esta ' + doc + '.');
            } else {
                note('Producto creado y añadido: ' + product.name + '. ' + textoAgregado);
                if (buscador) buscador.value = '';
            }
            lookupCode = null; saved = false; loaded = false; dialog.close(); opener.focus();
        }
        opener.addEventListener('click', () => {
            dialog.showModal();
            if (!loaded) loadForm();
            else {stockNote(); form.elements.namedItem('name').focus();}
        });
        dialog.querySelectorAll('.fp-product-close').forEach(b => b.addEventListener('click', () => {if (!busy) dialog.close();}));
        dialog.addEventListener('cancel', e => {if (busy) e.preventDefault();});
        form.addEventListener('change', stockNote);
        form.addEventListener('invalid', e => {const section = e.target.closest('details'); if (section) section.open = true;}, true);
        form.addEventListener('submit', async e => {
            e.preventDefault(); if (busy) return; clearErrors(); working(true);
            try {
                if (lookupCode) {await retrieveProduct(); return;}
                const code = form.elements.namedItem('code').value.trim();
                // Comprobación orientativa; las restricciones del servidor siguen siendo obligatorias.
                for (const pattern of ['code', 'pattern']) {
                    const check = new FormData(form); check.set('action','validate_data'); check.set('pattern',pattern);
                    const answer = await request(sourceURL, {method:'POST',body:check});
                    const cambio = await otraEmpresa(answer);
                    if (cambio) throw new Error(cambio + ' No se envió el alta.');
                    if (!answer.ok || answer.redirected) throw new Error('No se pudo validar el producto. Revisa tu sesión y vuelve a intentar. No se envió el alta.');
                    const validation = await answer.json();
                    if (validation.valid === false) {
                        showErrors(pattern === 'code' ? {code:['Este código ya existe. Busca el producto en el catálogo.']} : {name:['Ya existe un producto con este nombre en la categoría.']}); return;
                    }
                    if (validation.valid !== true) throw new Error('No se pudo validar el producto. No se envió el alta.');
                }
                let response, result;
                try {
                    response = await request(sourceURL, {method:'POST',body:new FormData(form)});
                    if (response.redirected || !response.headers.get('content-type')?.includes('application/json')) throw new Error('Respuesta inesperada');
                    result = await response.json();
                } catch (_) {
                    lookupCode = code; failure('No se pudo confirmar el guardado. No lo repetiremos: usa «Comprobar producto guardado» para consultar el código. Tu ' + doc + ' se conserva.'); return;
                }
                if (result && result.error) {showErrors(result.error); return;}
                if (!response.ok || !result || typeof result !== 'object' || Array.isArray(result) || Object.keys(result).length) {
                    lookupCode = code; failure('No se pudo confirmar el guardado. Comprueba el producto antes de repetir el alta.'); return;
                }
                saved = true; lookupCode = code; await retrieveProduct();
            } catch (e) {failure(e.message || 'No se pudo consultar el producto guardado.');}
            finally {working(false); stockNote();}
        });
        return true;
    }

    return {iniciar: iniciar};
}());
