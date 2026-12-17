/* «Documentos anteriores al corte» y cobertura por mes (static/contabilidad/js/historico.js, paquete U6). `node --test
   tests/frontend/`. Primero la lógica sin DOM; después la pantalla cargada con `vm.runInNewContext`, sin navegador: un
   `FpContable` de mentira que apunta lo que se pide a la API y responde lo que diga cada prueba y un documento con solo
   lo que toca la pantalla (`hidden`, `value`, `checked`, `textContent`, hijos, `click`, `submit`). Las respuestas son las
   de la API (P3, P7 y la forma de P11 de la Parte F), recortadas, con datos ficticios. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const H = require('../../static/contabilidad/js/historico.js');
const A = require('../../static/contabilidad/js/api.js');
const F = A.formato;

const CONFIGURACION = {version: 3, modalidad: 'saldos', fecha_corte: '2025-12-31', contabilidad_desde: '2026-01-01',
    operaciones_desde: '2026-01-01', historial_desde: null, historial_hasta: null, guarda_importacion: false};
const HECHOS = {asientos: 0, aplicaciones_sin_contabilizar: 1, documentos_reconstruccion: 0, asientos_importados: null,
    lotes_sin_terminar: null, con_error: null, excepciones_pendientes: 0};

function ambito(estado = 'sin_cobertura', extra = {}) {
    return {estado, fuente_tipo: null, fuente: null, causas: [], hechos: HECHOS, contradicen: [], declarado_por: null,
        declarado_en: null, version: null, ...extra};
}

function mes(codigo, cambios = {}) {
    const ambitos = {contabilidad: ambito('sin_cobertura', {contradicen: ['aplicaciones_sin_contabilizar', 'motor_pendiente']}),
        documentos: ambito(), cartera: ambito('sin_cobertura', {contradicen: ['aplicaciones_sin_contabilizar']}),
        inventario: ambito(), bancos: ambito()};
    return {mes: codigo, ambitos: {...ambitos, ...cambios}};
}

function cobertura(capacidades = {declarar: true, conciliar: true}, periodos = null) {
    return {anio: 2026, configuracion: CONFIGURACION,
        ambitos: {contabilidad: {estado: 'conciliada', causas: [], causas_detalle: []},
            cartera: {estado: 'parcial', causas: ['Faltan los vencimientos de 1 documento(s) de clientes.'], causas_detalle: []}},
        no_aplican: [], periodos: periodos || [mes('2026-01'), mes('2026-02')], sin_cobertura: ['2026-01', '2026-02'],
        capacidades};
}

// ---------------------------------------------------------------- la lógica sin DOM

test('las rutas son las de la cobertura, la guarda y los documentos (P11)', () => {
    assert.equal(H.ruta('cobertura'), 'apertura/cobertura/');
    assert.equal(H.ruta('guarda'), 'apertura/guarda-importacion/');
    assert.equal(H.ruta('historico'), 'apertura/historico/');
    assert.equal(H.ruta('destino', 7), 'apertura/historico/7/destino/');
    assert.equal(H.ruta('anular', 3), 'apertura/historico/vinculos/3/anular/');
    assert.throws(() => H.ruta('destino'), /necesita un id/);
    assert.throws(() => H.ruta('borrar'), /Ruta desconocida/);
});

test('el inicio contable: por saldos y por reconstrucción histórica; sin configuración, nada', () => {
    const saldos = Object.fromEntries(H.resumenDelInicio(CONFIGURACION, F));
    assert.equal(saldos['Fecha de corte'], '31/12/2025');
    assert.equal(saldos['Documentos anteriores al corte'], 'Los emitidos hasta el 31/12/2025, inclusive');
    assert.equal(saldos['Guarda de la importación'], 'Apagada');
    const historial = Object.fromEntries(H.resumenDelInicio({...CONFIGURACION, modalidad: 'historial', fecha_corte: '2024-12-31',
        historial_desde: '2025-01-01', historial_hasta: '2025-06-30', operaciones_desde: '2025-07-01'}, F));
    assert.equal(historial['Historial'], 'Del 01/01/2025 al 30/06/2025');
    assert.equal(historial['Saldo anterior al historial'], 'La apertura al 31/12/2024');
    assert.deepEqual(H.resumenDelInicio(null, F), []);
});

test('la guarda: texto según esté, formulario solo con confirmar e inicio, y lo que se envía', () => {
    assert.match(H.textoDeLaGuarda(CONFIGURACION, F), /^Apagada: .*\(31\/12\/2025\)/);
    assert.match(H.textoDeLaGuarda({...CONFIGURACION, guarda_importacion: true}, F), /^Encendida: .*31\/12\/2025, inclusive/);
    const puede = {apertura: {acciones: {ver: true, preparar: true, confirmar: true}}};
    assert.equal(H.puedeCambiarLaGuarda(puede, CONFIGURACION), true);
    assert.equal(H.puedeCambiarLaGuarda(puede, null), false);
    assert.equal(H.puedeCambiarLaGuarda({apertura: {acciones: {ver: true, confirmar: false}}}, CONFIGURACION), false);
    assert.equal(H.puedeCambiarLaGuarda({}, CONFIGURACION), false);
    assert.deepEqual(H.datosDeLaGuarda(CONFIGURACION, {activa: 1, motivo: 'Encender'}), {version: 3, activa: true, motivo: 'Encender'});
    assert.deepEqual(H.datosDeLaGuarda(null, {}), {version: null, activa: false, motivo: ''});
    assert.equal(H.textoDelCambioDeLaGuarda({cambiada: true, configuracion: {guarda_importacion: false}}), 'Guarda de la importación apagada.');
    assert.equal(H.textoDelCambioDeLaGuarda({cambiada: false, configuracion: {guarda_importacion: true}}),
        'La guarda ya estaba encendida: no se cambió nada.');
});

test('qué contradice conciliar con la fuente elegida: los hechos, ningún asiento si la fuente son asientos, el registro', () => {
    const contabilidad = ambito('sin_cobertura', {contradicen: ['aplicaciones_sin_contabilizar', 'motor_pendiente']});
    assert.deepEqual(H.contradiccionesPara(contabilidad, 'asientos_manuales').map(c => c.codigo),
        ['aplicaciones_sin_contabilizar', 'asientos', 'motor_pendiente']);
    assert.deepEqual(H.contradiccionesPara(contabilidad, 'aplicacion').map(c => c.codigo),
        ['aplicaciones_sin_contabilizar', 'motor_pendiente']);
    // declarada con asientos: el servidor ya trae «asientos»; con otra fuente elegida, deja de contradecir
    const conAsientos = ambito('parcial', {fuente_tipo: 'asientos_importados', contradicen: ['asientos']});
    assert.deepEqual(H.contradiccionesPara(conAsientos, 'otra'), []);
    assert.deepEqual(H.contradiccionesPara(conAsientos, 'asientos_importados').map(c => c.codigo), ['asientos']);
    // con asientos en el mes, una fuente de asientos no contradice; un hecho desconocido (null) tampoco
    assert.deepEqual(H.contradiccionesPara(ambito('sin_cobertura', {hechos: {...HECHOS, asientos: 4}}), 'asientos_manuales'), []);
    assert.deepEqual(H.contradiccionesPara(ambito('sin_cobertura', {hechos: {...HECHOS, asientos: null}}), 'asientos_manuales'), []);
    assert.equal(H.contradiccionesPara(contabilidad, 'aplicacion')[0].texto,
        'Hay 1 cobro(s), pago(s) o descargo(s) sobre saldos iniciales del mes sin contabilizar.');
    assert.match(H.contradiccionesPara(ambito('sin_cobertura', {contradicen: ['nuevo_hecho']}), null)[0].texto, /nuevo_hecho/);
});

test('cada celda: estado, fuente y si se declara, se cambia o solo se ve', () => {
    const todo = {declarar: true, conciliar: true}, sinConciliar = {declarar: true, conciliar: false}, nada = {declarar: false, conciliar: false};
    assert.deepEqual(H.celda(ambito(), todo), {estado: 'sin_cobertura', etiqueta: 'Sin cobertura', fuente: '', contradicen: 0,
        editable: true, accion: 'Declarar'});
    const conciliada = ambito('conciliada', {fuente_tipo: 'aplicacion', version: 2});
    assert.equal(H.celda(conciliada, todo).accion, 'Cambiar');
    assert.equal(H.celda(conciliada, sinConciliar).accion, 'Ver');
    assert.equal(H.celda(conciliada, sinConciliar).fuente, 'La aplicación');
    assert.equal(H.celda(ambito('parcial'), sinConciliar).accion, 'Cambiar');
    assert.equal(H.celda(ambito('parcial'), nada).accion, 'Ver');
    assert.equal(H.celda(null, todo).estado, 'sin_cobertura');
    assert.deepEqual(H.opcionesDeEstado(todo), ['pendiente', 'parcial', 'conciliada']);
    assert.deepEqual(H.opcionesDeEstado(sinConciliar), ['pendiente', 'parcial']);
    const filas = H.filasDeMeses([mes('2026-02')], todo, F);
    assert.equal(filas[0].nombre, 'febrero de 2026');
    assert.deepEqual(filas[0].celdas.map(c => c.ambito), ['contabilidad', 'documentos', 'cartera', 'inventario', 'bancos']);
    assert.deepEqual(filas[0].celdas.map(c => c.contradicen), [2, 0, 1, 0, 0]);
});

test('el panel de un mes: lo declarado, los hechos (null es «sin dato»), por qué es de solo lectura y los valores', () => {
    const declarada = ambito('parcial', {fuente_tipo: 'aplicacion', fuente: 'Cobros', causas: ['Uno', 'Dos'], version: 4,
        declarado_por: 'dueno.u6', declarado_en: '2026-11-18T13:40:23.455448+00:00'});
    const d = H.detalleDelMes(declarada, 'cartera', '2026-02', {declarar: true, conciliar: true}, F);
    assert.equal(d.titulo, 'Cartera · febrero de 2026');
    assert.deepEqual(Object.fromEntries(d.datos), {Estado: 'Parcial', Fuente: 'La aplicación · Cobros', Causas: 'Uno · Dos',
        Declarado: 'dueno.u6 · 18/11/2026 08:40'});
    assert.deepEqual(d.valores, {mes: '2026-02', ambito: 'cartera', version: 4, estado: 'parcial', fuente_tipo: 'aplicacion',
        fuente: 'Cobros', causas: 'Uno\nDos'});
    assert.equal(d.hechos.find(h => h.codigo === 'con_error').valor, 'sin dato');
    assert.equal(d.hechos.find(h => h.codigo === 'asientos').valor, '0');
    assert.equal(d.lectura, null);
    const nueva = H.detalleDelMes(null, 'bancos', '2026-03', {declarar: true, conciliar: false}, F);
    assert.deepEqual(nueva.valores, {mes: '2026-03', ambito: 'bancos', version: 0, estado: 'pendiente', fuente_tipo: '', fuente: '', causas: ''});
    const conciliada = H.detalleDelMes(ambito('conciliada', {version: 1}), 'bancos', '2026-03', {declarar: true, conciliar: false}, F);
    assert.equal(conciliada.editable, false);
    assert.equal(conciliada.lectura, H.TEXTOS.conciliada_solo_lectura);
    assert.equal(H.detalleDelMes(ambito(), 'bancos', '2026-03', {declarar: false}, F).lectura, H.TEXTOS.solo_lectura);
});

test('lo que se envía al declarar y adónde van los errores', () => {
    assert.deepEqual(H.datosDeLaDeclaracion({version: '2', mes: '2026-02', ambito: 'cartera', estado: 'parcial',
        fuente_tipo: 'otra', fuente: 'Hoja del contador', causas: ' Uno \r\n\n  \nDos'}),
    {version: 2, mes: '2026-02', ambito: 'cartera', estado: 'parcial', fuente_tipo: 'otra', fuente: 'Hoja del contador',
        causas: ['Uno', 'Dos']});
    assert.deepEqual(H.datosDeLaDeclaracion({version: '', mes: '2026-02', ambito: 'cartera', estado: 'pendiente'}).version, 0);
    assert.deepEqual(H.datosDeLaDeclaracion({}).causas, []);
    assert.deepEqual(H.erroresDelFormulario({'causas.1': ['Cada causa admite hasta 200 caracteres.'], causas: ['Escribe hasta 20 causas.'],
        fuente: 'larga'}), {causas: ['Causa 2: Cada causa admite hasta 200 caracteres.', 'Escribe hasta 20 causas.'], fuente: ['larga']});
    const validacion = H.rechazoDeLaDeclaracion(A.clasificar({estado: 400, datos: {error: 'Revisa los datos marcados.',
        codigo: 'validacion', errores: {'causas.0': ['Cada causa es un texto que no puede quedar vacío.']}}}));
    assert.deepEqual(validacion.errores, {causas: ['Causa 1: Cada causa es un texto que no puede quedar vacío.']});
    const pendientes = H.rechazoDeLaDeclaracion(A.clasificar({estado: 409, datos: {error: 'Lo registrado en 2026-02 contradice…',
        codigo: 'periodo_con_pendientes', causas_detalle: [{codigo: 'aplicaciones_sin_contabilizar', texto: 'Hay 1 cobro…', cantidad: 1}]}}));
    assert.deepEqual([pendientes.texto, pendientes.detalle], ['Lo registrado en 2026-02 contradice…', ['Hay 1 cobro…']]);
    const version = H.rechazoDeLaDeclaracion(A.clasificar({estado: 409, datos: {error: 'Otra persona…', codigo: 'version', periodo: mes('2026-02')}}));
    assert.equal(version.periodo.mes, '2026-02');
    assert.equal(version.texto, H.TEXTOS.version);
    for (const r of [{estado: 413, datos: null}, {estado: 403, datos: null}, {fallo: true},
        {estado: 409, datos: {error: 'x', codigo: 'empresa_cambiada'}}, {estado: 502, datos: null}]) {
        assert.equal(H.rechazoDeLaDeclaracion(A.clasificar(r)), null, JSON.stringify(r));
    }
});

test('un mes guardado reemplaza el suyo y pone al día los meses sin cobertura', () => {
    const antes = cobertura();
    const despues = H.conMes(antes, mes('2026-02', {cartera: ambito('parcial', {version: 1})}));
    assert.deepEqual(despues.sin_cobertura, ['2026-01']);
    assert.equal(despues.periodos[1].ambitos.cartera.estado, 'parcial');
    assert.deepEqual(antes.sin_cobertura, ['2026-01', '2026-02']);   // no cambia lo que se leyó
    assert.equal(H.textoSinCobertura(antes, F), H.TEXTOS.sin_cobertura_todos);
    assert.equal(H.textoSinCobertura(despues, F), '1 mes(es) sin ninguna declaración: enero de 2026.');
    assert.equal(H.textoSinCobertura({periodos: [], sin_cobertura: []}, F), '');
    assert.deepEqual(H.anios(CONFIGURACION, 2027), [2026, 2027]);
    assert.deepEqual(H.anios(null, 2026), [2026]);
});

test('documentos: si se piden, y qué se dice si no (P11 sin unir, sin plan Ilimitado, sin permiso)', () => {
    const disponible = {historico: {estado: 'disponible', acciones: {ver: true, destinar: true}}};
    assert.deepEqual(H.estadoDeDocumentos(disponible, {}), {estado: 'disponible', leer: true, destinar: true, texto: null, faltan: [], planes: null});
    assert.equal(H.estadoDeDocumentos({historico: {estado: 'disponible', acciones: {ver: true, destinar: false}}}, {}).destinar, false);
    const pendiente = H.estadoDeDocumentos({historico: {estado: 'modulo_pendiente', texto: 'En construcción.', acciones: {ver: false}}}, {});
    assert.deepEqual([pendiente.leer, pendiente.texto], [false, 'En construcción.']);
    const licencia = {historico: {estado: 'sin_licencia', texto: 'Solo Ilimitado.', acciones: {ver: false}}};
    assert.equal(H.estadoDeDocumentos(licencia, {puede_gestionar: true}).planes, '/suscripcion/');
    assert.equal(H.estadoDeDocumentos(licencia, {puede_gestionar: false}).planes, null);
    assert.equal(H.estadoDeDocumentos({}, {}).estado, 'modulo_pendiente');
    const r403 = A.clasificar({estado: 403, datos: {error: 'Solo Ilimitado.', plan: 'ilimitado', codigo: 'plan', causa: 'licencia'}});
    assert.deepEqual(H.estadoDelRechazo(r403, {puede_gestionar: true}),
        {estado: 'sin_licencia', leer: false, destinar: false, texto: 'Solo Ilimitado.', faltan: [], planes: '/suscripcion/'});
    const sinVer = H.estadoDelRechazo(A.clasificar({estado: 403, datos: {error: 'Tu perfil no cuenta con el permiso necesario.',
        codigo: 'sin_permiso', causa: 'permiso', permisos: ['view_documentoimportado']}}), {});
    assert.deepEqual([sinVer.estado, sinVer.texto, sinVer.faltan], ['sin_permiso', 'Tu perfil no cuenta con el permiso necesario.',
        [{codigo: 'view_documentoimportado', texto: 'Falta el permiso de ver los documentos importados.', url: null}]]);
    assert.deepEqual(H.consultaDeDocumentos('destinado', 2), {estado: 'destinado', pagina: '2'});
    assert.deepEqual(H.consultaDeDocumentos('otro', 1), {estado: 'pendiente'});
});

// La forma de P11 (core/contabilidad/historico.dict_documento, rec/p11-historico 93e6faf), recortada.
const DOCUMENTO = {id: 41, tipo: '01', tipo_nombre: 'Factura', numero: '001-002-000000901', fecha_emision: '2025-12-20',
    clasificacion: 'recibido', tercero: {identificacion: '0990000333001', nombre: 'PROVEEDOR FICTICIO S.A.'}, total: '115.00',
    clave_acceso: '2012202501099000033300120010020000009011234567811', anterior_al_corte: true,
    verificacion: {estado: 'verificada_sri', nombre: 'Verificada en el SRI', bloquea: false},
    revision: {estado: 'pendiente', nombre: 'Pendiente de revisión'}, destino: null, destinos: ['consulta', 'auxiliar_apertura'],
    candidatos: [{auxiliar_id: 5, exacto: false, razones: ['tercero', 'numero'], texto: 'Mismo proveedor (0990000333001) y número (001-002-000000901)',
        saldo_inicial: '115.00', cuenta: {id: 9, codigo: '2.1.01', nombre: 'Proveedores'},
        tercero: {identificacion: '0990000333001', nombre: 'PROVEEDOR FICTICIO S.A.'}, documento: {numero: '001-002-000000901'}},
    {auxiliar_id: 6, exacto: true, razones: ['clave_acceso'], saldo_inicial: '115.00'}],
    efectos_previstos: {consulta: 'Queda como respaldo: no cambia saldos.', auxiliar_apertura: 'Completa el auxiliar.', reconstruccion: null},
    bloqueo: null, recurso: {tipo: 'documento_importado', id: 41, api: '/importacion/api/documentos/41/'},
    capacidades: {destinar: true, anular: false, aprobar_revision: true}};

test('una fila de documento y sus destinos posibles', () => {
    const fila = H.filaDeDocumento(DOCUMENTO, true, F);
    assert.equal(fila.comprobante, 'Factura 001-002-000000901');
    assert.equal(fila.fecha, '20/12/2025');
    assert.equal(fila.tercero, 'PROVEEDOR FICTICIO S.A. · 0990000333001');
    assert.equal(fila.total, '115,00');
    assert.deepEqual([fila.destino, fila.destinar, fila.anular, fila.candidatos, fila.exacto, fila.bloqueo, fila.bloquea],
        [null, true, false, 2, true, null, false]);
    assert.equal(fila.verificacion, 'Verificada en el SRI');
    const rechazada = H.filaDeDocumento({...DOCUMENTO, destinos: [], verificacion: {estado: 'no_encontrada_sri', nombre: 'No encontrada en el SRI',
        bloquea: true}, bloqueo: {codigo: 'verificacion', texto: 'No se puede destinar: el SRI no la encuentra.'},
    capacidades: {destinar: false, anular: false}}, true, F);
    assert.deepEqual([rechazada.destinar, rechazada.bloquea, rechazada.bloqueo], [false, true, 'No se puede destinar: el SRI no la encuentra.']);
    assert.deepEqual(H.destinosPosibles({...DOCUMENTO, destinos: []}), []);
    assert.equal(H.filaDeDocumento({...DOCUMENTO, tipo_nombre: undefined, tipo: '04'}, true, F).comprobante, 'Nota de crédito 001-002-000000901');
    assert.equal(fila.url, '/importacion/documentos/41/');
    assert.equal(H.filaDeDocumento(DOCUMENTO, false, F).destinar, false);   // Consulta o plan vencido
    assert.equal(H.filaDeDocumento({...DOCUMENTO, capacidades: {destinar: false}}, true, F).destinar, false);
    const destinado = H.filaDeDocumento({...DOCUMENTO, destino: {id: 9, destino: 'consulta', auxiliar_id: null},
        destinos: [], capacidades: {destinar: false, anular: true}}, true, F);
    assert.deepEqual([destinado.destino.nombre, destinado.destino.vinculo, destinado.anular, destinado.destinar],
        ['Consulta', 9, true, false]);
    assert.equal(H.filaDeDocumento({...DOCUMENTO, destino: {id: 9, destino: 'consulta'}}, false, F).anular, false);
    assert.deepEqual(H.destinosPosibles(DOCUMENTO).map(p => p.valor), ['consulta', 'auxiliar_apertura']);
    assert.deepEqual(H.destinosPosibles({...DOCUMENTO, candidatos: [], destinos: ['consulta', 'reconstruccion'],
        efectos_previstos: {consulta: 'x', reconstruccion: 'Lo registra el bloque 3.'}}).map(p => p.valor), ['consulta', 'reconstruccion']);
    // sin candidatos no se ofrece el auxiliar aunque el tipo y la fecha lo admitan; sin `destinos`, consulta y lo que traiga efecto
    assert.deepEqual(H.destinosPosibles({...DOCUMENTO, candidatos: []}).map(p => p.valor), ['consulta']);
    assert.deepEqual(H.destinosPosibles({...DOCUMENTO, destinos: undefined, candidatos: []}).map(p => p.valor), ['consulta']);
    assert.equal(H.destinosPosibles(DOCUMENTO)[0].efecto, 'Queda como respaldo: no cambia saldos.');
    assert.equal(H.textoDelCandidato(DOCUMENTO.candidatos[0], F), 'Auxiliar N.º 5 · 2.1.01 Proveedores · documento 001-002-000000901'
        + ' · PROVEEDOR FICTICIO S.A. · saldo inicial 115,00 · Mismo proveedor (0990000333001) y número (001-002-000000901)');
    assert.match(H.textoDelCandidato(DOCUMENTO.candidatos[1], F), /coincide la clave de acceso · clave_acceso$/);
    assert.equal(H.filaDeDocumento({...DOCUMENTO, verificacion: {estado: 'no_encontrada_sri', texto: 'No encontrada en el SRI'}}, true, F)
        .verificacion, 'No encontrada en el SRI');
});

test('lo que se envía al destinar: el auxiliar y la coincidencia solo cuando hacen falta', () => {
    assert.deepEqual(H.datosDelDestino({destino: 'consulta', auxiliar_id: '5', confirmar_coincidencia: true, nota: '  '}, DOCUMENTO),
        {destino: 'consulta'});
    assert.deepEqual(H.datosDelDestino({destino: 'auxiliar_apertura', auxiliar_id: '6', nota: 'Factura inicial'}, DOCUMENTO),
        {destino: 'auxiliar_apertura', auxiliar_id: 6, nota: 'Factura inicial'});   // por clave: sin confirmar
    assert.deepEqual(H.datosDelDestino({destino: 'auxiliar_apertura', auxiliar_id: '5', confirmar_coincidencia: false}, DOCUMENTO),
        {destino: 'auxiliar_apertura', auxiliar_id: 5, confirmar_coincidencia: false});
    assert.deepEqual(H.datosDelDestino({destino: 'auxiliar_apertura', auxiliar_id: ''}, DOCUMENTO), {destino: 'auxiliar_apertura'});
    assert.equal(H.pideCoincidencia(DOCUMENTO, 'auxiliar_apertura', '5'), true);
    assert.equal(H.pideCoincidencia(DOCUMENTO, 'auxiliar_apertura', '6'), false);
    assert.equal(H.pideCoincidencia(DOCUMENTO, 'consulta', '5'), false);
    assert.equal(H.textoDelDestino({vinculo: {destino: 'consulta'}, revision: {estado: 'aprobado'}, repetido: false}, DOCUMENTO),
        'Destino de Factura 001-002-000000901 guardado: Consulta. ' + H.TEXTOS.revision_aprobada);
    assert.equal(H.textoDelDestino({vinculo: {destino: 'auxiliar_apertura'}, revision: {estado: 'aprobado', texto: 'Aprobado (servidor).'}}, DOCUMENTO),
        'Destino de Factura 001-002-000000901 guardado: Auxiliar de la apertura. Aprobado (servidor).');
    assert.equal(H.textoDelDestino({vinculo: {destino: 'consulta'}, revision: {estado: 'pendiente', texto: 'Queda pendiente de revisión.'}}, DOCUMENTO),
        'Destino de Factura 001-002-000000901 guardado: Consulta. Queda pendiente de revisión.');
    assert.equal(H.textoDelDestino({repetido: true}, DOCUMENTO), H.TEXTOS.repetido);
});

test('los rechazos de destinar: ambiguo trae candidatos, no coincide trae el detalle, licencia es estado, permiso no tapa la lista', () => {
    const ambiguo = H.rechazoDelDocumento(A.clasificar({estado: 409, datos: {error: 'Hay varios auxiliares.', codigo: 'candidato_ambiguo',
        candidatos: [{auxiliar_id: 5}, {auxiliar_id: 8}]}}), {});
    assert.deepEqual(ambiguo.candidatos.map(c => c.auxiliar_id), [5, 8]);
    const noCoincide = H.rechazoDelDocumento(A.clasificar({estado: 409, datos: {error: 'No coincide.', codigo: 'auxiliar_no_coincide',
        errores: {'campos.documento_total': ['El documento de la cartera inicial ya tiene el total 115,00 y el XML trae 120,00.'],
            auxiliar_id: ['Este comprobante ya está en el auxiliar 7.']}}}), {});
    assert.deepEqual(noCoincide.detalle, ['El documento de la cartera inicial ya tiene el total 115,00 y el XML trae 120,00.']);
    assert.deepEqual(noCoincide.errores, {auxiliar_id: ['Este comprobante ya está en el auxiliar 7.']});
    assert.equal(H.rechazoDelDocumento(A.clasificar({estado: 403, datos: {error: 'x', plan: 'ilimitado', causa: 'licencia'}}), {}).estado.estado,
        'sin_licencia');
    assert.equal(H.rechazoDelDocumento(A.clasificar({estado: 403, datos: {error: 'Sin permiso.', codigo: 'sin_permiso'}}), {}).estado, null);
    assert.equal(H.rechazoDelDocumento(A.clasificar({estado: 409, datos: {error: 'Rango.', codigo: 'rango_solapado'}}), {}).texto, 'Rango.');
    assert.deepEqual(H.rechazoDelDocumento(A.clasificar({estado: 400, datos: {error: 'Revisa.', codigo: 'validacion',
        errores: {nota: ['Larga.']}}}), {}).errores, {nota: ['Larga.']});
    assert.equal(H.rechazoDelDocumento(A.clasificar({estado: 413, datos: null}), {}), null);
});

test('el resumen de la lista: cuántos con y sin destino y lo que falta para destinar', () => {
    assert.deepEqual(H.resumenDeLaLista({resumen: {pendientes: 3, destinados: 1}, faltan: []}), {conteo: '3 sin destino · 1 con destino', faltan: []});
    const sinApertura = H.resumenDeLaLista({faltan: [{codigo: 'apertura_sin_confirmar', texto: 'Confirma la apertura contable…', url: '/contabilidad/apertura/'}]});
    assert.deepEqual([sinApertura.conteo, sinApertura.faltan.map(d => d.codigo)], ['', ['apertura_sin_confirmar']]);
    assert.deepEqual(H.resumenDeLaLista(null), {conteo: '', faltan: []});
});

test('la paginación y la URL', () => {
    assert.deepEqual(H.paginas({pagina: 2, por_pagina: 100, total: 150, paginas: 2}),
        {pagina: 2, paginas: 2, anterior: 1, siguiente: null, texto: '150 documento(s) · página 2 de 2'});
    assert.deepEqual(H.paginas(null).siguiente, null);
    assert.deepEqual(H.consultaDesde('?anio=2025&estado=todos&pagina=%&empresa=3'), {anio: '2025', estado: 'todos', pagina: '%'});
    assert.equal(H.busquedaDe({anio: 2025, estado: null, pagina: ''}), '?anio=2025');
    assert.equal(H.busquedaDe({}), '');
});

// ---------------------------------------------------------------- la pantalla, con un documento de mentira

const GUION = path.join(__dirname, '../../static/contabilidad/js/historico.js');
// Lo que la plantilla deja visible al cargar (lo demás empieza oculto, con `hidden`).
const VISIBLES = ['[data-fp-cargando]', '[data-fp-anio]', '[data-fp-documentos]', '[data-fp-meses]'];
const CAMPOS = {'[data-fp-anio]': ['anio'], '[data-fp-declarar]': ['mes', 'ambito', 'version', 'estado', 'fuente_tipo', 'fuente', 'causas'],
    '[data-fp-guarda]': ['activa', 'motivo'], '[data-fp-filtro-documentos]': ['estado'],
    '[data-fp-destino]': ['auxiliar_id', 'confirmar_coincidencia', 'nota'], '[data-fp-anular]': ['motivo']};

class Elemento {
    constructor(etiqueta) {
        this.etiqueta = etiqueta;
        this.atributos = {};
        this.hijos = [];
        this.hidden = false;
        this.disabled = false;
        this.checked = false;
        this.value = '';
        this.oyentes = {};
        this.texto = '';
    }
    get firstChild() { return this.hijos[0] || null; }
    get options() { return this.hijos; }
    appendChild(hijo) { this.hijos.push(hijo); return hijo; }
    removeChild(hijo) { this.hijos.splice(this.hijos.indexOf(hijo), 1); return hijo; }
    set textContent(texto) { this.hijos = []; this.texto = String(texto); }
    get textContent() { return this.texto + this.hijos.map(h => (typeof h === 'string' ? h : h.textContent)).join(''); }
    setAttribute(nombre, valor) { this.atributos[nombre] = String(valor); }
    getAttribute(nombre) { return nombre in this.atributos ? this.atributos[nombre] : null; }
    removeAttribute(nombre) { delete this.atributos[nombre]; }
    addEventListener(evento, fn) { (this.oyentes[evento] = this.oyentes[evento] || []).push(fn); }
    disparar(evento) { return Promise.all((this.oyentes[evento] || []).map(fn => fn.call(this, {preventDefault() {}, target: this}))); }
    click() { return this.disparar('click'); }
    focus() {}
    buscar(cumple) {
        return this.hijos.filter(h => typeof h !== 'string').flatMap(h => (cumple(h) ? [h] : []).concat(h.buscar(cumple)));
    }
}

function nodo(etiqueta, atributos, hijos) {
    const e = new Elemento(etiqueta);
    Object.entries(atributos || {}).forEach(([nombre, valor]) => {
        if (valor === null || valor === undefined || valor === false) return;
        if (nombre === 'text') e.textContent = valor;
        else if (nombre === 'value') e.value = String(valor);
        else if (nombre === 'hidden') e.hidden = !!valor;
        else if (nombre === 'checked') e.checked = !!valor;
        else if (nombre.startsWith('on') && typeof valor === 'function') e.addEventListener(nombre.slice(2), valor);
        else e.setAttribute(nombre, valor === true ? '' : valor);
    });
    (hijos || []).forEach(h => { if (h !== null && h !== undefined && h !== false) e.appendChild(h); });
    return e;
}

/* Carga historico.js con las `funciones` y la `licencia` de la página y `responder(metodo, ruta, consulta, datos)` como
   API. Devuelve `{$, pedidos, avisos, cajas}`: `$` da el elemento de la plantilla por su selector (siempre el mismo);
   `pedidos`, cada llamada a la API; `avisos`, lo que fue a la caja común; `cajas`, lo que fue a la caja de un formulario. */
