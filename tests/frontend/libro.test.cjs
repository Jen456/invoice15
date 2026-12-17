/* Lógica sin DOM del inicio contable, del libro diario y de la ficha del asiento (static/contabilidad/js/libro_comun.js,
   paquete U3). `node --test tests/frontend/`. Las respuestas son las de la API (GET inicio/, GET diario/, GET diario/<id>/ y
   el reverso de P6), recortadas, con datos ficticios. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const L = require('../../static/contabilidad/js/libro_comun.js');
const {clasificar} = require('../../static/contabilidad/js/api.js');

function asiento(extra = {}) {
    return {id: 3, numero: '2026-000002', fecha: '2026-01-15', tipo: 'manual', concepto: 'Asiento manual de prueba', motivo: 'Prueba',
        origen: null, estado: 'vigente', reversa_de: null, reversado_por: null, totales: {debe: '100.00', haber: '100.00'},
        lineas: [], creado_por: 'prueba', creado_en: '2026-11-18T12:56:56.155961+00:00', huella: 'abc', ...extra};
}

const APERTURA = asiento({id: 1, numero: '2025-000001', fecha: '2025-12-31', tipo: 'apertura', motivo: '',
    origen: {tipo: 'apertura', id: 1, evento: 'confirmacion', numero: null, fecha: null}});
const COBRO = asiento({id: 2, tipo: 'origen', origen: {tipo: 'aplicacion_auxiliar', id: 1, evento: 'registro', numero: null, fecha: null}});
const REVERSO = asiento({id: 5, tipo: 'reverso', estado: 'reverso', reversa_de: {id: 4, numero: '2026-000003'}});
const REVERSADO = asiento({id: 4, estado: 'reversado', reversado_por: {id: 5, numero: '2026-000004'}});

function funciones(reversar, estado = 'disponible') {
    return {diario_mayor: {estado: 'disponible', acciones: {ver: true}},
        asientos_manuales: {estado, acciones: estado === 'disponible'
            ? {ver: true, registrar: reversar, confirmar: reversar, reversar} : {ver: false}}};
}

test('las rutas son las del diario, la integridad, el inicio, las cuentas y el reverso de P6', () => {
    assert.equal(L.ruta('inicio'), 'inicio/');
    assert.equal(L.ruta('diario'), 'diario/');
    assert.equal(L.ruta('asiento', 12), 'diario/12/');
    assert.equal(L.ruta('integridad'), 'integridad/');
    assert.equal(L.ruta('reversar', 12), 'diario/12/reversar/');
    assert.equal(L.ruta('cuentas'), 'cuentas/');
    assert.throws(() => L.ruta('asiento'), /necesita un id/);
    assert.throws(() => L.ruta('borrar', 1), /Ruta desconocida/);
});

test('se reversa desde el diario solo un manual, histórico o ajuste, vigente y sin origen (regla 9 del bloque 3)', () => {
    assert.equal(L.reversable(asiento()), true);
    assert.equal(L.reversable(asiento({tipo: 'historico'})), true);
    assert.equal(L.reversable(asiento({tipo: 'ajuste'})), true);
    for (const a of [APERTURA, COBRO, REVERSO, REVERSADO, asiento({tipo: 'cierre'}),
        asiento({tipo: 'ajuste', origen: {tipo: 'apertura_ajuste', id: 7, evento: 'ajuste', numero: null, fecha: null}}),
        asiento({tipo: 'origen', origen: null}), null]) {
        assert.equal(L.reversable(a), false, JSON.stringify(a && [a.tipo, a.estado, a.origen]));
    }
});

test('el botón pide además la acción reversar del rol, que sin P6, con Consulta o con el plan vencido es falsa', () => {
    assert.equal(L.puedeReversar(funciones(true), asiento()), true);
    assert.equal(L.puedeReversar(funciones(false), asiento()), false);              // Consulta o plan vencido
    assert.equal(L.puedeReversar(funciones(false, 'modulo_pendiente'), asiento()), false);   // sin P6
    assert.equal(L.puedeReversar({}, asiento()), false);
    assert.equal(L.puedeReversar(funciones(true), APERTURA), false);
    assert.equal(L.puedeReversar(funciones(true), COBRO), false);
});

test('la sección «Corregir este asiento»: el botón solo si se puede; si no, por qué, o nada', () => {
    assert.deepEqual(L.accionesDeLaFicha(funciones(true), asiento()), {boton: true, texto: null});
    for (const a of [APERTURA, COBRO, REVERSO, REVERSADO]) {
        assert.deepEqual(L.accionesDeLaFicha(funciones(true), a), {boton: false, texto: L.porQueNoSeReversa(a)}, a.tipo);
    }
    assert.match(L.accionesDeLaFicha(funciones(true), APERTURA).texto, /apertura contable/);
    assert.deepEqual(L.accionesDeLaFicha(funciones(false), asiento()), {boton: false, texto: null});   // Consulta, plan vencido
    const sinP6 = {asientos_manuales: {estado: 'modulo_pendiente', texto: 'Los asientos manuales están en construcción.',
        acciones: {ver: false}}};
    assert.deepEqual(L.accionesDeLaFicha(sinP6, asiento()), {boton: false, texto: 'Los asientos manuales están en construcción.'});
    assert.deepEqual(L.accionesDeLaFicha(sinP6, APERTURA), {boton: false, texto: null});
    assert.deepEqual(L.accionesDeLaFicha({}, asiento()), {boton: false, texto: null});
});

test('por qué no se reversa: un texto por caso, y null si se puede', () => {
    assert.equal(L.porQueNoSeReversa(asiento()), null);
    assert.match(L.porQueNoSeReversa(APERTURA), /apertura contable/);
    assert.match(L.porQueNoSeReversa(COBRO), /cartera inicial/);
    assert.match(L.porQueNoSeReversa(REVERSO), /Es un reverso/);
    assert.match(L.porQueNoSeReversa(REVERSADO), /ya está reversado por el asiento N\.º 2026-000004/);
    assert.match(L.porQueNoSeReversa(asiento({tipo: 'cierre'})), /cierre/);
    assert.match(L.porQueNoSeReversa(asiento({tipo: 'ajuste', origen: {tipo: 'apertura_ajuste', id: 7}})), /apertura_ajuste/);
});

test('el reverso envía el motivo tal cual y la fecha solo si se eligió', () => {
    assert.deepEqual(L.datosDelReverso({motivo: 'Error de cuenta', fecha: ''}), {motivo: 'Error de cuenta'});
    assert.deepEqual(L.datosDelReverso({motivo: '', fecha: ' 2026-01-20 '}), {motivo: '', fecha: '2026-01-20'});
    assert.deepEqual(L.datosDelReverso({}), {motivo: ''});
});

test('los rechazos del reverso que son de un campo van al formulario; los demás, a la caja de mensajes', () => {
    const motivo = clasificar({estado: 400, datos: {error: 'Revisa los datos marcados.', codigo: 'validacion',
        errores: {motivo: ['Indica el motivo del reverso.']}}});
    assert.deepEqual(L.erroresDelReverso(motivo), {motivo: ['Indica el motivo del reverso.']});
    const anterior = clasificar({estado: 400, datos: {error: 'El reverso no puede ser anterior al asiento que reversa (15/01/2026).',
        codigo: 'fecha_del_reverso'}});
    assert.deepEqual(L.erroresDelReverso(anterior), {fecha: ['El reverso no puede ser anterior al asiento que reversa (15/01/2026).']});
    const cerrado = clasificar({estado: 409, datos: {error: 'El período 2026-01 está cerrado: usa una fecha de un período abierto.',
        codigo: 'periodo_cerrado'}});
    assert.equal(cerrado.tipo, 'conflicto');
    assert.deepEqual(Object.keys(L.erroresDelReverso(cerrado)), ['fecha']);
    for (const datos of [{error: 'Este asiento ya está reversado.', codigo: 'ya_reversado', reverso: {id: 3, numero: '2026-000002'}},
        {error: 'La empresa activa cambió.', codigo: 'empresa_cambiada'},
        {error: 'El asiento de apertura no se reversa desde el diario.', codigo: 'no_reversable'}]) {
        assert.equal(L.erroresDelReverso(clasificar({estado: 409, datos})), null, datos.codigo);
    }
    assert.equal(L.erroresDelReverso(clasificar({estado: 413, datos: null})), null);
    assert.equal(L.erroresDelReverso(clasificar({estado: 201, datos: {reverso: {}}})), null);
});

test('la consulta del diario sale de la URL sin la empresa y vuelve a la URL sin la página de tamaño', () => {
    assert.deepEqual(L.consultaDesde('?tipo=apertura&desde=2025-12-31&hasta=2025-12-31&empresa=9&otro=1&cuenta='),
        {tipo: 'apertura', desde: '2025-12-31', hasta: '2025-12-31'});
    assert.deepEqual(L.consultaDesde('origen_tipo=aplicacion_auxiliar&origen_id=4&pagina=2'),
        {origen_tipo: 'aplicacion_auxiliar', origen_id: '4', pagina: '2'});
    // Un «%» suelto (enlace roto o editado a mano) no lanza URIError: queda como texto y el resto se lee.
    assert.doesNotThrow(() => L.consultaDesde('?tipo=%&desde=2026-01-01'));
    assert.equal(L.consultaDesde('?tipo=%&desde=2026-01-01').desde, '2026-01-01');
    assert.deepEqual(L.consultaDesde('?origen_tipo=aplicacion%5Fauxiliar&origen_id=4&concepto=a+b&cuenta=+'),
        {origen_tipo: 'aplicacion_auxiliar', origen_id: '4'});
    const consulta = L.consultaDelDiario({desde: '2026-01-01', hasta: '', tipo: 'manual', cuenta: '3'},
        {origen_tipo: undefined, origen_id: '4'}, 2);
    assert.deepEqual(consulta, {desde: '2026-01-01', tipo: 'manual', cuenta: '3', origen_id: '4', pagina: '2', por_pagina: '50'});
    assert.deepEqual(L.consultaDelDiario({}, {}, 1), {por_pagina: '50'});
    assert.equal(L.busquedaDe({desde: '2026-01-01', hasta: '2026-01-31', tipo: 'manual', por_pagina: '50'}),
        '?desde=2026-01-01&hasta=2026-01-31&tipo=manual');
    assert.equal(L.busquedaDe({}), '');
});

test('la paginación dice dónde se está y qué botones valen', () => {
    assert.deepEqual(L.paginas({pagina: 1, por_pagina: 50, total: 120, paginas: 3}),
        {pagina: 1, paginas: 3, anterior: null, siguiente: 2, texto: 'Página 1 de 3 · 120 asientos'});
    assert.deepEqual(L.paginas({pagina: 3, por_pagina: 50, total: 120, paginas: 3}).anterior, 2);
    assert.equal(L.paginas({pagina: 1, por_pagina: 50, total: 1, paginas: 1}).texto, 'Página 1 de 1 · 1 asiento');
    // Más allá de la última (una URL vieja o escrita a mano): «anterior» lleva a la última, no a la 39 de 2.
    assert.deepEqual(L.paginas({pagina: 40, por_pagina: 50, total: 55, paginas: 2}),
        {pagina: 40, paginas: 2, anterior: 2, siguiente: null, texto: 'Página 40 de 2 · 55 asientos'});
});

test('la paginación repite los filtros que aplicó la última respuesta, con el rango que respondió la API', () => {
    assert.deepEqual(L.filtrosAplicados({tipo: 'manual', cuenta: '3', pagina: '2', por_pagina: '50', origen_id: '4'},
        {desde: '2026-11-01', hasta: '2026-11-30'}), {desde: '2026-11-01', hasta: '2026-11-30', tipo: 'manual', cuenta: '3'});
    assert.deepEqual(L.filtrosAplicados({desde: '2026-02-01', hasta: '2026-02-28', por_pagina: '50'},
        {desde: '2026-02-01', hasta: '2026-02-28'}), {desde: '2026-02-01', hasta: '2026-02-28', tipo: '', cuenta: ''});
});

test('las causas de provisional llevan a la página donde se resuelven, si el rol la abre', () => {
    const datos = {causas_detalle: [{codigo: 'inicio_sin_configurar', texto: 'Sin inicio.'},
        {codigo: 'pendientes_de_confirmar', texto: 'Hay borradores.', cantidad: 1},
        {codigo: 'aplicaciones_sin_contabilizar', texto: 'Cobros sin contabilizar.'},
        {codigo: 'motor_pendiente', texto: 'Los documentos todavía no se contabilizan.'}]};
    assert.deepEqual(L.causas(datos, funciones(false, 'modulo_pendiente')).map(c => [c.codigo, c.pagina]),
        [['inicio_sin_configurar', 'apertura'], ['pendientes_de_confirmar', null], ['aplicaciones_sin_contabilizar', null],
            ['motor_pendiente', null]]);
    const todas = {...funciones(true), cartera_inicial: {estado: 'disponible', acciones: {ver: true, cobrar: true}}};
    assert.deepEqual(L.causas(datos, todas).map(c => c.pagina), ['apertura', 'asientos', 'cartera', null]);
    assert.deepEqual(L.causas({}, todas), []);
});

test('rangos y enlaces: el mes de un asiento, el mayor de una cuenta y el asiento inicial del corte', () => {
    assert.deepEqual(L.mesDe('2024-02-10'), {desde: '2024-02-01', hasta: '2024-02-29'});
    assert.deepEqual(L.mesDe('2025-12-31'), {desde: '2025-12-01', hasta: '2025-12-31'});
    assert.equal(L.mesDe('31/12/2025'), null);
    assert.deepEqual(L.consultaDelMayor(4, '2026-01-01', '2026-01-31'), {cuenta: 4, desde: '2026-01-01', hasta: '2026-01-31'});
    assert.deepEqual(L.consultaDelAsientoInicial('2025-12-31'), {tipo: 'apertura', desde: '2025-12-31', hasta: '2025-12-31'});
    assert.deepEqual(L.enlaceDelOrigen(APERTURA.origen), {codigo: 'apertura', consulta: {}});
    assert.deepEqual(L.enlaceDelOrigen(COBRO.origen), {codigo: 'cartera', consulta: {}});
    assert.equal(L.enlaceDelOrigen({tipo: 'venta', id: 3}), null);
    assert.equal(L.textoDelOrigen(COBRO.origen), 'Cobro o pago de la cartera inicial');
    assert.equal(L.textoDelOrigen({tipo: 'venta', numero: '001-001-000000123'}), 'venta · N.º 001-001-000000123');
});

test('tipos, estados, terceros y documentos con su nombre', () => {
    assert.deepEqual(Object.keys(L.TIPOS), ['apertura', 'origen', 'manual', 'ajuste', 'reverso', 'cierre', 'historico']);
    assert.equal(L.tipoDe(COBRO), 'De un documento');
    assert.equal(L.estadoDe(REVERSADO), 'Reversado');
    const linea = {tercero: {tipo: 'cliente', id: null, identificacion: '0900000001', nombre: 'CLIENTE FICTICIO 1'},
        documento: {tipo: 'auxiliar_apertura', id: 1, numero: '001-001-000000001'}};
    assert.equal(L.tercero(linea), 'CLIENTE FICTICIO 1 · 0900000001');
    assert.equal(L.documento(linea), 'Documento de la cartera inicial 001-001-000000001');
    assert.equal(L.tercero({tercero: null}), '');
    assert.equal(L.cuadra({debe: '10.00', haber: '10.00'}), true);
    assert.equal(L.cuadra({debe: '10.00', haber: '9.00'}), false);
});

// ---------------------------------------------------------------- inicio

function inicio(plan, apertura, extra = {}) {
    const disponible = acciones => ({estado: 'disponible', texto: null, acciones, faltan: [], avisos: []});
    const pendiente = texto => ({estado: 'modulo_pendiente', texto, acciones: {ver: false}, faltan: [], avisos: []});
    return {
        etapas: {plan_cuentas: plan, apertura, conciliacion: {estado: 'no_disponible', causa: 'Bancos y conciliación están en construcción.'}},
        acceso: {funciones: {
            plan_cuentas: disponible({ver: true, crear: true, editar: true}),
            importar_cuentas: disponible({ver: true, importar: true, actualizar_nombre: true}),
            apertura: disponible({ver: true, preparar: true, confirmar: true}),
            diario_mayor: disponible({ver: true}),
            cartera_inicial: pendiente('Los cobros… están en construcción.'),
            asientos_manuales: pendiente('El registro de asientos manuales y su reverso están en construcción.'),
            ...extra}},
        pendientes: [], origenes: []};
}
const SIN_PLAN = {estado: 'sin_configurar', cuentas: null, importado_en: null, causa: null};
const CON_PLAN = {estado: 'importado', cuentas: 18, importado_en: '2026-11-10', causa: null};
const estados = datos => L.pasos(datos).map(p => [p.codigo, p.estado]);

test('empresa vacía: el siguiente paso es el plan de cuentas, a mano o importado', () => {
    const pasos = L.pasos(inicio(SIN_PLAN, {estado: 'sin_configurar', fecha: null}));
    assert.deepEqual(pasos.map(p => [p.codigo, p.estado]), [['plan_cuentas', 'siguiente'], ['inicio', 'pendiente'],
        ['saldos', 'pendiente'], ['confirmar', 'pendiente'], ['libro', 'pendiente'], ['operacion', 'pendiente']]);
    assert.deepEqual(pasos[0].enlaces.map(e => e.codigo), ['cuentas', 'cuentas_importar']);
});

test('cada etapa de la apertura mueve el siguiente paso: elegir, saldos, confirmar', () => {
    assert.deepEqual(estados(inicio(CON_PLAN, {estado: 'sin_configurar', fecha: null})).slice(0, 3),
        [['plan_cuentas', 'hecho'], ['inicio', 'siguiente'], ['saldos', 'pendiente']]);
    assert.deepEqual(estados(inicio(CON_PLAN, {estado: 'pendiente', fecha: '2025-12-31'})).slice(1, 4),
        [['inicio', 'hecho'], ['saldos', 'siguiente'], ['confirmar', 'pendiente']]);
    assert.deepEqual(estados(inicio(CON_PLAN, {estado: 'en_revision', fecha: '2025-12-31'})).slice(2, 5),
        [['saldos', 'hecho'], ['confirmar', 'siguiente'], ['libro', 'pendiente']]);
    const plan = L.pasos(inicio(CON_PLAN, {estado: 'pendiente', fecha: '2025-12-31'}))[0];
    assert.equal(plan.texto, '18 cuentas, importado el 10/11/2026.');
});

test('confirmada: el asiento inicial, el diario, el mayor y el balance al corte; la operación posterior según P4 y P6', () => {
    const sin = L.pasos(inicio(CON_PLAN, {estado: 'confirmada', fecha: '2025-12-31'}));
    const libro = sin.find(p => p.codigo === 'libro');
    assert.equal(libro.estado, 'hecho');
    // GET inicio/ no dice si la apertura llevaba saldos: una sin saldos (inicio de actividades) se confirma sin asiento
    // inicial. No se afirma que la confirmación lo registró ni que hubo saldos cargados.
    assert.equal(libro.texto, 'Apertura confirmada al 31/12/2025: si la empresa empezó con saldos, su asiento inicial está '
        + 'en el diario de esa fecha.');
    assert.deepEqual(libro.enlaces[0], {codigo: 'diario', texto: 'Diario del corte',
        consulta: {tipo: 'apertura', desde: '2025-12-31', hasta: '2025-12-31'}});
    assert.equal(sin.find(p => p.codigo === 'saldos').texto, 'Apertura revisada.');
    for (const p of sin) assert.doesNotMatch(p.texto, /registró el asiento inicial|[Ss]aldos (al corte )?cargados/, p.codigo);
    assert.equal(L.pasos(inicio(CON_PLAN, {estado: 'en_revision', fecha: '2025-12-31'})).find(p => p.codigo === 'saldos').texto,
        'Apertura enviada a revisión.');
    assert.ok(libro.enlaces.some(e => e.codigo === 'balance' && e.consulta.desde === '2025-12-31'));
    const operacion = sin.find(p => p.codigo === 'operacion');
    assert.equal(operacion.estado, 'pendiente');
    assert.match(operacion.texto, /en construcción/);
    assert.deepEqual(operacion.enlaces, []);
    const disponible = acciones => ({estado: 'disponible', texto: null, acciones, faltan: [], avisos: []});
    const con = L.pasos(inicio(CON_PLAN, {estado: 'confirmada', fecha: '2025-12-31'}, {
        cartera_inicial: disponible({ver: true, cobrar: true, anular: true}),
        asientos_manuales: disponible({ver: true, registrar: true, confirmar: true, reversar: true})}));
    const despues = con.find(p => p.codigo === 'operacion');
    assert.equal(despues.estado, 'siguiente');
    assert.deepEqual(despues.enlaces.map(e => e.codigo), ['cartera', 'asiento_nuevo', 'asientos']);
    assert.doesNotMatch(despues.texto, /en construcción/);
});

test('Consulta ve los pasos con enlaces para ver, no para hacer', () => {
    const ver = acciones => ({estado: 'disponible', texto: null, acciones, faltan: [], avisos: []});
    const datos = inicio(SIN_PLAN, {estado: 'sin_configurar', fecha: null}, {
        plan_cuentas: ver({ver: true, crear: false, editar: false}),
        importar_cuentas: {estado: 'sin_permiso', texto: 'Tu perfil no cuenta con el permiso necesario.', acciones: {ver: false, importar: false}},
        apertura: ver({ver: true, preparar: false, confirmar: false})});
    const pasos = L.pasos(datos);
    assert.deepEqual(pasos[0].enlaces, [{codigo: 'cuentas', texto: 'Ver el plan de cuentas', consulta: {}}]);
    const conPlan = L.pasos({...datos, etapas: {...datos.etapas, plan_cuentas: CON_PLAN}});
    assert.deepEqual(conPlan[1].enlaces.map(e => e.texto), ['Ver la apertura']);
});

test('sin licencia o sin permiso de la apertura, sus pasos no se dan por hechos ni por pendientes: no disponibles', () => {
    const datos = inicio(CON_PLAN, {estado: 'no_disponible', fecha: null, causa: 'Tu perfil no cuenta con el permiso necesario.'},
        {diario_mayor: {estado: 'sin_permiso', texto: 'Tu perfil no cuenta con el permiso necesario.', acciones: {ver: false}}});
    assert.deepEqual(estados(datos), [['plan_cuentas', 'hecho'], ['inicio', 'no_disponible'], ['saldos', 'no_disponible'],
        ['confirmar', 'no_disponible'], ['libro', 'no_disponible'], ['operacion', 'pendiente']]);
});

test('avisos sin repetir de las funciones que se ven; orígenes consultados sin pendientes', () => {
    const datos = inicio(SIN_PLAN, {estado: 'sin_configurar', fecha: null});
    datos.acceso.funciones.apertura = {estado: 'datos_por_completar', acciones: {ver: false}, avisos: [],
        faltan: [{codigo: 'plan_cuentas_vacio', texto: 'Crea o importa el plan de cuentas.', url: '/contabilidad/cuentas/'}]};
    datos.acceso.funciones.plan_cuentas.avisos = [{codigo: 'cuentas_sin_clase', texto: '2 cuentas sin clase', cantidad: 2,
        url: '/contabilidad/cuentas/'}];
    assert.deepEqual(L.avisos(datos.acceso).map(a => a.codigo), ['cuentas_sin_clase', 'plan_cuentas_vacio']);
    assert.equal(L.abre(datos.acceso, 'apertura'), true);        // le faltan datos: la página abre y dice qué
    assert.equal(L.abre(datos.acceso, 'apertura', 'preparar'), false);
    datos.pendientes = [{origen: 'revision', codigo: 'ventas', titulo: 'Ventas', cantidad: 2, url: '/tributario/revision/'}];
    datos.origenes = ['revision', 'capturas'];
    assert.deepEqual(L.origenesSinPendientes(datos), ['Recibos por completar']);
});

test('las etapas y las comprobaciones del libro con su nombre', () => {
    assert.equal(L.textoDeLaEtapa('plan_cuentas', SIN_PLAN), 'Sin configurar');
    assert.equal(L.textoDeLaEtapa('apertura', {estado: 'en_revision'}), 'En revisión');
    assert.equal(L.textoDeLaEtapa('conciliacion', {estado: 'no_disponible'}), 'No disponible');
    assert.equal(L.textoDeComprobacion({codigo: 'cuadre'}), 'Cada asiento cuadra (debe = haber)');
    assert.equal(L.textoDeComprobacion({codigo: 'nueva'}), 'nueva');
    assert.equal(L.detalleDeComprobacion({asiento: {id: 1, numero: '2026-000001'}, debe: '10.00', haber: '9.00'}),
        'debe: 10.00 · haber: 9.00');
    assert.equal(L.detalleDeComprobacion({vigentes: 2, de_la_apertura_confirmada: null}), 'vigentes: 2 · de la apertura confirmada: null');
});

// ---------------------------------------------------------------- las pantallas, con un documento de mentira
//
// asiento.js y diario.js cargados con `vm.runInNewContext`, sin navegador: un `FpContable` de mentira que apunta lo que
// se pide a la API y responde lo que diga cada prueba, el `FpLibro` de verdad y un documento con solo lo que tocan las
// pantallas (`hidden`, `value`, `textContent`, hijos y `click`). Lo que se comprueba es lo que queda a la vista.

const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const GUIONES = path.join(__dirname, '../../static/contabilidad/js');
const RAICES = {'asiento.js': 'fpAsiento', 'diario.js': 'fpDiario'};
// Lo que las plantillas dejan visible al cargar (lo demás empieza oculto, con `hidden`).
const VISIBLES = ['[data-fp-cargando]'];
const CAMPOS = {'[data-fp-filtros]': ['desde', 'hasta', 'tipo', 'cuenta'], '[data-fp-integridad]': ['anio'],
    '[data-fp-reverso]': ['motivo', 'fecha']};

class Elemento {
    constructor(etiqueta) {
        this.etiqueta = etiqueta;
        this.atributos = {};
        this.hijos = [];
        this.hidden = false;
        this.disabled = false;
        this.value = '';
        this.oyentes = {};
        this.texto = '';
    }
    get firstChild() { return this.hijos[0] || null; }
    get options() { return this.hijos; }
    appendChild(hijo) { this.hijos.push(hijo); return hijo; }
    append(...hijos) { hijos.forEach(h => this.appendChild(h)); }
    removeChild(hijo) { this.hijos.splice(this.hijos.indexOf(hijo), 1); return hijo; }
    set textContent(texto) { this.hijos = []; this.texto = String(texto); }
    get textContent() { return this.texto + this.hijos.map(h => (typeof h === 'string' ? h : h.textContent)).join(''); }
    setAttribute(nombre, valor) { this.atributos[nombre] = String(valor); }
    getAttribute(nombre) { return nombre in this.atributos ? this.atributos[nombre] : null; }
    removeAttribute(nombre) { delete this.atributos[nombre]; }
    addEventListener(evento, fn) { (this.oyentes[evento] = this.oyentes[evento] || []).push(fn); }
    click() { (this.oyentes.click || []).forEach(fn => fn.call(this, {preventDefault() {}, target: this})); }
    focus() {}
    reset() {}
    // Los descendientes que cumplen `cumple`, en orden.
    buscar(cumple) {
        return this.hijos.filter(h => typeof h !== 'string').flatMap(h => (cumple(h) ? [h] : []).concat(h.buscar(cumple)));
    }
}

// El `fp.nodo` de api.js, sobre Elemento.
function nodo(etiqueta, atributos, hijos) {
    const e = new Elemento(etiqueta);
    Object.entries(atributos || {}).forEach(([nombre, valor]) => {
        if (valor === null || valor === undefined || valor === false) return;
        if (nombre === 'text') e.textContent = valor;
        else if (nombre === 'value') e.value = String(valor);
        else if (nombre === 'hidden') e.hidden = !!valor;
        else if (nombre.startsWith('on') && typeof valor === 'function') e.addEventListener(nombre.slice(2), valor);
        else e.setAttribute(nombre, valor === true ? '' : valor);
    });
    (hijos || []).forEach(h => { if (h !== null && h !== undefined && h !== false) e.appendChild(h); });
    return e;
}

/* Carga `guion` con la URL `busqueda`, las `funciones` de la página y `responder(ruta, consulta)` como API. Devuelve
   `{$, pedidos, ventana}`: `$` da el elemento de la plantilla por su selector (siempre el mismo); `pedidos`, cada GET. */
