/* Cliente común de las pantallas del recorrido contable (static/contabilidad/js/api.js). `node --test tests/frontend/`.
   Sin navegador: un fetch simulado, el FormData de Node y un DOM mínimo (solo lo que el cliente usa). */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {crear, clasificar, formato, listaDeErrores, TEXTOS} = require('../../static/contabilidad/js/api.js');

// ---------------------------------------------------------------- ayudas

function respuesta(estado, cuerpo, opciones = {}) {
    const esJson = opciones.tipo === undefined ? typeof cuerpo === 'object' : opciones.tipo.includes('json');
    const tipo = opciones.tipo === undefined ? (esJson ? 'application/json' : 'text/html; charset=utf-8') : opciones.tipo;
    return {
        status: estado, redirected: !!opciones.redirigida,
        headers: {get: nombre => (nombre.toLowerCase() === 'content-type' ? tipo : null)},
        json: async () => {
            if (typeof cuerpo === 'string') return JSON.parse(cuerpo);
            return cuerpo;
        }
    };
}

/* Cliente con un fetch que responde, en orden, lo que hay en `respuestas` (una función = se llama con la petición) y
   anota cada petición en `peticiones`. */
function cliente(respuestas, extra = {}) {
    const peticiones = [], esperas = [];
    const cola = Array.isArray(respuestas) ? respuestas.slice() : [respuestas];
    const fp = crear(Object.assign({
        pagina: {empresa: 7, api: '/contabilidad/api/', clave_sugerida: 'sugerida0123456789',
            paginas: {asiento: '/contabilidad/diario/{id}/', mayor: '/contabilidad/mayor/'}},
        document: {cookie: 'otra=1; csrftoken=galleta%3D123; mas=2'},
        fetch: async (url, opciones) => {
            peticiones.push({url, ...opciones});
            const siguiente = cola.length > 1 ? cola.shift() : cola[0];
            if (siguiente instanceof Error) throw siguiente;
            return typeof siguiente === 'function' ? siguiente(url, opciones) : siguiente;
        },
        FormData: FormData,
        azar: bytes => { for (let i = 0; i < bytes.length; i++) bytes[i] = (i * 37 + peticiones.length * 11 + esperas.length) % 256; return bytes; },
        esperar: async ms => { esperas.push(ms); }
    }, extra));
    return {fp, peticiones, esperas};
}

// ---------------------------------------------------------------- empresa, CSRF y cuerpo

test('toda petición lleva la empresa de la pestaña en la consulta', async () => {
    const {fp, peticiones} = cliente(respuesta(200, {asientos: []}));
    const r = await fp.leer('diario/', {desde: '2026-01-01', hasta: '2026-01-31', tipo: '', cuenta: null, empresa: 99});
    assert.equal(r.ok, true);
    assert.deepEqual(r.datos, {asientos: []});
    assert.equal(peticiones[0].url, '/contabilidad/api/diario/?desde=2026-01-01&hasta=2026-01-31&empresa=7');
    assert.equal(peticiones[0].method, 'GET');
    assert.equal(peticiones[0].credentials, 'same-origin');
    assert.equal(peticiones[0].body, undefined);
    assert.equal(peticiones[0].headers['X-CSRFToken'], undefined); // un GET no lo necesita
    assert.equal(fp.url('/contabilidad/kardex/exportar/', {producto: 3}), '/contabilidad/kardex/exportar/?producto=3&empresa=7');
    assert.equal(fp.url('cuentas/', {q: 'caja & bancos'}), '/contabilidad/api/cuentas/?q=caja%20%26%20bancos&empresa=7');
});

test('un envío JSON repite la empresa en el cuerpo y manda el CSRF de la cookie', async () => {
    const {fp, peticiones} = cliente(respuesta(201, {cuenta: {id: 1}, repetido: false}));
    const r = await fp.enviar('cuentas/', {codigo: '1.1.01', nombre: 'Caja', empresa: 99});
    assert.equal(r.ok, true);
    assert.equal(r.estado, 201);
    const p = peticiones[0];
    assert.equal(p.url, '/contabilidad/api/cuentas/?empresa=7');
    assert.equal(p.method, 'POST');
    assert.equal(p.headers['Content-Type'], 'application/json');
    assert.equal(p.headers['X-CSRFToken'], 'galleta=123'); // leído de la cookie, decodificado
    assert.deepEqual(JSON.parse(p.body), {codigo: '1.1.01', nombre: 'Caja', empresa: 7}); // la de la pestaña, no la enviada
});