function pantalla({funciones = {}, licencia = {estado: 'activa', solo_consulta: false}, busqueda = '', responder}) {
    const partes = {};
    const raiz = new Elemento('div');
    raiz.querySelector = selector => {
        if (!partes[selector]) {
            const e = partes[selector] = new Elemento('x');
            e.hidden = !VISIBLES.includes(selector);
            if (CAMPOS[selector]) {
                e.elements = {};
                CAMPOS[selector].forEach(campo => { e.elements[campo] = new Elemento('input'); });
            }
        }
        return partes[selector];
    };
    const pedidos = [], avisos = [], errores = [];
    let claves = 0;
    const fp = {
        pagina: {funciones, licencia, clave_sugerida: 'clave-sugerida-0001'},
        nodo, formato: F,
        clavero: inicial => { const c = {valor: inicial || `clave-${++claves}`, renovar() { c.valor = `clave-${++claves}`; }}; return c; },
        paginaUrl: codigo => `/${codigo}/`,
        leer: async (ruta, consulta = {}) => {
            pedidos.push({metodo: 'GET', ruta, consulta: JSON.parse(JSON.stringify(consulta))});
            return responder('GET', ruta, consulta);
        },
        enviar: async (ruta, datos, opciones = {}) => {
            // copia por JSON: lo que arma el guion vive en otro contexto (sus listas no son las de este)
            const pedido = {metodo: 'POST', ruta, datos: JSON.parse(JSON.stringify(datos)), clave: opciones.clavero ? opciones.clavero.valor : null};
            pedidos.push(pedido);
            const r = await responder('POST', ruta, {}, datos);
            if (r.ok && opciones.clavero) opciones.clavero.renovar();
            return r;
        },
        avisar: (texto, tipo, opciones = {}) => {
            const destino = opciones.caja || raiz.querySelector('#fpContableMensaje');
            destino.aviso = texto ? {texto, tipo, detalle: JSON.parse(JSON.stringify(opciones.detalle || []))} : null;
            destino.hidden = !texto;
            if (!opciones.caja) avisos.push({texto, tipo});
            return destino;
        },
        avisarDe: r => { avisos.push({texto: r.texto, tipo: 'error', de: r.tipo}); return r; },
        pintarErrores: (contenedor, e) => { errores.push(JSON.parse(JSON.stringify(e || {}))); return []; }, quitarErrores: () => {},
        ocupado: async (contenedor, tarea) => tarea(),
    };
    const ventana = {FpContable: fp, url: null, location: {search: busqueda, pathname: '/contabilidad/apertura/historico/'},
        history: {replaceState: (estado, titulo, url) => { ventana.url = url; }}};
    const documento = {getElementById: id => (id === 'fpHistorico' ? raiz : null)};
    vm.runInNewContext(fs.readFileSync(GUION, 'utf8'), {window: ventana, document: documento});
    return {$: selector => raiz.querySelector(selector), pedidos, avisos, errores, ventana};
}