function pantalla(guion, {busqueda = '', funciones: deLaPagina = {}, parametros = {}, responder}) {
    const partes = {};
    const raiz = new Elemento('div');
    raiz.querySelector = selector => {
        if (!partes[selector]) {
            const e = partes[selector] = new Elemento('x');
            e.hidden = !VISIBLES.includes(selector);
            (CAMPOS[selector] || []).forEach(campo => { e[campo] = new Elemento('input'); });
        }
        return partes[selector];
    };
    const mensaje = new Elemento('div');
    const pedidos = [];
    const fp = {
        pagina: {parametros, funciones: deLaPagina, clave_sugerida: 'clave-de-prueba-0001'},
        nodo, formato: {fecha: x => x, fechaHora: x => x, importe: x => x},
        clavero: () => ({}),
        paginaUrl: (codigo, ps, consulta) => `/${codigo}/${JSON.stringify([ps || null, consulta || null])}`,
        leer: async (ruta, consulta = {}) => { pedidos.push({ruta, consulta: {...consulta}}); return responder(ruta, consulta); },
        enviar: async () => ({ok: false, tipo: 'red', texto: 'Sin red.'}),
        avisar: () => mensaje, avisarDe: r => r, pintarErrores: () => [], quitarErrores: () => {},
        ocupado: async (contenedor, tarea) => tarea(),
    };
    const ventana = {FpContable: fp, FpLibro: L, url: null,
        location: {search: busqueda, pathname: '/contabilidad/diario/'},
        history: {replaceState: (estado, titulo, url) => { ventana.url = url; }}};
    const documento = {getElementById: id => (id === 'fpContableMensaje' ? mensaje : id === RAICES[guion] ? raiz : null)};
    vm.runInNewContext(fs.readFileSync(path.join(GUIONES, guion), 'utf8'), {window: ventana, document: documento});
    return {$: selector => raiz.querySelector(selector), pedidos, ventana};
}