test('el CSRF se lee al enviar, no al cargar, y cae al campo oculto si no hay cookie', async () => {
    const documento = {cookie: 'csrftoken=primera', querySelector: () => ({value: 'del-campo'})};
    const {fp, peticiones} = cliente(respuesta(200, {}), {document: documento});
    await fp.enviar('apertura/3/validar/', {version: 1});
    documento.cookie = 'csrftoken=rotada'; // se inició sesión en otra pestaña
    await fp.enviar('apertura/3/validar/', {version: 1});
    documento.cookie = '';
    await fp.enviar('apertura/3/validar/', {version: 1});
    assert.deepEqual(peticiones.map(p => p.headers['X-CSRFToken']), ['primera', 'rotada', 'del-campo']);
});

test('un PATCH va en JSON con su versión', async () => {
    const {fp, peticiones} = cliente(respuesta(200, {cuenta: {id: 4, version: 3}}));
    await fp.enviar('cuentas/4/', {version: 2, nombre: 'Caja chica'}, {metodo: 'PATCH'});
    assert.equal(peticiones[0].method, 'PATCH');
    assert.deepEqual(JSON.parse(peticiones[0].body), {version: 2, nombre: 'Caja chica', empresa: 7});
});

test('un archivo va como FormData con empresa y clave, sin Content-Type propio', async () => {
    const {fp, peticiones} = cliente(respuesta(201, {lote: {id: 9}}));
    const archivo = new Blob(['codigo,nombre\n1,ACTIVO\n'], {type: 'text/csv'});
    const clavero = fp.clavero('clave-del-formulario');
    const r = await fp.subir('apertura/3/importar/', {archivo: archivo, tipo: 'saldos', descripcion: null, empresa: 99,
        clave: 'se-ignora'}, {clavero});
    assert.equal(r.ok, true);
    const p = peticiones[0];
    assert.equal(p.url, '/contabilidad/api/apertura/3/importar/?empresa=7');
    assert.equal(p.method, 'POST');
    assert.ok(p.body instanceof FormData);
    assert.equal(p.headers['Content-Type'], undefined); // lo pone el navegador, con su límite
    assert.equal(p.headers['X-CSRFToken'], 'galleta=123');
    assert.deepEqual([...p.body.keys()].sort(), ['archivo', 'clave', 'empresa', 'tipo']);
    assert.equal(p.body.get('empresa'), '7');
    assert.equal(p.body.get('clave'), 'clave-del-formulario');
    assert.equal(p.body.get('tipo'), 'saldos');
    assert.equal(await p.body.get('archivo').text(), 'codigo,nombre\n1,ACTIVO\n');
    assert.notEqual(clavero.valor, 'clave-del-formulario'); // tras el éxito, clave nueva
});

test('subir admite un FormData ya armado y le fija la empresa de la pestaña', async () => {
    const {fp, peticiones} = cliente(respuesta(201, {}));
    const formulario = new FormData();
    formulario.append('archivo', new Blob(['x']), 'respaldo.pdf');
    formulario.append('descripcion', 'Balance firmado');
    formulario.append('empresa', '99');
    formulario.append('clave', 'del-formulario-0001');
    await fp.subir('apertura/3/respaldos/', formulario);
    const cuerpo = peticiones[0].body;
    assert.deepEqual(cuerpo.getAll('empresa'), ['7']);
    assert.deepEqual(cuerpo.getAll('clave'), ['del-formulario-0001']);
    assert.equal(cuerpo.get('descripcion'), 'Balance firmado');
    assert.equal(cuerpo.get('archivo').name, 'respaldo.pdf');
});

// ---------------------------------------------------------------- respuestas que no son JSON

test('el 413 de nginx no lanza: dice que el envío es demasiado grande', async () => {
    const {fp} = cliente(respuesta(413, '<html><head><title>413 Request Entity Too Large</title></head></html>'));
    const r = await fp.subir('apertura/3/respaldos/', {archivo: new Blob(['x'])});
    assert.deepEqual([r.ok, r.estado, r.tipo, r.texto, r.recargar, r.reintentar], [false, 413, 'grande', TEXTOS.grande, false, false]);
    assert.equal(r.datos, null);
    assert.deepEqual(r.errores, {});
});