async function sinPendientes() {
    for (let i = 0; i < 20; i++) await new Promise(listo => setImmediate(listo));
}

const ok = datos => ({ok: true, tipo: 'ok', datos});
const SIN_P11 = {historico: {estado: 'modulo_pendiente', texto: 'El destino de los documentos … está en construcción.', acciones: {ver: false}},
    apertura: {estado: 'disponible', acciones: {ver: true, preparar: true, confirmar: true}}};
const CON_P11 = {historico: {estado: 'disponible', acciones: {ver: true, destinar: true}},
    apertura: {estado: 'disponible', acciones: {ver: true, preparar: true, confirmar: true}}};

function boton(p, mes, ambito) {
    return p.$('[data-fp-meses]').buscar(e => e.etiqueta === 'button' && (e.getAttribute('aria-label') || '').endsWith(`de ${F.mes(mes)}`)
        && e.getAttribute('aria-label').toLowerCase().includes(H.AMBITOS.find(a => a[0] === ambito)[1].toLowerCase()))[0];
}

test('sin P11 pide la cobertura y no la lista: la sección de documentos dice por qué y la cobertura se usa igual', async () => {
    const p = pantalla({funciones: SIN_P11, responder: () => ok(cobertura())});
    await sinPendientes();
    assert.deepEqual(p.pedidos.map(x => x.ruta), ['apertura/cobertura/']);
    assert.equal(p.$('[data-fp-documentos-estado]').hidden, false);
    assert.match(p.$('[data-fp-documentos-estado]').textContent, /en construcción/);
    assert.equal(p.$('[data-fp-filtro-documentos]').hidden, true);
    assert.equal(p.$('[data-fp-cargando]').hidden, true);
    assert.equal(p.$('[data-fp-inicio]').hidden, false);
    assert.equal(p.$('[data-fp-guarda]').hidden, false);   // el rol confirma la apertura
    assert.match(p.$('[data-fp-guarda-estado]').textContent, /^Apagada/);
    assert.equal(p.$('[data-fp-meses]').buscar(e => e.etiqueta === 'tr' && e.getAttribute('data-mes')).length, 2);
    assert.equal(p.avisos.length, 0);
});

