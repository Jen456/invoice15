/* Ayuda de las pruebas de las pantallas del paquete U5 (mayor.test.cjs y asientos.test.cjs): carga una pantalla del
   recorrido contable sin navegador, con su plantilla DE VERDAD (el bloque fp_contenido de
   core/contabilidad/templates/contabilidad/<pagina>.html, leído y convertido en un árbol mínimo), el cliente común DE
   VERDAD (static/contabilidad/js/api.js: pintarErrores, avisar, ocupado, nodo, formato, clavero) sobre un `fetch` de
   mentira que responde lo que diga cada prueba, la lógica común de la pantalla (FpMayor, FpAsientos, FpLibro) y su
   guion. Así se comprueba que el guion encuentra en la plantilla todo lo que busca, que los errores van a su campo y a
   su fila, y lo que queda a la vista. No es un navegador: el árbol solo sabe lo que usan estas pantallas (atributos,
   texto, valores de los controles, eventos, `querySelector` con selectores simples y descendientes). */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const RAIZ = path.join(__dirname, '../..');
const JS = path.join(RAIZ, 'static/contabilidad/js');
const PLANTILLAS = path.join(RAIZ, 'core/contabilidad/templates/contabilidad');
const C = require(path.join(JS, 'api.js'));
const VACIOS = new Set(['input', 'br', 'img', 'meta', 'link', 'hr', 'source', 'col']);

class Texto {
    constructor(texto) { this.nodeType = 3; this.texto = String(texto); this.parentNode = null; }
    get textContent() { return this.texto; }
    set textContent(t) { this.texto = String(t); }
}

class Elemento {
    constructor(etiqueta, documento) {
        this.nodeType = 1;
        this.tagName = etiqueta.toUpperCase();
        this.etiqueta = etiqueta.toLowerCase();
        this.atributos = {};
        this.hijos = [];
        this.parentNode = null;
        this.oyentes = {};
        this.documento = documento;
        this.hidden = false;
        this.disabled = false;
        this.checked = false;
        this._valor = undefined;
        const yo = this;
        this.classList = {
            add(c) { const s = new Set(yo.className.split(/\s+/).filter(Boolean)); s.add(c); yo.className = [...s].join(' '); },
            remove(c) { yo.className = yo.className.split(/\s+/).filter(x => x && x !== c).join(' '); },
            contains(c) { return yo.className.split(/\s+/).includes(c); }
        };
    }
    get className() { return this.atributos.class || ''; }
    set className(v) { this.atributos.class = String(v); }
    get id() { return this.atributos.id || ''; }
    get firstChild() { return this.hijos[0] || null; }
    get children() { return this.hijos.filter(h => h.nodeType === 1); }
    get nextSibling() {
        if (!this.parentNode) return null;
        const i = this.parentNode.hijos.indexOf(this);
        return this.parentNode.hijos[i + 1] || null;
    }
    get options() { return this.buscar(e => e.etiqueta === 'option'); }
    get value() {
        if (this.etiqueta === 'select') {
            const ops = this.options;
            if (this._valor !== undefined) return ops.some(o => o.value === this._valor) ? this._valor : '';
            const elegida = ops.find(o => o.getAttribute('selected') !== null);
            return elegida ? elegida.value : (ops[0] ? ops[0].value : '');
        }
        if (this.etiqueta === 'option') return this.atributos.value !== undefined ? this.atributos.value : this.textContent;
        if (this._valor !== undefined) return this._valor;
        if (this.etiqueta === 'textarea') return this.textContent;
        return this.atributos.value || '';
    }
    set value(v) { this._valor = String(v); }
    get textContent() { return this.hijos.map(h => h.textContent).join(''); }
    set textContent(t) { this.hijos.forEach(h => { h.parentNode = null; }); this.hijos = []; if (String(t)) this.appendChild(new Texto(t)); }
    appendChild(hijo) {
        if (hijo.parentNode) hijo.parentNode.removeChild(hijo);
        hijo.parentNode = this;
        this.hijos.push(hijo);
        return hijo;
    }
    append(...hijos) { hijos.forEach(h => this.appendChild(typeof h === 'string' ? new Texto(h) : h)); }
    removeChild(hijo) { const i = this.hijos.indexOf(hijo); if (i !== -1) this.hijos.splice(i, 1); hijo.parentNode = null; return hijo; }
    insertBefore(nuevo, referencia) {
        if (!referencia) return this.appendChild(nuevo);
        if (nuevo.parentNode) nuevo.parentNode.removeChild(nuevo);
        nuevo.parentNode = this;
        this.hijos.splice(this.hijos.indexOf(referencia), 0, nuevo);
        return nuevo;
    }
    setAttribute(nombre, valor) {
        this.atributos[nombre] = String(valor);
        if (nombre === 'hidden') this.hidden = true;
        if (nombre === 'disabled') this.disabled = true;
    }
    getAttribute(nombre) { return nombre in this.atributos ? this.atributos[nombre] : null; }
    removeAttribute(nombre) { delete this.atributos[nombre]; }
    addEventListener(evento, fn) { (this.oyentes[evento] = this.oyentes[evento] || []).push(fn); }
    despachar(tipo) {
        const evento = {type: tipo, target: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }};
        (this.oyentes[tipo] || []).forEach(fn => fn.call(this, evento));
        // Los eventos de los controles suben hasta su raíz (input, change), como en el navegador.
        if (tipo === 'input' || tipo === 'change') {
            let p = this.parentNode;
            while (p) { (p.oyentes[tipo] || []).forEach(fn => fn.call(p, evento)); p = p.parentNode; }
        }
        return evento;
    }
    click() {
        if (this.disabled) return;
        this.despachar('click');
        if (this.etiqueta === 'button' && (this.getAttribute('type') || 'submit') === 'submit') {
            let p = this.parentNode;
            while (p && p.etiqueta !== 'form') p = p.parentNode;
            if (p) p.despachar('submit');
        }
    }
    focus() { this.documento.enfocado = this; }
    reset() { this.buscar(e => ['input', 'textarea', 'select'].includes(e.etiqueta)).forEach(e => { e._valor = undefined; e.checked = false; }); }
    buscar(cumple) {
        return this.hijos.filter(h => h.nodeType === 1).flatMap(h => (cumple(h) ? [h] : []).concat(h.buscar(cumple)));
    }
    querySelectorAll(selector) {
        const grupos = selector.split(',').map(s => partir(s.trim()));
        return this.buscar(e => grupos.some(g => coincide(e, g)));
    }
    querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