test('el 400 de un formulario que Django no pudo leer y el 403 de CSRF llegan en HTML', async () => {
    const {fp} = cliente([respuesta(400, '<h1>Bad Request (400)</h1>'), respuesta(403, '<h1>403 Forbidden</h1><p>CSRF</p>')]);
    const ilegible = await fp.subir('cuentas/importar/', {archivo: new Blob(['x'])});
    assert.deepEqual([ilegible.tipo, ilegible.recargar, ilegible.estado], ['ilegible', true, 400]);
    assert.match(ilegible.texto, /HTTP 400/);
    const csrf = await fp.enviar('cuentas/', {codigo: '1'});
    assert.deepEqual([csrf.tipo, csrf.recargar, csrf.texto], ['csrf', true, TEXTOS.csrf]);
});

test('la redirección al inicio de sesión (o a elegir empresa) pide recargar', async () => {
    const pagina = '<!doctype html><html><body><form action="/login/"></form></body></html>';
    const {fp} = cliente([respuesta(200, pagina, {redirigida: true}), respuesta(200, pagina),
        respuesta(200, {ok: true}, {redirigida: true})]);
    for (const r of [await fp.leer('inicio/'), await fp.leer('inicio/'), await fp.enviar('cuentas/', {})]) {
        assert.deepEqual([r.ok, r.tipo, r.recargar, r.texto], [false, 'sesion', true, TEXTOS.sesion]);
    }
});

test('un 502 en HTML y un fallo de red se pueden reintentar con la misma clave', async () => {
    const {fp, peticiones} = cliente([respuesta(502, '<html>Bad Gateway</html>'), new TypeError('Failed to fetch'),
        respuesta(201, {repetido: true})]);
    const clavero = fp.clavero();
    const clave = clavero.valor;
    const caido = await fp.enviar('cuentas/', {codigo: '1'}, {clavero});
    assert.deepEqual([caido.tipo, caido.reintentar, caido.recargar, caido.estado], ['servidor', true, false, 502]);
    const red = await fp.enviar('cuentas/', {codigo: '1'}, {clavero});
    assert.deepEqual([red.tipo, red.reintentar, red.estado, red.texto], ['red', true, 0, TEXTOS.red]);
    assert.equal(clavero.valor, clave); // ni el 502 ni el corte renuevan la clave
    const hecho = await fp.enviar('cuentas/', {codigo: '1'}, {clavero});
    assert.equal(hecho.ok, true);
    assert.deepEqual(peticiones.map(p => JSON.parse(p.body).clave), [clave, clave, clave]);
    assert.notEqual(clavero.valor, clave);
});

test('un cuerpo que dice ser JSON y no lo es se trata como ilegible', async () => {
    const {fp} = cliente(respuesta(500, '<html>error</html>', {tipo: 'application/json'}));
    const r = await fp.leer('diario/');
    assert.deepEqual([r.ok, r.tipo, r.reintentar], [false, 'servidor', true]);
});

// ---------------------------------------------------------------- 409, 400 y 403 en JSON

test('409 empresa_cambiada y sin_empresa: recargar la empresa activa', () => {
    for (const codigo of ['empresa_cambiada', 'sin_empresa']) {
        const r = clasificar({estado: 409, datos: {error: 'La empresa activa cambió en otra pestaña.', codigo}});
        assert.deepEqual([r.tipo, r.codigo, r.recargar, r.reintentar, r.texto],
            ['empresa', codigo, true, false, 'La empresa activa cambió en otra pestaña.']);
    }
});

test('409 reintentar se repite solo con la misma clave y la misma versión', async () => {
    const cruce = respuesta(409, {error: 'Otra operación usaba los mismos datos.', codigo: 'reintentar'});
    const {fp, peticiones, esperas} = cliente([cruce, cruce, respuesta(200, {apertura: {id: 3, estado: 'confirmada'}})]);
    const clavero = fp.clavero('confirmar-0000001');
    const r = await fp.enviar('apertura/3/confirmar/', {version: 5, revisado: true}, {clavero});
    assert.equal(r.ok, true);
    assert.equal(peticiones.length, 3);
    assert.deepEqual(peticiones.map(p => JSON.parse(p.body)), Array(3).fill({version: 5, revisado: true,
        clave: 'confirmar-0000001', empresa: 7}));
    assert.deepEqual(esperas, [300, 600]);
    assert.notEqual(clavero.valor, 'confirmar-0000001');
});