test('sin plan Ilimitado: estado de la sección con el enlace a los planes, sin pedir la lista y sin error', async () => {
    const funciones = {...CON_P11, historico: {estado: 'sin_licencia', texto: 'Esta función está disponible solo en los planes Ilimitado y Multiempresa.',
        acciones: {ver: false, destinar: false}}};
    const p = pantalla({funciones, licencia: {estado: 'activa', puede_gestionar: true}, responder: () => ok(cobertura())});
    await sinPendientes();
    assert.deepEqual(p.pedidos.map(x => x.ruta), ['apertura/cobertura/']);
    const estado = p.$('[data-fp-documentos-estado]');
    assert.equal(estado.getAttribute('data-fp-acceso'), 'sin_licencia');
    assert.match(estado.textContent, /Ilimitado y Multiempresa/);
    assert.equal(estado.buscar(e => e.etiqueta === 'a')[0].getAttribute('href'), '/suscripcion/');
    assert.equal(p.avisos.length, 0);
});

test('con la función disponible, un 403 licencia de la lista es el estado de la sección, no un error', async () => {
    const p = pantalla({funciones: CON_P11, responder: (metodo, ruta) => (ruta === 'apertura/historico/'
        ? A.clasificar({estado: 403, datos: {error: 'Solo Ilimitado y Multiempresa.', plan: 'ilimitado', codigo: 'plan', causa: 'licencia'}})
        : ok(cobertura()))});
    await sinPendientes();
    assert.deepEqual(p.pedidos.map(x => [x.ruta, x.consulta]), [['apertura/cobertura/', {}], ['apertura/historico/', {estado: 'pendiente'}]]);
    assert.equal(p.$('[data-fp-documentos-estado]').getAttribute('data-fp-acceso'), 'sin_licencia');
    assert.match(p.$('[data-fp-documentos-estado]').textContent, /Solo Ilimitado/);
    assert.equal(p.$('[data-fp-filtro-documentos]').hidden, true);
    assert.equal(p.avisos.length, 0);
});

