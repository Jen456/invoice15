/* Lógica sin DOM del asistente de la apertura (static/contabilidad/js/apertura_comun.js, paquete U2). `node --test
   tests/frontend/`. Las formas son las de la API (C6-A §6.6), con datos ficticios; lo que el servidor acepta de cada envío
   lo prueba tests/test_pagina_apertura.py contra la API real. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const A = require('../../static/contabilidad/js/apertura_comun.js');
const {clasificar, formato} = require('../../static/contabilidad/js/api.js');

const BORRADOR = {id: 2, version: 3, estado: 'borrador', fuente: 'balance_comprobacion', fuente_detalle: 'Balance firmado',
    sin_saldos: false, fecha_corte: '2025-12-31', resultado_ejercicio: '', resultado_acumulado: null,
    inventario_modo: 'solo_conciliar', ambitos_no_aplican: []};
const CONFIG = {modalidad: 'saldos', fecha_corte: '2025-12-31', historial_desde: null, historial_hasta: null};

test('las rutas son las de la apertura del corte 1 y la lista de cuentas', () => {
    assert.equal(A.ruta('apertura'), 'apertura/');
    assert.equal(A.ruta('detalle', 2), 'apertura/2/');
    assert.equal(A.ruta('lineas', 2), 'apertura/2/lineas/');
    assert.equal(A.ruta('importar', 2), 'apertura/2/importar/');
    assert.equal(A.ruta('lote', 7), 'apertura/importar/7/');
    assert.equal(A.ruta('mapear', 2), 'apertura/2/mapear/');
    assert.equal(A.ruta('respaldos', 2), 'apertura/2/respaldos/');
    assert.equal(A.ruta('respaldo_anular', 5), 'apertura/respaldos/5/anular/');
    assert.equal(A.ruta('respaldo_descargar', 5), 'apertura/respaldos/5/descargar/');
    for (const accion of ['validar', 'enviar', 'devolver', 'confirmar', 'descartar']) assert.equal(A.ruta(accion, 2), `apertura/2/${accion}/`);
    assert.equal(A.ruta('cuentas'), 'cuentas/');
    assert.throws(() => A.ruta('detalle'), /necesita un id/);
    assert.throws(() => A.ruta('sustituir', 1), /Ruta desconocida/);
});

test('fechas: el día siguiente al corte y el corte del historial, sin zona horaria', () => {
    assert.equal(A.desplazar('2025-12-31', 1), '2026-01-01');
    assert.equal(A.desplazar('2024-02-28', 1), '2024-02-29');
    assert.equal(A.desplazar('2025-01-01', -1), '2024-12-31');
    assert.equal(A.desplazar('', 1), null);
    assert.equal(A.desplazar('31/12/2025', 1), null);
    assert.equal(A.operacionesDesde('saldos', {fecha_corte: '2025-12-31'}), '2026-01-01');
    assert.equal(A.operacionesDesde('historial', {historial_desde: '2025-01-01', historial_hasta: '2025-06-30'}), '2025-07-01');
    assert.equal(A.corteDelHistorial('2025-01-01'), '2024-12-31');
});

test('pasos: cuáles se abren y cuál toca según la apertura', () => {
    assert.deepEqual(A.pasosDisponibles({apertura: null, vigente: null}),
        {elegir: true, saldos: false, auxiliares: false, revisar: false, resultado: false});
    assert.equal(A.pasoInicial({apertura: null}), 'elegir');
    assert.equal(A.pasoInicial({apertura: null}, 'revisar'), 'elegir', 'sin apertura no se abre revisar');
    assert.equal(A.pasoInicial({apertura: BORRADOR}), 'saldos');
    assert.equal(A.pasoInicial({apertura: {...BORRADOR, sin_saldos: true}}), 'revisar');
    assert.equal(A.pasoInicial({apertura: {...BORRADOR, estado: 'en_revision'}}), 'revisar');
    const confirmada = {apertura: {...BORRADOR, estado: 'confirmada'}, vigente: {id: 2}};
    assert.equal(A.pasoInicial(confirmada), 'resultado');
    assert.equal(A.pasoInicial(confirmada, 'saldos'), 'saldos', 'el pedido en ?paso= se respeta si se puede abrir');
    assert.equal(A.pasoInicial({apertura: BORRADOR}, 'resultado'), 'saldos', 'sin la confirmada no hay asiento inicial');
    assert.equal(A.pasoInicial({apertura: BORRADOR}, 'inventado'), 'saldos');
    assert.deepEqual(A.PASOS, ['elegir', 'saldos', 'auxiliares', 'revisar', 'resultado']);
});

test('acciones: el rol y la capacidad del recurso, las dos', () => {
    const duena = {acciones: {ver: true, preparar: true, confirmar: true}};
    const consulta = {acciones: {ver: true, preparar: false, confirmar: false}};
    const enBorrador = {editar: true, validar: true, enviar: true, devolver: false, confirmar: false, descartar: true};
    const enRevision = {editar: false, validar: true, enviar: false, devolver: true, confirmar: true, descartar: true};
    assert.deepEqual(A.acciones(duena, enBorrador), {crear: true, editar: true, importar: true, mapear: true, respaldar: true,
        validar: true, enviar: true, descartar: true, devolver: false, confirmar: false});
    const revisar = A.acciones(duena, enRevision);
    assert.equal(revisar.editar, false);
    assert.equal(revisar.respaldar, true, 'en revisión se siguen subiendo respaldos');
    assert.equal(revisar.confirmar, true);
    assert.ok(Object.values(A.acciones(consulta, enRevision)).every(v => v === false), 'Consulta: todo lectura');
    // con el plan vencido el servidor ya responde todo en falso
    assert.ok(Object.values(A.acciones({acciones: {ver: true}}, {})).every(v => v === false));
    assert.ok(Object.values(A.acciones(undefined, undefined)).every(v => v === false));
});

test('crear: solo lo de su modalidad; sin saldos solo con inicio de actividades', () => {
    assert.deepEqual(A.cuerpoDeCrear({modalidad: 'saldos', fecha_corte: '2025-12-31', historial_desde: '2025-01-01',
        fuente: 'balance_comprobacion', fuente_detalle: '  Balance   firmado  ', sin_saldos: true}),
    {modalidad: 'saldos', fecha_corte: '2025-12-31', fuente: 'balance_comprobacion', fuente_detalle: 'Balance firmado'});
    assert.deepEqual(A.cuerpoDeCrear({modalidad: 'historial', fecha_corte: '2025-12-31', historial_desde: '2025-01-01',
        historial_hasta: '2025-06-30', fuente: 'sistema_anterior', fuente_detalle: 'Libros 2025'}),
    {modalidad: 'historial', historial_desde: '2025-01-01', historial_hasta: '2025-06-30', fuente: 'sistema_anterior',
        fuente_detalle: 'Libros 2025'});
    assert.equal(A.cuerpoDeCrear({modalidad: 'saldos', fuente: 'inicio_actividades', sin_saldos: true}).sin_saldos, true);
    assert.equal(A.cuerpoDeCrear({modalidad: 'saldos', fuente: 'inicio_actividades', sin_saldos: false}).sin_saldos, undefined);
    assert.deepEqual(A.cuerpoDeCrear({}), {modalidad: '', fuente: '', fuente_detalle: '', fecha_corte: ''},
        'lo que falta se envía vacío: el servidor responde por campo');
});

test('encabezado: solo lo que cambió, con los ámbitos que no aplican', () => {
    const igual = {fecha_corte: '2025-12-31', fuente: 'balance_comprobacion', fuente_detalle: 'Balance  firmado',
        resultado_ejercicio: '', resultado_acumulado: '', inventario_modo: 'solo_conciliar', ambitos: []};
    assert.deepEqual(A.cambiosDelEncabezado(BORRADOR, CONFIG, igual), {});
    assert.deepEqual(A.cambiosDelEncabezado(BORRADOR, CONFIG, {...igual, fecha_corte: '2025-11-30', resultado_acumulado: ' 1.234,56 ',
        ambitos: [{ambito: 'activos', nota: ' Sin activos '}]}),
    {fecha_corte: '2025-11-30', resultado_acumulado: '1.234,56', ambitos_no_aplican: [{ambito: 'activos', nota: 'Sin activos'}]});
    const conAmbito = {...BORRADOR, ambitos_no_aplican: [{ambito: 'activos', nota: 'Sin activos'}], resultado_acumulado: '10.00'};
    assert.deepEqual(A.cambiosDelEncabezado(conAmbito, CONFIG, {...igual, resultado_acumulado: '10.00', ambitos: [{ambito: 'activos', nota: 'Sin activos'}]}), {});
    assert.deepEqual(A.cambiosDelEncabezado(conAmbito, CONFIG, {...igual, resultado_acumulado: '', ambitos: []}),
        {resultado_acumulado: null, ambitos_no_aplican: []}, 'vaciar = null y quitar la declaración');
    const historial = {modalidad: 'historial', historial_desde: '2025-01-01', historial_hasta: '2025-06-30'};
    assert.deepEqual(A.cambiosDelEncabezado({...BORRADOR, fecha_corte: '2024-12-31'}, historial,
        {historial_hasta: '2025-09-30', fecha_corte: '2020-01-01'}), {historial_hasta: '2025-09-30'},
    'en historial se cambia el final del rango, no el corte');
});

test('captura directa: el conjunto completo, importes como se escribieron y vacío = null', () => {
    assert.deepEqual(A.lineasDeCaptura([
        {cuenta_id: 3, rubro: ' Bancos ', debe: '5.000,00', haber: ''},
        {cuenta_id: '', rubro: 'Sin cuenta', debe: '', haber: '  '},
        {cuenta_id: 12, rubro: 'Resultado', debe: '', haber: '1000', es_resultado_ejercicio: true}
    ]), [
        {cuenta_id: 3, rubro: 'Bancos', debe: '5.000,00', haber: null},
        {cuenta_id: null, rubro: 'Sin cuenta', debe: null, haber: null},
        {cuenta_id: 12, rubro: 'Resultado', debe: null, haber: '1000', es_resultado_ejercicio: true}
    ]);
});

test('captura directa: una fila vacía se marca en su posición y no se envía (REV-U2-5)', () => {
    const elegibles = [{id: 3, codigo: '1.1.02', nombre: 'Bancos', tipo: 'movimiento', activa: true},
        {id: 11, codigo: '3.1.01', nombre: 'Capital social', tipo: 'movimiento', activa: true}];
    assert.equal(A.filaVacia({}), true, 'la que añade «Añadir una cuenta»');
    assert.equal(A.filaVacia({cuenta_texto: '  ', rubro: '', debe: ' ', haber: '', es_resultado_ejercicio: true}), true);
    assert.equal(A.filaVacia({rubro: 'Sin cuenta todavía'}), false, 'una línea sin cuenta con su rubro sí va (queda pendiente)');
    assert.equal(A.filaVacia({debe: '0'}), false);
    const revision = A.revisarCaptura([
        {cuenta_texto: '1.1.02 · Bancos', rubro: 'Bancos', debe: '5.000,00', haber: ''},
        {},
        {cuenta_texto: '', rubro: 'Sin cuenta', debe: '', haber: '10'},
        {cuenta_texto: '3.1.01', rubro: '', debe: '', haber: '5.000,00'},
        {cuenta_texto: '', rubro: '', debe: '', haber: ''}
    ], elegibles);
    assert.deepEqual(revision.errores, {'lineas.1.cuenta_id': ['Fila vacía: escribe la cuenta o quítala.'],
        'lineas.4.cuenta_id': ['Fila vacía: escribe la cuenta o quítala.']}, 'en la posición de la tabla');
    assert.equal(revision.desconocidas, 0, 'una fila vacía no es una cuenta desconocida: no hace volver a leer la lista');
    assert.deepEqual(revision.filas.map(f => f.cuenta_id), [3, null, null, 11, null]);
    assert.deepEqual(A.revisarCaptura([{cuenta_texto: '1.1.02', rubro: 'Bancos', debe: '1', haber: ''},
        {cuenta_texto: '', rubro: 'Pendiente', debe: '', haber: ''}], elegibles).errores, {});
});

test('cuentas escritas que no están en la lista: error en su fila y cuántas son, para volver a leerla (REV-U2-6)', () => {
    const antes = [{id: 3, codigo: '1.1.02', nombre: 'Bancos', tipo: 'movimiento', activa: true}];
    const despues = antes.concat([{id: 40, codigo: '3.9.99', nombre: 'Utilidades de años anteriores', tipo: 'movimiento', activa: true}]);
    const captura = [{cuenta_texto: '3.9.99', rubro: 'Utilidades', debe: '', haber: '1000'}, {cuenta_texto: '1.1.02', debe: '1', haber: ''}];
    const vieja = A.revisarCaptura(captura, antes);
    assert.equal(vieja.desconocidas, 1);
    assert.deepEqual(vieja.errores, {'lineas.0.cuenta_id': ['Elige una cuenta de movimiento de la lista (código · nombre).']});
    const nueva = A.revisarCaptura(captura, despues);
    assert.deepEqual([nueva.desconocidas, nueva.errores, nueva.filas.map(f => f.cuenta_id)], [0, {}, [40, 3]],
        'con la lista vuelta a leer, la cuenta creada en otra pestaña se acepta');
    const decisiones = {2: {omitir: true, motivo: 'Subtotal'}, 8: {cuenta_texto: '3.9.99'}, 9: {cuenta_texto: '1.1.02 · Bancos'},
        10: {cuenta_texto: ''}};
    assert.deepEqual(A.cuentasDeLasDecisiones(decisiones, A.cuentasElegibles(antes)), {ids: {8: null, 9: 3, 10: null},
        errores: {'filas.8.cuenta_id': ['Elige una cuenta de movimiento de la lista (código · nombre).']}, desconocidas: 1});
    assert.deepEqual(A.cuentasDeLasDecisiones(decisiones, A.cuentasElegibles(despues)), {ids: {8: 40, 9: 3, 10: null}, errores: {},
        desconocidas: 0});
});

test('decisiones de un lote: por fila, ordenadas, y sus errores vuelven a su fila', () => {
    const {decisiones, posiciones} = A.decisionesDelLote({
        8: {cuenta_id: 12},
        2: {omitir: true, motivo: '  Subtotal del grupo  ', cuenta_id: 99},
        5: {omitir: false, cuenta_id: null, agrupar: false},      // nada decidido: no se envía
        6: {agrupar: true, es_resultado_ejercicio: true}
    });
    assert.deepEqual(decisiones, [{fila: 2, omitir: true, motivo: 'Subtotal del grupo'}, {fila: 6, agrupar: true, es_resultado_ejercicio: true},
        {fila: 8, cuenta_id: 12}]);
    assert.deepEqual(posiciones, [2, 6, 8]);
    assert.deepEqual(A.erroresDelLote({
        'decisiones.0.motivo': ['Escribe por qué se omite la fila.'],
        'decisiones.2.cuenta_id': ['La cuenta no existe o es de otra empresa.'],
        'filas.3.rubro': ['Quita los caracteres de control.'],
        'filas.4': ['La fila tiene más celdas que columnas el encabezado.'],
        'columnas.debe': ['Esa columna no está en el archivo.'],
        'decisiones.7.fila': ['Esa fila no está en el archivo.']
    }, posiciones), {
        'filas.2.motivo': ['Escribe por qué se omite la fila.'],
        'filas.8.cuenta_id': ['La cuenta no existe o es de otra empresa.'],
        'filas.3.rubro': ['Quita los caracteres de control.'],
        'filas.4.fila': ['La fila tiene más celdas que columnas el encabezado.'],
        'columnas.debe': ['Esa columna no está en el archivo.'],
        'decisiones.7.fila': ['Esa fila no está en el archivo.']
    });
    assert.deepEqual(A.filasConError({'filas.2.motivo': ['a'], 'filas.2.cuenta_id': ['b'], columnas: ['c']}), {2: ['a', 'b']});
    assert.equal(A.filaPorCorregir({estado: 'valida', errores: []}), false);
    assert.equal(A.filaPorCorregir({estado: 'sin_cuenta', errores: []}), true);
    assert.equal(A.filaPorCorregir({estado: 'valida', errores: ['x']}), true);
});

test('columnas: van en el envío solo si se cambiaron', () => {
    const lote = {columnas: {codigo: 'Código', rubro: 'Nombre', debe: 'Debe', haber: 'Haber', saldo: null}};
    assert.equal(A.columnasCambiadas(lote, {codigo: 'Código', rubro: 'Nombre', debe: 'Debe', haber: 'Haber', saldo: ''}), null);
    assert.deepEqual(A.columnasCambiadas(lote, {codigo: 'Código', rubro: 'Nombre', debe: '', haber: '', saldo: 'Debe'}),
        {codigo: 'Código', rubro: 'Nombre', debe: null, haber: null, saldo: 'Debe'});
});

test('cuentas: solo de movimiento y activas; lo escrito se resuelve por etiqueta o por código', () => {
    const plan = [{id: 1, codigo: '1', nombre: 'ACTIVO', tipo: 'grupo', activa: true},
        {id: 3, codigo: '1.1.02', nombre: 'Bancos', tipo: 'movimiento', activa: true},
        {id: 4, codigo: '1.1.03', nombre: 'Clientes', tipo: 'movimiento', activa: false}];
    const elegibles = A.cuentasElegibles(plan);
    assert.deepEqual(elegibles.map(c => c.id), [3]);
    assert.equal(A.etiquetaDeCuenta(plan[1]), '1.1.02 · Bancos');
    assert.equal(A.resolverCuenta('1.1.02 · Bancos', elegibles), 3);
    assert.equal(A.resolverCuenta(' 1.1.02 ', elegibles), 3);
    assert.equal(A.resolverCuenta('1.1.02 · Otro nombre', elegibles), 3);
    assert.equal(A.resolverCuenta('', elegibles), '');
    assert.equal(A.resolverCuenta('1.1.03', elegibles), null, 'una inactiva no se elige');
    assert.equal(A.resolverCuenta('1', elegibles), null, 'un grupo no se elige');
});

test('respaldo: la excepción hace falta solo con saldos y sin respaldo vigente', () => {
    const vigente = {clase: 'respaldo', estado: 'vigente'}, anulado = {clase: 'respaldo', estado: 'anulado'};
    const lote = {clase: 'importacion', estado: 'aplicado'};
    assert.equal(A.necesitaExcepcion(BORRADOR, []), true);
    assert.equal(A.necesitaExcepcion(BORRADOR, [lote, anulado]), true, 'el archivo de saldos y un anulado no respaldan');
    assert.equal(A.necesitaExcepcion(BORRADOR, [lote, vigente]), false);
    assert.equal(A.necesitaExcepcion({...BORRADOR, sin_saldos: true}, []), false, 'sin saldos no hay nada que respaldar');
    assert.equal(A.necesitaExcepcion(null, []), false);
    assert.deepEqual(A.respaldosVigentes([lote, vigente, anulado]), [vigente]);
});

test('archivos de saldos: los de auxiliares no lo son y solo se ofrece el más reciente sin llevar (REV-U2-1 y REV-U2-4)', () => {
    // `archivos[]` de GET apertura/<id>/: del más reciente al más antiguo, lotes y respaldos juntos (C6-A §6.6)
    const lote = (id, tipo, estado, subido_en) => ({clase: 'importacion', id, tipo, estado, nombre: `lote-${id}.csv`, subido_en});
    const auxiliares = lote(9, 'auxiliares', 'vista_previa', '2026-11-18T16:20:00.000000+00:00');
    const respaldo = {clase: 'respaldo', id: 50, estado: 'vigente', subido_en: '2026-11-18T16:19:00.000000+00:00'};
    const sinLlevar = lote(3, 'saldos', 'vista_previa', '2026-11-18T16:15:00.000000+00:00');
    const llevado = lote(2, 'saldos', 'aplicado', '2026-11-18T16:10:00.000000+00:00');
    const viejo = lote(1, 'saldos', 'vista_previa', '2026-11-18T16:05:00.000000+00:00');
    assert.deepEqual(A.lotesDeSaldos([auxiliares, respaldo, sinLlevar, llevado, viejo]).map(a => a.id), [3, 2, 1]);
    assert.equal(A.lotePendiente([auxiliares, respaldo, sinLlevar, llevado, viejo]).id, 3, 'el de saldos, no el de auxiliares');
    assert.equal(A.lotePendiente([{...auxiliares, estado: 'aplicado'}, respaldo, llevado, viejo]), null,
        'llevado uno más reciente, el viejo sin llevar ya no se ofrece');
    assert.equal(A.lotePendiente([auxiliares]), null, 'un lote de auxiliares solo no es un archivo de saldos por llevar');
    assert.equal(A.lotePendiente([viejo, sinLlevar]).id, 3, 'el más reciente por su fecha, aunque llegue en otro orden');
    assert.equal(A.lotePendiente([viejo, llevado]), null);
    assert.equal(A.lotePendiente([lote(4, 'saldos', 'descartado', '2026-11-18T16:30:00.000000+00:00'), viejo]), null);
    assert.equal(A.lotePendiente(undefined), null);
    assert.equal(A.necesitaExcepcion(BORRADOR, [auxiliares, sinLlevar]), true, 'ningún lote es respaldo');
});

test('lo que sigue al asiento inicial: enlace solo con la función disponible y, si se pide, con la acción del rol (REV-U2-7)', () => {
    const manuales = {estado: 'disponible', texto: null, acciones: {ver: true, registrar: true, confirmar: true, reversar: true}};
    assert.deepEqual(A.siguientePaso(manuales, 'registrar'), {enlace: true, nota: ''});
    const consulta = {...manuales, acciones: {ver: true, registrar: false, confirmar: false, reversar: false}};
    assert.deepEqual(A.siguientePaso(consulta, 'registrar'), {enlace: false, nota: 'tu perfil o el plan solo permiten consultarlo.'},
        'a Consulta (o con el plan vencido) no se le ofrece «Registrar»');
    assert.deepEqual(A.siguientePaso(consulta), {enlace: true, nota: ''}, 'sin acción pedida basta con que esté disponible (cartera)');
    const pendiente = {estado: 'modulo_pendiente', texto: 'El registro de asientos manuales está en construcción.', acciones: {ver: false}};
    assert.deepEqual(A.siguientePaso(pendiente, 'registrar'), {enlace: false, nota: pendiente.texto});
    assert.deepEqual(A.siguientePaso(undefined, 'registrar'), {enlace: false, nota: 'todavía no disponible.'});
});

test('confirmar: el cuerpo, las cuentas aceptadas una por una y el motivo de la excepción', () => {
    assert.deepEqual(A.cuerpoDeConfirmar({revisado: true, nota: ' Revisada ', aceptadas: ['4', 2], excepcion: false, motivo: 'no se envía'}),
        {revisado: true, nota: 'Revisada', incompletos_aceptados: [4, 2]});
    assert.deepEqual(A.cuerpoDeConfirmar({revisado: false, aceptadas: [], excepcion: true, motivo: '  El contador entrega   el balance  '}),
        {revisado: false, nota: '', incompletos_aceptados: [], excepcion_respaldo: true, excepcion_motivo: 'El contador entrega el balance'});
    assert.deepEqual(A.incompletas([{codigo: 'sin_cuenta_declarada'}, {codigo: 'auxiliar_incompleto', linea_id: 1},
        {codigo: 'auxiliar_incompleto', linea_id: 3}, {codigo: 'auxiliar_incompleto', linea_id: 1}]), [1, 3]);
    assert.match(A.revisarMotivo('corto'), /al menos 20/);
    assert.equal(A.revisarMotivo('El contador entrega el balance firmado.'), null);
    assert.match(A.revisarMotivo('x'.repeat(501)), /hasta 500/);
    assert.equal(A.textoDeExcepcion(null), '');
    assert.equal(A.textoDeExcepcion({motivo: 'El contador entrega el balance firmado la próxima semana.', por: 'duena.demo',
        en: '2026-11-17T23:08:26.025442+00:00'}, formato.fechaHora),
    'Confirmada sin respaldo por duena.demo el 17/11/2026 18:08: El contador entrega el balance firmado la próxima semana.');
    assert.deepEqual(A.consultaDelDiario({fecha_corte: '2025-12-31', asiento: {fecha: '2025-12-31'}}), {desde: '2025-12-31', hasta: '2025-12-31'});
    assert.deepEqual(A.consultaDelDiario(null), {});
});

test('archivos: la extensión y el peso se miran antes de subir; el error vuelve al campo', () => {
    const tabla = {bytes: 2 * 1048576, extensiones: ['.csv', '.xlsx'], texto: 'CSV (UTF-8) o XLSX, hasta 2 MB y 5 000 filas.'};
    const peticion = {bytes: 10 * 1048576};
    assert.equal(A.revisarArchivo(null, tabla, peticion), 'Elige un archivo.');
    assert.equal(A.revisarArchivo({name: 'saldos.CSV', size: 300}, tabla, peticion), null);
    assert.match(A.revisarArchivo({name: 'balance.pdf', size: 300}, tabla, peticion), /no es de un tipo admitido: CSV/);
    assert.match(A.revisarArchivo({name: 'saldos.xlsx', size: 3 * 1048576}, tabla, peticion), /pesa 3 MB y el máximo es 2 MB/);
    assert.equal(A.revisarArchivo({name: 'saldos.csv', size: 0}, tabla, peticion), 'El archivo está vacío.');
    const respaldo = {bytes: 8 * 1048576, extensiones: ['.pdf', '.jpg', '.jpeg', '.png', '.xlsx', '.csv']};
    assert.match(A.revisarArchivo({name: 'escaneo.pdf', size: 12 * 1048576}, respaldo, peticion), /máximo es 8 MB/);
    // un 413 de nginx (HTML) y un 400 del lector, tal como los clasifica el cliente común
    const grande = clasificar({estado: 413, datos: null});
    assert.equal(grande.tipo, 'grande');
    assert.deepEqual(A.erroresDelArchivo(grande), {archivo: [grande.texto]});
    const formatoMalo = clasificar({estado: 400, datos: {error: 'No se pudo leer el archivo.', codigo: 'formato',
        errores: {archivo: ['No se pudo leer el archivo.']}}});
    assert.deepEqual(A.erroresDelArchivo(formatoMalo), {archivo: ['No se pudo leer el archivo.']});
    const sinCampo = clasificar({estado: 400, datos: {error: 'El archivo pesa más de 2 MB.', codigo: 'archivo_grande'}});
    assert.deepEqual(A.erroresDelArchivo(sinCampo), {archivo: ['El archivo pesa más de 2 MB.']}, 'antes de P9 solo venía en error');
});

test('bloqueos del plan de cuentas: enlazan a la cuenta o al plan', () => {
    const lineas = [{id: 7, cuenta: {id: 21, codigo: '1.1.09'}}];
    assert.deepEqual(A.arreglo({codigo: 'cuenta_sin_clase', lineas: [7]}, lineas),
        {pagina: 'cuentas', consulta: {cuenta: 21}, texto: 'Abrir la cuenta 1.1.09'});
    assert.deepEqual(A.arreglo({codigo: 'cuenta_inactiva', lineas: [7, 8]}, lineas),
        {pagina: 'cuentas', consulta: {}, texto: 'Abrir el plan de cuentas'});
    assert.equal(A.arreglo({codigo: 'apertura_desbalanceada', debe: '10000.00', haber: '9950.00'}, lineas), null);
});

test('textos de los valores del modelo y tonos de las etiquetas', () => {
    assert.equal(A.texto(A.FUENTES, 'inicio_actividades'), 'Inicio de actividades');
    assert.equal(A.texto(A.FUENTES, 'otra'), 'otra');
    assert.equal(A.ESTADOS.en_revision, 'En revisión');
    assert.equal(A.TONO.confirmada, 'completada');
    assert.equal(A.plural(1, 'línea', 'líneas'), '1 línea');
    assert.equal(A.plural(3, 'línea', 'líneas'), '3 líneas');
});