async function sinPendientes() {
    for (let i = 0; i < 20; i++) await new Promise(listo => setImmediate(listo));
}

test('la ficha (asiento.js) pinta «Reversar» solo en el asiento que lo admite y con el rol que puede', async () => {
    const sinP6 = {asientos_manuales: {estado: 'modulo_pendiente', texto: 'Los asientos manuales están en construcción.',
        acciones: {ver: false}}};
    // [asiento, funciones, botón visible, texto del porqué (o null), sección visible]
    const casos = [
        [asiento(), funciones(true), true, null, true],
        [APERTURA, funciones(true), false, /apertura contable/, true],
        [COBRO, funciones(true), false, /cartera inicial/, true],
        [REVERSO, funciones(true), false, /Es un reverso/, true],
        [REVERSADO, funciones(true), false, /ya está reversado/, true],
        [asiento(), funciones(false), false, null, false],                 // Consulta o plan vencido
        [APERTURA, funciones(false), false, null, false],
        [asiento(), sinP6, false, /en construcción/, true],              // sin P6 unido
    ];
    for (const [a, deLaPagina, boton, texto, seccion] of casos) {
        const p = pantalla('asiento.js', {parametros: {id: a.id}, funciones: deLaPagina,
            responder: () => ({ok: true, datos: {asiento: a}})});
        await sinPendientes();
        const caso = `${a.tipo}/${a.estado} reversar=${!!deLaPagina.asientos_manuales.acciones.reversar}`;
        assert.equal(p.$('[data-fp-ficha]').hidden, false, caso);
        assert.equal(p.$('[data-fp-botones]').hidden, !boton, caso);
        assert.equal(p.$('[data-fp-acciones]').hidden, !seccion, caso);
        const motivo = p.$('[data-fp-no-reversa]');
        if (texto) {
            assert.equal(motivo.hidden, false, caso);
            assert.match(motivo.textContent, texto, caso);
        } else {
            assert.equal(motivo.hidden, true, caso);
        }
        if (!boton) assert.equal(p.$('[data-fp-reverso]').hidden, true, caso);
    }
});