test('un mes conciliado: quien no concilia lo ve sin formulario; quien concilia lo abre con lo declarado', async () => {
    const periodos = [mes('2026-02', {inventario: ambito('conciliada', {fuente_tipo: 'aplicacion', version: 2})})];
    for (const [capacidades, accion, formulario] of [[{declarar: true, conciliar: false}, 'ver', false],
        [{declarar: true, conciliar: true}, 'cambiar', true], [{declarar: false, conciliar: false}, 'ver', false]]) {
        const p = pantalla({funciones: SIN_P11, responder: () => ok(cobertura(capacidades, periodos))});
        await sinPendientes();
        const b = boton(p, '2026-02', 'inventario');
        assert.equal(b.getAttribute('data-accion'), accion, JSON.stringify(capacidades));
        await b.click();
        assert.equal(p.$('[data-fp-mes]').hidden, false);
        assert.equal(p.$('[data-fp-mes-titulo]').textContent, 'Inventario · febrero de 2026');
        assert.equal(p.$('[data-fp-declarar]').hidden, !formulario, JSON.stringify(capacidades));
        assert.equal(p.$('[data-fp-mes-lectura]').hidden, formulario);
        if (formulario) {
            const c = p.$('[data-fp-declarar]').elements;
            assert.deepEqual([c.mes.value, c.ambito.value, c.version.value, c.estado.value, c.fuente_tipo.value],
                ['2026-02', 'inventario', '2', 'conciliada', 'aplicacion']);
        }
    }
});