// ---------------------------------------------------------------- selectores simples: etiqueta, #id, .clase, [attr], [attr="v"], descendiente

function partir(selector) {
    return selector.split(/\s+/).filter(Boolean).map(function (compuesto) {
        const parte = {etiqueta: null, id: null, clases: [], atributos: []};
        const re = /^([a-zA-Z][\w-]*)|#([\w-]+)|\.([\w-]+)|\[([\w-]+)(?:="([^"]*)")?\]/g;
        let m;
        while ((m = re.exec(compuesto)) !== null) {
            if (m[1]) parte.etiqueta = m[1].toLowerCase();
            else if (m[2]) parte.id = m[2];
            else if (m[3]) parte.clases.push(m[3]);
            else parte.atributos.push([m[4], m[5]]);
            if (m[0] === '') break;
        }
        return parte;
    });
}

function cumpleParte(e, parte) {
    if (parte.etiqueta && e.etiqueta !== parte.etiqueta) return false;
    if (parte.id && e.id !== parte.id) return false;
    if (parte.clases.some(c => !e.classList.contains(c))) return false;
    return parte.atributos.every(([n, v]) => {
        const actual = e.getAttribute(n);
        if (n === 'hidden') return e.hidden;
        return actual !== null && (v === undefined || actual === v);
    });
}

function coincide(e, partes) {
    if (!cumpleParte(e, partes[partes.length - 1])) return false;
    let i = partes.length - 2, p = e.parentNode;
    while (i >= 0 && p) {
        if (cumpleParte(p, partes[i])) i--;
        p = p.parentNode;
    }
    return i < 0;
}

// ---------------------------------------------------------------- la plantilla