test('409 reintentar que no cede vuelve como reintentable, sin renovar la clave', async () => {
    const cruce = respuesta(409, {error: 'Otra operación usaba los mismos datos.', codigo: 'reintentar'});
    const {fp, peticiones} = cliente(cruce);
    const clavero = fp.clavero('confirmar-0000002');
    const r = await fp.enviar('apertura/3/confirmar/', {version: 5}, {clavero});
    assert.deepEqual([r.ok, r.tipo, r.reintentar, r.recargar], [false, 'reintentar', true, false]);
    assert.equal(peticiones.length, 3); // el envío y dos reintentos
    assert.equal(clavero.valor, 'confirmar-0000002');
    const sinReintentos = cliente(cruce);
    await sinReintentos.fp.enviar('apertura/3/confirmar/', {version: 5}, {reintentos: 0});
    assert.equal(sinReintentos.peticiones.length, 1);
});

test('409 version trae el recurso actual y 409 estado, los permitidos', () => {
    const version = clasificar({estado: 409, datos: {error: 'Otra persona cambió la apertura.', codigo: 'version',
        apertura: {id: 3, version: 6}}});
    assert.deepEqual([version.tipo, version.recargar, version.reintentar, version.datos.apertura.version],
        ['version', false, false, 6]);
    const estado = clasificar({estado: 409, datos: {error: 'La apertura ya no está en borrador.', codigo: 'estado',
        estado: 'en_revision', permitidos: ['borrador']}});
    assert.deepEqual([estado.tipo, estado.datos.estado, estado.datos.permitidos], ['estado', 'en_revision', ['borrador']]);
    const datos = clasificar({estado: 409, datos: {error: 'Faltan datos.', codigo: 'datos_por_completar',
        faltan: [{codigo: 'plan_cuentas_vacio', texto: 'Crea el plan.', url: '/contabilidad/cuentas/'}]}});
    assert.deepEqual([datos.tipo, datos.datos.faltan[0].url], ['datos', '/contabilidad/cuentas/']);
    const otro = clasificar({estado: 409, datos: {error: 'Esta clave ya se usó.', codigo: 'clave_usada'}});
    assert.deepEqual([otro.tipo, otro.codigo, otro.reintentar], ['conflicto', 'clave_usada', false]);
    const bloqueo = clasificar({estado: 409, datos: {error: 'El debe y el haber no cuadran.',
        codigo: 'apertura_desbalanceada', bloqueos: [{codigo: 'apertura_desbalanceada'}]}});
    assert.deepEqual([bloqueo.tipo, bloqueo.datos.bloqueos.length], ['conflicto', 1]);
});

test('400 con errores por campo, y los 403 de licencia y de permiso', () => {
    const validacion = clasificar({estado: 400, datos: {error: 'Revisa los datos marcados.', codigo: 'validacion',
        errores: {nombre: ['Escribe el nombre.'], 'lineas.2.debe': ['Usa dos decimales.']}}});
    assert.deepEqual([validacion.tipo, validacion.texto, Object.keys(validacion.errores)],
        ['validacion', 'Revisa los datos marcados.', ['nombre', 'lineas.2.debe']]);
    const formato = clasificar({estado: 400, datos: {error: 'El archivo no es un CSV ni un XLSX.', codigo: 'formato'}});
    assert.deepEqual([formato.tipo, formato.codigo, formato.errores], ['validacion', 'formato', {}]);
    const plan = clasificar({estado: 403, datos: {error: 'Tu plan venció.', plan: 'requerido', codigo: 'plan',
        causa: 'licencia'}});
    assert.deepEqual([plan.tipo, plan.recargar], ['licencia', false]);
    const cerrado = clasificar({estado: 403, datos: {error: 'Por anunciar.', plan: 'complemento_contable',
        codigo: 'complemento_pendiente', causa: 'licencia'}});
    assert.equal(cerrado.tipo, 'licencia');
    const permiso = clasificar({estado: 403, datos: {error: 'Tu perfil no cuenta con el permiso necesario.',
        codigo: 'sin_permiso', causa: 'permiso', permisos: ['add_cuenta']}});
    assert.deepEqual([permiso.tipo, permiso.datos.permisos], ['permiso', ['add_cuenta']]);
    const sinEmpresa = clasificar({estado: 403, datos: {error: 'Selecciona una empresa para continuar'}});
    assert.deepEqual([sinEmpresa.tipo, sinEmpresa.codigo, sinEmpresa.recargar], ['acceso', null, true]);
    assert.equal(clasificar({estado: 404, datos: {error: 'No existe.', codigo: 'no_existe'}}).tipo, 'no_existe');
    assert.equal(clasificar({estado: 405, datos: {error: 'Método.', codigo: 'metodo'}}).tipo, 'metodo');
    assert.equal(clasificar({estado: 200, datos: {provisional: true}}).ok, true); // provisional es un aviso, no un error
    assert.equal(clasificar({estado: 418, datos: {}}).texto, TEXTOS.desconocido.replace('{estado}', '418'));
    assert.equal(clasificar({estado: 200, datos: [1, 2]}).tipo, 'sesion'); // un JSON que no es un objeto no es de esta API
});