test('declarar: envía lo del formulario sin clave; 409 version repinta el mes y conserva lo escrito; 409 pendientes, el detalle', async () => {
    let respuesta = null;
    const p = pantalla({funciones: SIN_P11, responder: (metodo, ruta) => (metodo === 'GET' ? ok(cobertura()) : respuesta)});
    await sinPendientes();
    await boton(p, '2026-02', 'cartera').click();
    assert.match(p.$('[data-fp-mes-contradicen]').textContent, /Hay 1 cobro/);
    const form = p.$('[data-fp-declarar]'), c = form.elements;
    c.estado.value = 'parcial';
    c.fuente_tipo.value = 'aplicacion';
    c.causas.value = 'Falta un cobro\n\n';
    const declarada = ambito('parcial', {fuente_tipo: 'aplicacion', causas: ['Falta un cobro'], version: 1,
        contradicen: ['aplicaciones_sin_contabilizar']});
    respuesta = ok({mes: '2026-02', ambito: 'cartera', declaracion: declarada, periodo: mes('2026-02', {cartera: declarada})});
    await form.disparar('submit');
    await sinPendientes();
    const envio = p.pedidos.filter(x => x.metodo === 'POST')[0];
    assert.deepEqual([envio.ruta, envio.datos, envio.clave], ['apertura/cobertura/', {version: 0, mes: '2026-02', ambito: 'cartera',
        estado: 'parcial', fuente_tipo: 'aplicacion', fuente: '', causas: ['Falta un cobro']}, null]);
    assert.match(p.$('[data-fp-declarar-mensaje]').aviso.texto, /guardada: parcial/);
    assert.equal(c.version.value, '1');
    assert.equal(boton(p, '2026-02', 'cartera').getAttribute('data-accion'), 'cambiar');
    // otra persona la cambió: el mes como quedó, la versión nueva y lo escrito se conserva
    c.causas.value = 'Lo que escribí';
    const otra = ambito('pendiente', {fuente_tipo: 'otra', causas: ['De la otra persona'], version: 2});
    respuesta = A.clasificar({estado: 409, datos: {error: 'Otra persona cambió…', codigo: 'version', periodo: mes('2026-02', {cartera: otra})}});
    await form.disparar('submit');
    await sinPendientes();
    assert.equal(c.causas.value, 'Lo que escribí');
    assert.equal(c.version.value, '2');
    assert.match(p.$('[data-fp-mes-datos]').textContent, /De la otra persona/);
    assert.equal(p.$('[data-fp-declarar-mensaje]').aviso.tipo, 'aviso');
    // conciliada con pendientes: el texto y el detalle del servidor; el formulario sigue como estaba
    c.estado.value = 'conciliada';
    respuesta = A.clasificar({estado: 409, datos: {error: 'Lo registrado en 2026-02 contradice declarar la cartera conciliada: …',
        codigo: 'periodo_con_pendientes', causas_detalle: [{codigo: 'aplicaciones_sin_contabilizar', texto: 'Hay 1 cobro…', cantidad: 1}]}});
    await form.disparar('submit');
    await sinPendientes();
    assert.deepEqual(p.$('[data-fp-declarar-mensaje]').aviso.detalle, ['Hay 1 cobro…']);
    assert.equal(c.estado.value, 'conciliada');
    // la sesión caducó: a la caja común (con su botón de recargar), lo escrito sigue
    respuesta = A.clasificar({estado: 200, redirigida: true, datos: null});
    await form.disparar('submit');
    await sinPendientes();
    assert.equal(p.avisos.at(-1).de, 'sesion');
    assert.equal(c.causas.value, 'Lo que escribí');
});