/* El bloque fp_contenido de la plantilla, sin las etiquetas de Django, como árbol. */
function plantilla(nombre, documento) {
    const fuente = fs.readFileSync(path.join(PLANTILLAS, nombre + '.html'), 'utf8');
    const desde = fuente.indexOf('{% block fp_contenido %}') + '{% block fp_contenido %}'.length;
    const hasta = fuente.lastIndexOf('{% endblock %}');
    const html = fuente.slice(desde, hasta).replace(/\{#[\s\S]*?#\}/g, '').replace(/\{\{[^}]*\}\}/g, '/contabilidad/asientos/')
        .replace(/\{%[^%]*%\}/g, '');
    const raiz = new Elemento('div', documento);
    const pila = [raiz];
    const re = /<!--[\s\S]*?-->|<\/([a-zA-Z][\w-]*)\s*>|<([a-zA-Z][\w-]*)((?:\s+[^\s=>]+(?:="[^"]*")?)*)\s*\/?>|([^<]+)/g;
    let m;
    while ((m = re.exec(html)) !== null) {
        if (m[1]) {
            while (pila.length > 1 && pila[pila.length - 1].etiqueta !== m[1].toLowerCase()) pila.pop();
            if (pila.length > 1) pila.pop();
        } else if (m[2]) {
            const e = new Elemento(m[2], documento);
            const atributos = /([^\s=]+)(?:="([^"]*)")?/g;
            let a;
            while ((a = atributos.exec(m[3] || '')) !== null) {
                e.setAttribute(a[1], a[2] === undefined ? '' : a[2].replace(/&amp;/g, '&'));
                if (a[1] === 'checked') e.checked = true;
            }
            pila[pila.length - 1].appendChild(e);
            if (!VACIOS.has(e.etiqueta)) pila.push(e);
        } else if (m[4] && m[4].trim()) {
            pila[pila.length - 1].appendChild(new Texto(m[4].replace(/\s+/g, ' ')));
        }
    }
    // Acceso por nombre a los controles de cada formulario (formulario.desde), como HTMLFormElement.
    raiz.buscar(e => e.etiqueta === 'form').forEach(function (form) {
        form.buscar(e => e.getAttribute('name') !== null).forEach(function (control) {
            const nombre = control.getAttribute('name');
            if (!(nombre in form)) Object.defineProperty(form, nombre, {value: control, configurable: true});
        });
    });
    return raiz;
}

// ---------------------------------------------------------------- la pantalla

/* Carga la pantalla `codigo` con `busqueda` (location.search), `pagina` (lo que la página recibe del servidor: funciones,
   acceso…) y `responder({metodo, ruta, consulta, cuerpo})` → `{estado, datos}` (JSON) o `{estado, html}`. Devuelve
   `{raiz, $, $$, pedidos, ventana, mensaje, recargas}`. */
function pantalla(codigo, contenedor, guiones, {busqueda = '', pagina = {}, responder}) {
    const documento = {cookie: 'csrftoken=token-de-prueba', enfocado: null};
    const cuerpo = new Elemento('body', documento);
    const mensaje = new Elemento('div', documento);
    mensaje.setAttribute('id', 'fpContableMensaje');
    mensaje.hidden = true;
    cuerpo.appendChild(mensaje);
    const raiz = plantilla(codigo, documento);
    raiz.hijos.slice().forEach(h => cuerpo.appendChild(h));
    documento.createElement = etiqueta => new Elemento(etiqueta, documento);
    documento.createTextNode = texto => new Texto(texto);
    documento.getElementById = id => cuerpo.querySelector('#' + id);
    documento.querySelector = s => cuerpo.querySelector(s);
    const pedidos = [];
    let recargas = 0;
    async function falsoFetch(url, peticion) {
        const [ruta, consulta = ''] = url.split('?');
        const pedido = {metodo: peticion.method, ruta: ruta.replace('/contabilidad/api/', ''),
            consulta: Object.fromEntries(new URLSearchParams(consulta)),
            cuerpo: peticion.body ? JSON.parse(peticion.body) : null, cabeceras: peticion.headers};
        pedidos.push(pedido);
        const r = (await responder(pedido)) || {estado: 404, datos: {error: 'No existe.', codigo: 'no_existe'}};
        const json = r.datos !== undefined;
        return {status: r.estado, redirected: !!r.redirigida,
            headers: {get: () => (json ? 'application/json' : 'text/html')},
            json: async () => r.datos};
    }
    const fp = C.crear({fetch: falsoFetch, document: documento,
        pagina: Object.assign({empresa: 7, api: '/contabilidad/api/', clave_sugerida: 'clave-sugerida-0001', parametros: {},
            paginas: {mayor: '/contabilidad/mayor/', balance: '/contabilidad/balance/', diario: '/contabilidad/diario/',
                asiento: '/contabilidad/diario/{id}/', asientos: '/contabilidad/asientos/', asiento_nuevo: '/contabilidad/asientos/nuevo/',
                cartera: '/contabilidad/apertura/cartera/', apertura: '/contabilidad/apertura/', cuentas: '/contabilidad/cuentas/'}},
        pagina),
        esperar: async () => {}, recargar: () => { recargas++; }});
    const ventana = {FpContable: fp, url: null, location: {search: busqueda, pathname: '/' + codigo + '/'},
        history: {replaceState: (estado, titulo, url) => { ventana.url = url; ventana.location.search = url.slice(url.indexOf('?')); }}};
    guiones.forEach(function (nombre) {
        const modulo = require(path.join(JS, nombre));
        ventana[{'mayor_comun.js': 'FpMayor', 'asientos_comun.js': 'FpAsientos', 'libro_comun.js': 'FpLibro'}[nombre]] = modulo;
    });
    vm.runInNewContext(fs.readFileSync(path.join(JS, codigo + '.js'), 'utf8'),
        {window: ventana, document: documento, URLSearchParams, console});
    const dentro = cuerpo.querySelector('#' + contenedor);
    return {raiz: dentro, $: s => dentro.querySelector(s), $$: s => dentro.querySelectorAll(s), pedidos, ventana, mensaje,
        get recargas() { return recargas; }, documento};
}

async function sinPendientes() {
    for (let i = 0; i < 40; i++) await new Promise(listo => setImmediate(listo));
}

/* Escribe en un control (valor + evento input), como una persona. */
function escribir(control, valor) {
    control.value = valor;
    control.despachar('input');
    control.despachar('change');
}

module.exports = {pantalla, sinPendientes, escribir, Elemento, plantilla, C};