// ---------------------------------------------------------------- claves

test('la clave tiene el formato que pide el servidor y el clavero la conserva hasta un éxito', async () => {
    const {fp} = cliente([respuesta(400, {error: 'Revisa.', codigo: 'validacion', errores: {nombre: ['x']}}),
        respuesta(201, {})]);
    assert.match(fp.clave(), /^[0-9a-f]{32}$/);
    const clavero = fp.clavero(fp.pagina.clave_sugerida);
    assert.equal(clavero.valor, 'sugerida0123456789');
    await fp.enviar('cuentas/', {nombre: ''}, {clavero});
    assert.equal(clavero.valor, 'sugerida0123456789'); // un error de validación no gasta la clave
    await fp.enviar('cuentas/', {nombre: 'Caja'}, {clavero});
    assert.match(clavero.valor, /^[0-9a-f]{32}$/);
    const otra = clavero.renovar(); // al cambiar el archivo
    assert.equal(clavero.valor, otra);
    const sinAzar = crear({pagina: {empresa: 1}, fetch: async () => respuesta(200, {})});
    assert.match(sinAzar.clave(), /^[0-9a-f]{32}$/);
});

test('las URL de las páginas salen de la tabla de la página', () => {
    const {fp} = cliente(respuesta(200, {}));
    assert.equal(fp.paginaUrl('asiento', {id: 41}), '/contabilidad/diario/41/');
    assert.equal(fp.paginaUrl('mayor', null, {cuenta: 12, desde: '2026-01-01', hasta: ''}),
        '/contabilidad/mayor/?cuenta=12&desde=2026-01-01');
    assert.throws(() => fp.paginaUrl('no_existe'), /Página desconocida/);
    assert.equal(fp.empresa(), '7');
});

// ---------------------------------------------------------------- formato

test('importes: texto con dos decimales, sin coma flotante, y null es pendiente', () => {
    assert.equal(formato.importe('1234567.5'), '1.234.567,50');
    assert.equal(formato.importe('10000.00'), '10.000,00');
    assert.equal(formato.importe('0.00'), '0,00');
    assert.equal(formato.importe('-500.10'), '-500,10');
    assert.equal(formato.importe('999'), '999,00');
    assert.equal(formato.importe('33.335000'), '33,335000'); // un costo unitario conserva sus seis decimales
    assert.equal(formato.importe('99999999999999.99'), '99.999.999.999.999,99'); // sin perder centavos
    assert.equal(formato.importe(null), 'pendiente');
    assert.equal(formato.importe(undefined), 'pendiente');
    assert.equal(formato.importe(''), 'pendiente');
    assert.equal(formato.importe(null, '—'), '—');
    assert.equal(formato.importe('no es un importe'), 'no es un importe');
});

test('importes escritos: se envían con punto y dos decimales, o se rechazan', () => {
    assert.equal(formato.importeEscrito('1234,5'), '1234.50');
    assert.equal(formato.importeEscrito(' 1234.56 '), '1234.56');
    assert.equal(formato.importeEscrito('100'), '100.00');
    assert.equal(formato.importeEscrito('007'), '7.00');
    assert.equal(formato.importeEscrito('0,05'), '0.05');
    assert.equal(formato.importeEscrito(''), ''); // vacío: desconocido, se envía null
    assert.equal(formato.importeEscrito(null), '');
    for (const malo of ['1.234,56', '1,234.56', '12,345', '-5', '1e3', 'abc', '1 000', '0.001', '.5']) {
        assert.equal(formato.importeEscrito(malo), null, malo);
    }
});

test('fechas, instantes y meses sin pasar por la zona horaria del navegador', () => {
    assert.equal(formato.fecha('2025-12-31'), '31/12/2025');
    assert.equal(formato.fecha('2026-01-01T00:30:00-05:00'), '01/01/2026');
    assert.equal(formato.fecha(null), '');
    assert.equal(formato.fecha('', 'sin fecha'), 'sin fecha');
    assert.equal(formato.fecha('ayer'), 'ayer');
    assert.equal(formato.fechaHora('2026-11-16T23:59:11-05:00'), '16/11/2026 23:59'); // en UTC ya sería el día 17
    assert.equal(formato.fechaHora(null, 'nunca'), 'nunca');
    assert.equal(formato.mes('2026-01'), 'enero de 2026');
    assert.equal(formato.mes('2025-12-31'), 'diciembre de 2025');
    assert.equal(formato.mes('2026-13'), '2026-13');
    assert.equal(formato.tamano(1572864), '1,5 MB');
    assert.equal(formato.tamano(8388608), '8 MB');
    assert.equal(formato.tamano(2048), '2 KB');
    assert.equal(formato.tamano(12), '12 bytes');
});