// GET diario/ de mentira: 55 asientos en dos páginas; más allá de la segunda, ninguno.
function diarioDe(ruta, consulta) {
    if (ruta === 'cuentas/') return {ok: true, datos: {cuentas: []}};
    const pagina = Number(consulta.pagina || 1);
    return {ok: true, datos: {desde: consulta.desde || '2026-11-01', hasta: consulta.hasta || '2026-11-30',
        asientos: pagina <= 2 ? [asiento({id: pagina})] : [], totales: {debe: '1.00', haber: '1.00', asientos: 55},
        provisional: false, causas: [], causas_detalle: [], paginacion: {pagina, por_pagina: 50, total: 55, paginas: 2}}};
}

const delDiario = p => p.pedidos.filter(x => x.ruta === 'diario/').map(x => x.consulta);

test('el diario pasa de página con los filtros de la consulta que se ve, no con lo escrito sin enviar', async () => {
    const p = pantalla('diario.js', {busqueda: '?desde=2026-02-01&hasta=2026-02-28', responder: diarioDe});
    await sinPendientes();
    assert.deepEqual(delDiario(p), [{desde: '2026-02-01', hasta: '2026-02-28', por_pagina: '50'}]);
    const filtros = p.$('[data-fp-filtros]');
    filtros.desde.value = '2026-01-01';   // escrito sin pulsar «Ver asientos»
    filtros.tipo.value = 'manual';
    p.$('[data-fp-siguiente]').click();
    await sinPendientes();
    assert.deepEqual(delDiario(p).at(-1), {desde: '2026-02-01', hasta: '2026-02-28', pagina: '2', por_pagina: '50'});
    assert.equal(filtros.desde.value, '2026-02-01');   // el formulario vuelve a decir lo que se ve
    assert.equal(filtros.tipo.value, '');
    assert.equal(p.ventana.url, '/contabilidad/diario/?desde=2026-02-01&hasta=2026-02-28&pagina=2');
    filtros.hasta.value = '2026-03-31';
    p.$('[data-fp-anterior]').click();
    await sinPendientes();
    assert.deepEqual(delDiario(p).at(-1), {desde: '2026-02-01', hasta: '2026-02-28', por_pagina: '50'});
});