test('la guarda: envía versión, estado y motivo; 409 version toma la configuración de ahora y conserva el motivo', async () => {
    let respuesta = null;
    const p = pantalla({funciones: SIN_P11, responder: (metodo) => (metodo === 'GET' ? ok(cobertura()) : respuesta)});
    await sinPendientes();
    const form = p.$('[data-fp-guarda]'), c = form.elements;
    assert.equal(c.activa.checked, false);
    c.activa.checked = true;
    c.motivo.value = 'Encender en la empresa ficticia';
    respuesta = A.clasificar({estado: 409, datos: {error: 'Otra persona cambió la configuración…', codigo: 'version',
        configuracion: {...CONFIGURACION, version: 4}}});
    await form.disparar('submit');
    await sinPendientes();
    assert.deepEqual(p.pedidos.at(-1).datos, {version: 3, activa: true, motivo: 'Encender en la empresa ficticia'});
    assert.equal(c.motivo.value, 'Encender en la empresa ficticia');
    assert.equal(p.$('[data-fp-guarda-mensaje]').aviso.tipo, 'aviso');
    respuesta = ok({configuracion: {...CONFIGURACION, version: 5, guarda_importacion: true}, cambiada: true});
    await form.disparar('submit');
    await sinPendientes();
    assert.equal(p.pedidos.at(-1).datos.version, 4);   // la versión de ahora
    assert.equal(p.$('[data-fp-guarda-mensaje]').aviso.texto, 'Guarda de la importación encendida.');
    assert.match(p.$('[data-fp-guarda-estado]').textContent, /^Encendida/);
    assert.equal(c.motivo.value, '');
    // sin el permiso de confirmar, no hay formulario
    const consulta = pantalla({funciones: {...SIN_P11, apertura: {estado: 'disponible', acciones: {ver: true, preparar: false, confirmar: false}}},
        responder: () => ok(cobertura({declarar: false, conciliar: false}))});
    await sinPendientes();
    assert.equal(consulta.$('[data-fp-guarda]').hidden, true);
    assert.equal(consulta.$('[data-fp-guarda-seccion]').hidden, false);
});