test('instantes del servidor (UTC): la hora y el día de Ecuador, UTC−5, sin la zona del navegador', () => {
    // isoformat() de un datetime de Django (USE_TZ: UTC), como `confirmado_en` en C6-A
    assert.equal(formato.fechaHora('2026-11-14T14:30:03.654056+00:00'), '14/11/2026 09:30');
    assert.equal(formato.fechaHora('2026-11-17T02:15:00+00:00'), '16/11/2026 21:15'); // en Ecuador, aún el día 16
    assert.equal(formato.fechaHora('2026-01-01T03:00:00+00:00'), '31/12/2025 22:00'); // también el mes y el año
    assert.equal(formato.fechaHora('2026-11-14T14:30:03.079Z'), '14/11/2026 09:30'); // un datetime en JsonResponse
    assert.equal(formato.fechaHora('2026-11-14T16:00:00+0130'), '14/11/2026 09:30'); // otra zona: se convierte igual
    assert.equal(formato.fechaHora('2026-11-16 10:02'), '16/11/2026 10:02'); // sin zona: como llega
    assert.equal(formato.fechaHora('ayer'), 'ayer');
    assert.equal(formato.fecha('2026-11-17T02:15:00+00:00'), '16/11/2026'); // el día de un instante, también en Ecuador
    assert.equal(formato.fecha('2026-11-17'), '17/11/2026'); // una fecha no es un instante: no se mueve
});

// ---------------------------------------------------------------- errores por campo (con un DOM mínimo)

test('los errores se separan en campos del formulario y de una fila', () => {
    assert.deepEqual(listaDeErrores({nombre: ['Escribe el nombre.', 'Usa hasta 150 caracteres.'], 'lineas.2.debe': 'Usa dos decimales.',
        'filas.17.codigo': ['Código repetido.'], 'ambitos_no_aplican.0.nota': ['Escribe por qué.'], archivo: ['Elige el archivo.']}), [
        {campo: 'nombre', textos: ['Escribe el nombre.', 'Usa hasta 150 caracteres.'], fila: null},
        {campo: 'lineas.2.debe', textos: ['Usa dos decimales.'], fila: {lista: 'lineas', indice: 2, campo: 'debe'}},
        {campo: 'filas.17.codigo', textos: ['Código repetido.'], fila: {lista: 'filas', indice: 17, campo: 'codigo'}},
        {campo: 'ambitos_no_aplican.0.nota', textos: ['Escribe por qué.'], fila: {lista: 'ambitos_no_aplican', indice: 0, campo: 'nota'}},
        {campo: 'archivo', textos: ['Elige el archivo.'], fila: null}]);
    assert.deepEqual(listaDeErrores(null), []);
});

/* DOM mínimo: elementos con atributos, clases, hijos y un querySelectorAll que entiende lo que usa el cliente
   (etiqueta, .clase, [atributo] y [atributo="valor"], descendiente con espacio y alternativas con coma). */