test('más allá de la última página del diario se puede volver: a la primera o, con «anterior», a la última', async () => {
    const p = pantalla('diario.js', {busqueda: '?desde=2026-02-01&hasta=2026-02-28&pagina=40', responder: diarioDe});
    await sinPendientes();
    const vacio = p.$('[data-fp-vacio]');
    assert.equal(vacio.hidden, false);
    assert.match(vacio.textContent, /Esta página ya no tiene asientos/);
    const [primera] = vacio.buscar(e => e.getAttribute('data-fp-primera') !== null);
    assert.ok(primera, 'sin botón para ir a la primera página');
    assert.equal(primera.textContent, 'Ir a la primera página');
    primera.click();
    await sinPendientes();
    assert.deepEqual(delDiario(p).at(-1), {desde: '2026-02-01', hasta: '2026-02-28', por_pagina: '50'});
    const otra = pantalla('diario.js', {busqueda: '?desde=2026-02-01&hasta=2026-02-28&pagina=40', responder: diarioDe});
    await sinPendientes();
    otra.$('[data-fp-anterior]').click();
    await sinPendientes();
    assert.equal(delDiario(otra).at(-1).pagina, '2');
});

test('un «%» suelto en la dirección del diario no deja la página en «Cargando…»', async () => {
    let p;
    assert.doesNotThrow(() => {
        p = pantalla('diario.js', {busqueda: '?desde=2026-01-01&hasta=2026-01-31&tipo=%', responder: diarioDe});
    });
    await sinPendientes();
    assert.equal(delDiario(p).length, 1);
    assert.equal(delDiario(p)[0].desde, '2026-01-01');
    assert.equal(p.$('[data-fp-cargando]').hidden, true);
});
