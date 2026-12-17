/* Lógica sin DOM de la «Cartera inicial» (static/contabilidad/js/cartera_comun.js, paquete U4). `node --test tests/frontend/`.
   Las formas son las de la API (lista única, entrada 7; interfaz-pendiente/P4.md), con datos ficticios; lo que el servidor
   acepta de cada envío lo prueba tests/test_pagina_cartera.py contra la API real. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const C = require('../../static/contabilidad/js/cartera_comun.js');
const {formato} = require('../../static/contabilidad/js/api.js');

const importe = formato.importe;

test('las rutas son las de la cartera inicial (P4) y la lista de cuentas', () => {
    assert.equal(C.ruta('cartera'), 'apertura/cartera/');
    assert.equal(C.ruta('documento', 3), 'apertura/cartera/3/');
    assert.equal(C.ruta('aplicaciones', 3), 'apertura/cartera/3/aplicaciones/');
    for (const accion of ['anular', 'contabilizar', 'recontabilizar', 'descargar']) {
        assert.equal(C.ruta(accion, 9), `apertura/cartera/aplicaciones/9/${accion}/`);
    }
    assert.equal(C.ruta('cuentas'), 'cuentas/');
    assert.throws(() => C.ruta('documento'), /necesita un id/);
});

test('acciones: la del rol y la capacidad del documento o del cobro', () => {
    const contador = {acciones: {ver: true, cobrar: true, anular: true}}, consulta = {acciones: {ver: true, cobrar: false, anular: false}};
    const propio = {capacidades: {cobrar: true, descargar_saldo: true}}, vinculado = {capacidades: {cobrar: false, descargar_saldo: false}};
    assert.deepEqual(C.accionesDeLaFila(contador, propio), {cobrar: true, descargar: true});
    assert.deepEqual(C.accionesDeLaFila(contador, vinculado), {cobrar: false, descargar: false});
    assert.deepEqual(C.accionesDeLaFila(consulta, propio), {cobrar: false, descargar: false});
    const cobro = {capacidades: {anular: true, contabilizar: true, recontabilizar: false}};
    assert.deepEqual(C.accionesDeLaAplicacion(contador, cobro), {anular: true, contabilizar: true, recontabilizar: false});
    assert.ok(Object.values(C.accionesDeLaAplicacion(consulta, cobro)).every(v => v === false));
    assert.deepEqual(C.acciones({}), {ver: false, cobrar: false, anular: false});   // plan vencido: todo falso
});

test('las contrapartidas: de movimiento, activas, otra que la del documento y, en un cobro o un pago, sin resultados', () => {
    const cuentas = [{id: 2, codigo: '1.1.01', nombre: 'Caja', tipo: 'movimiento', activa: true, clase: 'activo'},
        {id: 3, codigo: '1.1.02', nombre: 'Bancos', tipo: 'movimiento', activa: true, clase: 'activo'},
        {id: 4, codigo: '1.1.03', nombre: 'Clientes', tipo: 'movimiento', activa: true, clase: 'activo'},
        {id: 10, codigo: '1.1', nombre: 'Corriente', tipo: 'grupo', activa: true, clase: 'activo'},
        {id: 11, codigo: '1.1.09', nombre: 'Vieja', tipo: 'movimiento', activa: false, clase: 'activo'},
        {id: 12, codigo: '6.1.01', nombre: 'Gastos', tipo: 'movimiento', activa: true, clase: 'gasto'}];
    assert.deepEqual(C.contrapartidas(cuentas, 'cobro', 4).map(c => c.id), [2, 3]);
    assert.deepEqual(C.contrapartidas(cuentas, 'otro_descargo', 4).map(c => c.id), [2, 3, 12]);
    assert.deepEqual(C.contrapartidas(null, 'pago', 4), []);
});

test('el cuerpo del cobro, del pago y del otro descargo: el tipo de la naturaleza, el medio solo en tesorería', () => {
    assert.deepEqual(C.cuerpoDeAplicacion('cliente', {tipo: 'cobro', fecha: '2026-01-15', importe: ' 500,00 ', medio: 'transferencia',
        referencia: ' TRX-DEMO-1 ', nota: '', cuenta_contrapartida_id: '3', subtipo: 'ajuste'}),
    {tipo: 'cobro', fecha: '2026-01-15', importe: '500,00', medio: 'transferencia', referencia: 'TRX-DEMO-1', cuenta_contrapartida_id: 3});
    assert.deepEqual(C.cuerpoDeAplicacion('proveedor', {tipo: 'cobro', fecha: '2026-01-20', importe: '100', medio: 'efectivo'}),
        {tipo: 'pago', fecha: '2026-01-20', importe: '100', medio: 'efectivo'});   // un proveedor se paga
    assert.deepEqual(C.cuerpoDeAplicacion('cliente', {tipo: 'otro_descargo', subtipo: 'retencion_recibida', fecha: '2026-01-21', importe: '20',
        medio: 'efectivo', referencia: 'RET-001', nota: 'Retención del 1 %.'}),
    {tipo: 'otro_descargo', subtipo: 'retencion_recibida', fecha: '2026-01-21', importe: '20', referencia: 'RET-001', nota: 'Retención del 1 %.'});
    assert.deepEqual(C.subtiposDe('proveedor').map(s => s[0]), ['nota_credito', 'ajuste']);
    assert.deepEqual(C.subtiposDe('cliente').map(s => s[0]), ['retencion_recibida', 'nota_credito', 'ajuste']);
});

test('sin archivo ni referencia se avisa que quedará «Sin respaldo», sin impedirlo', () => {
    assert.match(C.avisoDeRespaldo({tipo: 'cobro', referencia: ' '}, null), /quedará marcado «Sin respaldo»/);
    assert.equal(C.avisoDeRespaldo({tipo: 'cobro', referencia: 'TRX-1'}, null), null);
    assert.equal(C.avisoDeRespaldo({tipo: 'cobro', referencia: ''}, {name: 'r.pdf'}), null);
    assert.match(C.avisoDeRespaldo({tipo: 'otro_descargo', referencia: 'RET-1'}, null), /necesita su archivo/);   // la referencia no basta
    assert.equal(C.avisoDeRespaldo({tipo: 'otro_descargo', referencia: ''}, {name: 'retencion.pdf'}), null);
});

test('el archivo del respaldo: PDF, JPG o PNG hasta 5 MB (no el de la apertura, 8 MB) y el 413', () => {
    const peticion = {bytes: 10 * 1024 * 1024};
    assert.equal(C.revisarArchivo(null, peticion), null);
    assert.equal(C.revisarArchivo({name: 'cobro.PDF', size: 1000}, peticion), null);
    assert.match(C.revisarArchivo({name: 'cobro.webp', size: 1000}, peticion), /PDF, JPG o PNG, hasta 5 MB/);
    assert.match(C.revisarArchivo({name: 'cobro.pdf', size: 6 * 1024 * 1024}, peticion), /máximo es 5 MB/);
    assert.match(C.revisarArchivo({name: 'cobro.png', size: 0}, peticion), /vacío/);
    assert.deepEqual(C.erroresDeAplicacion({tipo: 'grande', texto: 'Reduce el archivo.'}), {archivo: ['Reduce el archivo.']});
    assert.deepEqual(C.erroresDeAplicacion({tipo: 'validacion', errores: {importe: ['Supera el saldo.']}}), {importe: ['Supera el saldo.']});
});

test('anular, contabilizar y recontabilizar: lo escrito, sin lo vacío', () => {
    assert.deepEqual(C.cuerpoDeAnular({motivo: ' Se registró dos veces. ', fecha: ''}), {motivo: 'Se registró dos veces.'});
    assert.deepEqual(C.cuerpoDeAnular({motivo: 'Período cerrado', fecha: '2026-02-01'}), {motivo: 'Período cerrado', fecha: '2026-02-01'});
    assert.deepEqual(C.cuerpoDeContabilizar({cuenta_contrapartida_id: '2', fecha: ''}), {cuenta_contrapartida_id: 2});
    assert.deepEqual(C.cuerpoDeContabilizar({cuenta_contrapartida_id: '', fecha: ''}), {});
    assert.deepEqual(C.cuerpoDeRecontabilizar({motivo: 'La apertura movió el documento.', fecha: ''}), {motivo: 'La apertura movió el documento.'});
});

test('casar una respuesta con su fila: el documento vigente del linaje, por auxiliar.id o por raiz', () => {
    const filas = [{id: 1, raiz: 1, saldo: '2000.00'}, {id: 2, raiz: 2, saldo: '1000.00'}];
    assert.equal(C.casar(filas, {auxiliar: {id: 2}, aplicacion: {raiz: 2}}), 1);
    // tras un ajuste o una sustitución la respuesta trae el sucesor (id 5), del mismo linaje (raiz 1)
    assert.equal(C.casar(filas, {auxiliar: {id: 5, saldo_inicial: '2000.00', aplicado: '500.00', saldo: '1500.00'}, aplicacion: {raiz: 1}}), 0);
    assert.equal(C.casar(filas, {auxiliar: {id: 9}, aplicacion: {raiz: 9}}), -1);
    assert.equal(C.casar([{id: 5, raiz: 1}], {auxiliar: {id: 5}}), 0);
    const nueva = C.filaActualizada(filas[0], {id: 5, saldo_inicial: '2000.00', aplicado: '500.00', saldo: '1500.00'});
    assert.deepEqual([nueva.id, nueva.raiz, nueva.aplicado, nueva.saldo], [5, 1, '500.00', '1500.00']);
});

test('los totales de una respuesta de escritura: los de su cartera, sin el lado contrario, y solo si es la que se ve', () => {
    const totales = {documentos: 2, saldo_inicial: '3000.00', aplicado: '0.00', saldo: '3000.00', sin_detalle: '0.00'};
    assert.deepEqual(C.totalesActualizados(totales, {tipo: 'cliente', saldo_inicial: '3000.00', aplicado: '500.00', saldo: '2500.00'}, 'cliente'),
        {documentos: 2, saldo_inicial: '3000.00', aplicado: '500.00', saldo: '2500.00', sin_detalle: '0.00'});
    assert.equal(C.totalesActualizados(totales, {tipo: 'proveedor', saldo: '0.00'}, 'cliente'), totales);
    assert.equal(C.totalesActualizados(totales, undefined, 'cliente'), totales);
});

test('los textos: vínculo, «Sin respaldo», qué es, su contabilidad, su diario y el registro', () => {
    assert.equal(C.textoDeVinculo(null), null);
    assert.deepEqual(C.textoDeVinculo({tipo: 'cxc', id: 2, numero: '001-001-000000002', roto: false, url: '/pos/ctas/collect/'}),
        {texto: 'Se cobra en Cuentas por cobrar (001-001-000000002).', url: '/pos/ctas/collect/'});
    assert.equal(C.textoDeVinculo({tipo: 'cxp', id: 3, roto: true, url: null}, '/contabilidad/apertura/?paso=auxiliares').url,
        '/contabilidad/apertura/?paso=auxiliares');
    assert.equal(C.marcaDeLaFila({aplicaciones_sin_respaldo: 2}), 'Sin respaldo (2)');
    assert.equal(C.marcaDeLaFila({aplicaciones_sin_respaldo: 0}), '');
    assert.equal(C.sinRespaldo({sin_respaldo: true}), true);
    assert.equal(C.sinRespaldo({sin_respaldo: null}), false);   // null no se pinta
    assert.equal(C.queEs({tipo: 'cobro', medio: 'transferencia', referencia: 'TRX-1'}), 'Cobro · Transferencia · TRX-1');
    assert.equal(C.queEs({tipo: 'otro_descargo', subtipo: 'retencion_recibida', medio: ''}), 'Otro descargo · Retención recibida');
    assert.deepEqual(C.contabilidadDe({contabilidad: {estado: 'con_excepcion', excepciones: [{codigo: 'cuenta_sin_configurar', texto: 'Falta la cuenta.'}]}}),
        {estado: 'con_excepcion', texto: 'Sin contabilizar (excepción)', excepciones: ['Falta la cuenta.']});
    assert.match(C.contabilidadDe({contabilidad: {estado: 'confirmado', anulacion_pendiente: true, excepciones: []}}).texto, /Reverso pendiente/);
    assert.equal(C.contabilidadDe({contabilidad: {estado: 'confirmado', divergente: true, excepciones: []}}).estado, 'divergente');
    assert.deepEqual(C.consultaDelDiario({id: 4, fecha: '2026-01-15'}),
        {origen_tipo: 'aplicacion_auxiliar', origen_id: 4, desde: '2026-01-15', hasta: '2026-01-15'});
    const registrado = {aplicacion: {tipo: 'cobro', importe: '500.00', sin_respaldo: false, contabilidad: {estado: 'confirmado', asiento: {id: 2, numero: '2026-000001'}, excepciones: []}},
        auxiliar: {saldo: '1500.00'}, repetido: false};
    assert.equal(C.textoDelRegistro(registrado, 'cliente', importe), 'Cobro de 500,00 registrado y contabilizado (asiento 2026-000001). Saldo del documento: 1.500,00.');
    const sinCuenta = {aplicacion: {tipo: 'pago', importe: '200.00', sin_respaldo: true, contabilidad: {estado: 'con_excepcion',
        excepciones: [{texto: 'Falta la cuenta de contrapartida.'}]}}, auxiliar: {saldo: '800.00'}};
    assert.match(C.textoDelRegistro(sinCuenta, 'proveedor', importe), /^Pago de 200,00 registrado, sin contabilizar todavía: Falta la cuenta de contrapartida\..*«Sin respaldo»/);
    assert.match(C.textoDelRegistro({repetido: true}, 'cliente', importe), /ya estaba guardado/);
});