class Elemento {
    constructor(etiqueta) {
        this.tagName = etiqueta.toUpperCase(); this.atributos = {}; this.hijos = []; this.parentNode = null;
        this.textContent = ''; this.hidden = false; this.disabled = false; this.escuchas = {}; this.enfocado = 0;
        const yo = this;
        this.classList = {
            add: c => { if (!yo.clases().includes(c)) yo.className = (yo.className + ' ' + c).trim(); },
            remove: c => { yo.className = yo.clases().filter(x => x !== c).join(' '); },
            contains: c => yo.clases().includes(c)
        };
        this.className = '';
    }
    clases() { return this.className.split(/\s+/).filter(Boolean); }
    setAttribute(n, v) { this.atributos[n] = String(v); }
    getAttribute(n) { return n in this.atributos ? this.atributos[n] : null; }
    removeAttribute(n) { delete this.atributos[n]; }
    appendChild(h) { h.parentNode = this; this.hijos.push(h); return h; }
    removeChild(h) { this.hijos = this.hijos.filter(x => x !== h); h.parentNode = null; return h; }
    insertBefore(nuevo, referencia) {
        nuevo.parentNode = this;
        const i = referencia ? this.hijos.indexOf(referencia) : -1;
        if (i === -1) this.hijos.push(nuevo); else this.hijos.splice(i, 0, nuevo);
        return nuevo;
    }
    get firstChild() { return this.hijos[0] || null; }
    get nextSibling() { const h = this.parentNode.hijos; return h[h.indexOf(this) + 1] || null; }
    addEventListener(tipo, f) { this.escuchas[tipo] = f; }
    focus() { this.enfocado++; }
    descendientes() { return this.hijos.flatMap(h => (h instanceof Elemento ? [h, ...h.descendientes()] : [])); }
    cumple(simple) {
        const m = /^([a-z]+)?((?:\.[\w-]+)*)((?:\[[^\]]+\])*)$/.exec(simple);
        if (!m) throw new Error('Selector no admitido en la prueba: ' + simple);
        if (m[1] && this.tagName !== m[1].toUpperCase()) return false;
        for (const clase of (m[2] || '').split('.').filter(Boolean)) if (!this.classList.contains(clase)) return false;
        for (const trozo of (m[3] || '').split(']').filter(Boolean)) {
            const [nombre, valor] = trozo.slice(1).split('=');
            const tiene = nombre === 'name' ? this.atributos.name : this.getAttribute(nombre);
            if (tiene === null || tiene === undefined) return false;
            if (valor !== undefined && tiene !== valor.replace(/^"|"$/g, '')) return false;
        }
        return true;
    }
    querySelectorAll(selector) {
        const encontrados = [];
        for (const alternativa of selector.split(',').map(s => s.trim())) {
            const partes = alternativa.split(/\s+/);
            for (const candidato of this.descendientes()) {
                if (!candidato.cumple(partes[partes.length - 1])) continue;
                let antepasado = candidato.parentNode, i = partes.length - 2;
                while (i >= 0 && antepasado && antepasado !== this.parentNode) {
                    if (antepasado.cumple(partes[i])) i--;
                    antepasado = antepasado.parentNode;
                }
                if (i < 0 && !encontrados.includes(candidato)) encontrados.push(candidato);
            }
        }
        return encontrados;
    }
    querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

function documentoDePrueba() {
    const cuerpo = new Elemento('body');
    return {
        cuerpo, cookie: 'csrftoken=x',
        createElement: etiqueta => new Elemento(etiqueta),
        createTextNode: texto => ({textContent: texto, parentNode: null}),
        getElementById: id => cuerpo.descendientes().find(e => e.getAttribute('id') === id) || null,
        querySelector: selector => cuerpo.querySelector(selector)
    };
}

function campo(documento, padre, atributos) {
    const envoltorio = padre.appendChild(documento.createElement('div'));
    const entrada = envoltorio.appendChild(documento.createElement('input'));
    Object.entries(atributos).forEach(([n, v]) => entrada.setAttribute(n, v));
    return entrada;
}

test('pintarErrores marca cada campo, también los de una fila, y devuelve los que no encontraron sitio', () => {
    const documento = documentoDePrueba();
    const {fp} = cliente(respuesta(200, {}), {document: documento});
    const formulario = documento.cuerpo.appendChild(documento.createElement('form'));
    const nombre = campo(documento, formulario, {name: 'nombre'});
    const concepto = campo(documento, formulario, {'data-campo': 'concepto'});
    const tabla = formulario.appendChild(documento.createElement('table'));
    tabla.setAttribute('data-lista', 'lineas');
    const filas = [0, 1, 2].map(n => {
        const fila = tabla.appendChild(documento.createElement('tr'));
        fila.setAttribute('data-fila', n);
        return {debe: campo(documento, fila, {name: 'debe'}), haber: campo(documento, fila, {'data-campo': 'haber'})};
    });
    const sueltos = fp.pintarErrores(formulario, {nombre: ['Escribe el nombre.', 'Usa hasta 150 caracteres.'],
        concepto: ['Escribe el concepto.'], 'lineas.2.debe': ['Usa dos decimales.'], 'lineas.0.haber': ['Importe no válido.'],
        'lineas.9.debe': ['La línea no existe.'], archivo: ['Elige el archivo.']});
    assert.deepEqual(sueltos, ['La línea no existe.', 'Elige el archivo.']);
    for (const marcado of [nombre, concepto, filas[2].debe, filas[0].haber]) {
        assert.equal(marcado.getAttribute('aria-invalid'), 'true');
        assert.ok(marcado.classList.contains('is-invalid'));
        const detalle = marcado.nextSibling;
        assert.equal(detalle.getAttribute('id'), marcado.getAttribute('aria-describedby'));
        assert.ok(detalle.classList.contains('invalid-feedback'));
    }
    assert.equal(nombre.nextSibling.textContent, 'Escribe el nombre. Usa hasta 150 caracteres.');
    assert.equal(filas[2].debe.nextSibling.textContent, 'Usa dos decimales.');
    assert.equal(filas[0].debe.getAttribute('aria-invalid'), null); // la fila 0 solo tiene el error del haber
    assert.equal(filas[1].debe.getAttribute('aria-invalid'), null);
    assert.equal(nombre.enfocado, 1); // el foco, al primer campo marcado
    // Otra pasada quita lo anterior: no se acumulan mensajes.
    assert.deepEqual(fp.pintarErrores(formulario, {nombre: ['Ya existe.']}), []);
    assert.equal(formulario.querySelectorAll('.invalid-feedback').length, 1);
    assert.equal(filas[2].debe.getAttribute('aria-invalid'), null);
    assert.equal(filas[2].debe.getAttribute('aria-describedby'), null);
    fp.quitarErrores(formulario);
    assert.equal(formulario.querySelectorAll('.invalid-feedback').length, 0);
    assert.equal(nombre.classList.contains('is-invalid'), false);
});