test('documentos: la lista, abrir uno, destinarlo con su clave (repetir usa la misma) y volver a leer', async () => {
    let respuesta = null;
    const lista = {corte: '2025-12-31', documentos: [DOCUMENTO], guarda_importacion: false,
        paginacion: {pagina: 1, por_pagina: 100, total: 1, paginas: 1}};
    const p = pantalla({funciones: CON_P11, busqueda: '?estado=todos', responder: (metodo, ruta) => {
        if (metodo === 'GET') return ok(ruta === 'apertura/historico/' ? lista : cobertura());
        return respuesta;
    }});
    await sinPendientes();
    assert.deepEqual(p.pedidos.find(x => x.ruta === 'apertura/historico/').consulta, {estado: 'todos'});
    assert.equal(p.$('[data-fp-filtro-documentos]').hidden, false);
    const filas = p.$('[data-fp-documentos]').buscar(e => e.etiqueta === 'tr' && e.getAttribute('data-documento'));
    assert.equal(filas.length, 1);
    await filas[0].buscar(e => e.etiqueta === 'button')[0].click();
    assert.equal(p.$('[data-fp-documento]').hidden, false);
    assert.equal(p.$('[data-fp-documento-titulo]').textContent, 'Factura 001-002-000000901');
    assert.equal(p.$('[data-fp-destino]').hidden, false);
    assert.equal(p.$('[data-fp-anular]').hidden, true);
    const radios = p.$('[data-fp-destinos]').buscar(e => e.etiqueta === 'input');
    assert.deepEqual(radios.map(r => r.value), ['consulta', 'auxiliar_apertura']);
    // un auxiliar por identificación y número: aparece la casilla de la coincidencia
    radios[1].checked = true;
    p.$('[data-fp-destino]').elements.auxiliar_id.value = '5';
    await radios[1].disparar('change');
    assert.equal(p.$('[data-fp-campo-auxiliar]').hidden, false);
    assert.equal(p.$('[data-fp-campo-coincidencia]').hidden, false);
    // 409 ambiguo: los candidatos de la respuesta, en el formulario; la misma clave para repetir
    respuesta = A.clasificar({estado: 409, datos: {error: 'Hay varios auxiliares.', codigo: 'candidato_ambiguo',
        candidatos: [{auxiliar_id: 5, exacto: false, saldo_inicial: '115.00'}, {auxiliar_id: 8, exacto: false, saldo_inicial: '115.00'}]}});
    await p.$('[data-fp-destino]').disparar('submit');
    await sinPendientes();
    const primera = p.pedidos.at(-1);
    assert.deepEqual([primera.ruta, primera.datos], ['apertura/historico/41/destino/',
        {destino: 'auxiliar_apertura', auxiliar_id: 5, confirmar_coincidencia: false}]);
    assert.equal(p.$('[data-fp-destino]').elements.auxiliar_id.hijos.length, 3);   // «Elige el auxiliar» y los dos
    assert.equal(p.$('[data-fp-destino-mensaje]').aviso.texto, 'Hay varios auxiliares.');
    radios[1].checked = false;
    radios[0].checked = true;
    respuesta = ok({vinculo: {id: 9, documento_id: 41, destino: 'consulta'}, auxiliar: null,
        revision: {estado: 'pendiente', texto: 'Queda pendiente de revisión en la importación.'}, repetido: false});
    await p.$('[data-fp-destino]').disparar('submit');
    await sinPendientes();
    const segunda = p.pedidos.filter(x => x.metodo === 'POST').at(-1);
    assert.deepEqual(segunda.datos, {destino: 'consulta'});
    assert.equal(segunda.clave, primera.clave);   // el mismo formulario sin éxito: la misma clave
    assert.equal(p.$('[data-fp-documento]').hidden, true);
    assert.match(p.avisos.at(-1).texto, /guardado: Consulta\. Queda pendiente de revisión/);
    assert.equal(p.pedidos.filter(x => x.ruta === 'apertura/historico/').length, 2);   // volvió a leer la lista
});

test('documentos: anular un vínculo con su motivo; 403 licencia al enviar pasa la sección a ese estado', async () => {
    let respuesta = null;
    const destinado = {...DOCUMENTO, destino: {id: 9, destino: 'consulta', auxiliar_id: null}, capacidades: {destinar: false}};
    const p = pantalla({funciones: CON_P11, responder: (metodo, ruta) => {
        if (metodo === 'GET') return ok(ruta === 'apertura/historico/' ? {documentos: [destinado], paginacion: {pagina: 1, paginas: 1, total: 1}} : cobertura());
        return respuesta;
    }});
    await sinPendientes();
    await p.$('[data-fp-documentos]').buscar(e => e.etiqueta === 'button')[0].click();
    assert.equal(p.$('[data-fp-destino]').hidden, true);
    assert.equal(p.$('[data-fp-anular]').hidden, false);
    p.$('[data-fp-anular]').elements.motivo.value = 'No era el documento';
    respuesta = A.clasificar({estado: 403, datos: {error: 'Solo Ilimitado y Multiempresa.', plan: 'ilimitado', codigo: 'plan', causa: 'licencia'}});
    await p.$('[data-fp-anular]').disparar('submit');
    await sinPendientes();
    const envio = p.pedidos.at(-1);
    assert.deepEqual([envio.ruta, envio.datos], ['apertura/historico/vinculos/9/anular/', {motivo: 'No era el documento'}]);
    assert.ok(envio.clave);
    assert.equal(p.$('[data-fp-documentos-estado]').getAttribute('data-fp-acceso'), 'sin_licencia');
    assert.equal(p.$('[data-fp-documento]').hidden, true);
    assert.equal(p.avisos.length, 0);
});

test('un ?anio= que no vale en la URL pide el año en curso y lo dice', async () => {
    const p = pantalla({funciones: SIN_P11, busqueda: '?anio=19', responder: (metodo, ruta, consulta) => (consulta.anio
        ? A.clasificar({estado: 400, datos: {error: 'Revisa los datos marcados.', codigo: 'validacion', errores: {anio: ['Indica el año…']}}})
        : ok(cobertura()))});
    await sinPendientes();
    assert.deepEqual(p.pedidos.map(x => x.consulta), [{anio: '19'}, {}]);
    assert.deepEqual(p.errores[0], {anio: ['Indica el año…']});
    assert.equal(p.$('[data-fp-anio]').elements.anio.value, '2026');
    assert.equal(p.ventana.url, '/contabilidad/apertura/historico/');
});