test('avisar pinta en la página, con botón de recargar cuando hace falta', () => {
    const documento = documentoDePrueba();
    let recargas = 0;
    const {fp} = cliente(respuesta(200, {}), {document: documento, recargar: () => { recargas++; }});
    const caja = documento.cuerpo.appendChild(documento.createElement('div'));
    caja.setAttribute('id', 'fpContableMensaje');
    caja.hidden = true;
    fp.avisar('Cuenta creada.', 'exito');
    assert.deepEqual([caja.hidden, caja.className, caja.getAttribute('role'), caja.hijos[0].textContent, caja.enfocado],
        [false, 'alert alert-success', 'status', 'Cuenta creada.', 1]);
    const cambiada = clasificar({estado: 409, datos: {error: 'La empresa activa cambió en otra pestaña.', codigo: 'empresa_cambiada'}});
    assert.equal(fp.avisarDe(cambiada), cambiada);
    assert.deepEqual([caja.className, caja.getAttribute('role'), caja.hijos.length], ['alert alert-danger', 'alert', 2]);
    assert.equal(caja.hijos[1].textContent, 'Recargar la empresa activa');
    caja.hijos[1].escuchas.click();
    assert.equal(recargas, 1);
    fp.avisarDe(clasificar({estado: 413, datos: null}), {detalle: ['El respaldo admite hasta 8 MB.']});
    assert.deepEqual([caja.hijos[0].textContent, caja.hijos.length, caja.hijos[1].tagName, caja.hijos[1].hijos[0].textContent],
        [TEXTOS.grande, 2, 'UL', 'El respaldo admite hasta 8 MB.']);
    fp.avisarDe(clasificar({estado: 403, datos: null}));
    assert.equal(caja.hijos[1].textContent, 'Volver a cargar la página');
    assert.equal(fp.avisarDe(clasificar({estado: 200, datos: {}})).ok, true); // un éxito no pinta nada
    fp.avisar('');
    assert.deepEqual([caja.hidden, caja.hijos.length], [true, 0]);
});

test('ocupado desactiva los botones mientras dura el envío y no deja empezar otro', async () => {
    const documento = documentoDePrueba();
    const {fp} = cliente(respuesta(200, {}), {document: documento});
    const formulario = documento.cuerpo.appendChild(documento.createElement('form'));
    const boton = formulario.appendChild(documento.createElement('button'));
    const yaDesactivado = formulario.appendChild(documento.createElement('button'));
    yaDesactivado.disabled = true;
    let soltar;
    const primero = fp.ocupado(formulario, () => new Promise(listo => { soltar = listo; }));
    assert.deepEqual([formulario.getAttribute('aria-busy'), boton.disabled], ['true', true]);
    assert.equal(await fp.ocupado(formulario, async () => 'doble clic'), null); // el segundo no empieza
    soltar('hecho');
    assert.equal(await primero, 'hecho');
    assert.deepEqual([formulario.getAttribute('aria-busy'), boton.disabled, yaDesactivado.disabled], [null, false, true]);
    await assert.rejects(fp.ocupado(formulario, async () => { throw new Error('falló'); }), /falló/);
    assert.deepEqual([formulario.getAttribute('aria-busy'), boton.disabled], [null, false]); // también si la tarea falla
});
