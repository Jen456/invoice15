/* Lógica sin DOM del detalle de los saldos de la apertura y de lo que el asistente pinta del servidor unido
   (static/contabilidad/js/auxiliares_comun.js, paquete U4). `node --test tests/frontend/`. Las formas son las de la API
   (lista única, entradas 5 y 6; interfaz-pendiente/P1.md, P2.md, P3.md, P7.md y P8.md), con datos ficticios; lo que el
   servidor acepta de cada envío lo prueba tests/test_pagina_auxiliares.py contra la API real. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const X = require('../../static/contabilidad/js/auxiliares_comun.js');
const {formato} = require('../../static/contabilidad/js/api.js');

const importe = formato.importe, fecha = formato.fecha, fechaHora = formato.fechaHora;

test('las rutas son las de P1, la importación, los productos del kardex y la guarda', () => {
    assert.equal(X.ruta('auxiliares', 3), 'apertura/3/auxiliares/');
    for (const accion of ['anular', 'vincular', 'desvincular', 'completar', 'partidas']) {
        assert.equal(X.ruta(accion, 7), `apertura/auxiliares/7/${accion}/`);
    }
    assert.equal(X.ruta('partida_anular', 2), 'apertura/partidas/2/anular/');
    assert.equal(X.ruta('importar', 3), 'apertura/3/importar/');
    assert.equal(X.ruta('lote', 9), 'apertura/importar/9/');
    assert.equal(X.ruta('productos'), 'kardex/productos/');
    assert.equal(X.ruta('guarda'), 'apertura/guarda-importacion/');
    assert.throws(() => X.ruta('anular'), /necesita un id/);
    assert.throws(() => X.ruta('borrar', 1), /Ruta desconocida/);
});

test('acciones: el rol que prepara y la capacidad de la lista o del auxiliar, las dos', () => {
    const preparar = {acciones: {preparar: true}}, consulta = {acciones: {ver: true, preparar: false}};
    assert.deepEqual(X.acciones(preparar, {agregar: true, reemplazar: false, importar: true}), {agregar: true, reemplazar: false, importar: true});
    assert.deepEqual(X.acciones(consulta, {agregar: true, reemplazar: true, importar: true}), {agregar: false, reemplazar: false, importar: false});
    assert.deepEqual(X.acciones(preparar, {}), {agregar: false, reemplazar: false, importar: false});
    const aux = {capacidades: {anular: true, vincular: false, desvincular: true, completar: true, partidas: false, cobrar: true}};
    assert.deepEqual(X.accionesDelAuxiliar(preparar, aux), {anular: true, vincular: false, desvincular: true, completar: true, partidas: false});
    assert.ok(Object.values(X.accionesDelAuxiliar(consulta, aux)).every(v => v === false));
});

test('las líneas que piden detalle, con su conciliación, y lo que falta o sobra', () => {
    const lineas = [{id: 1, cuenta: {codigo: '1.1.02', nombre: 'Bancos'}, detalle: 'banco', retirada: false},
        {id: 2, cuenta: {codigo: '1.1.03', nombre: 'Clientes'}, detalle: 'cliente', retirada: false},
        {id: 3, cuenta: {codigo: '3.1.01', nombre: 'Capital'}, detalle: '', retirada: false},
        {id: 4, cuenta: {codigo: '1.1.09', nombre: 'Retirada'}, detalle: 'cliente', retirada: true},
        {id: 5, cuenta: {codigo: '2.1.01', nombre: 'Proveedores'}, detalle: '', retirada: false}];
    const conciliacion = [{linea_id: 2, importe: '3000.00', ajustes: '0.00', detallado: '2000.00', diferencia: '1000.00', estado: 'incompleto'},
        {linea_id: 5, importe: '2500.00', ajustes: '0.00', detallado: '2500.00', diferencia: '0.00', estado: 'no_concilia'}];
    const filas = X.lineasConDetalle(lineas, conciliacion);
    assert.deepEqual(filas.map(f => f.linea.id), [1, 2, 5]);   // la de proveedores ya no declara detalle, pero lo tiene
    assert.equal(filas[0].conciliacion, null);
    assert.equal(X.textoDeDiferencia(conciliacion[0], importe), 'Falta detallar 1.000,00');
    assert.equal(X.textoDeDiferencia({diferencia: '-500.00'}, importe), 'Sobra 500,00');
    assert.equal(X.textoDeDiferencia({diferencia: '0.00'}, importe), 'Detalle completo');
    assert.match(X.textoDeDiferencia({diferencia: null}, importe), /pendiente/);   // nunca cero
});

test('la captura a mano: los campos por naturaleza, lo vacío no se envía y el producto sale de la lista', () => {
    const filas = [{tercero_identificacion: ' 0912345678 ', tercero_nombre: 'CLIENTE  FICTICIO', documento_numero: '1-1-101',
        documento_fecha: '2025-11-30', saldo_inicial: '2.000,00'}, {}, {tercero_identificacion: '0987654321', tercero_nombre: 'DOS',
        saldo_inicial: '1000', cxc_id: '4'}];
    const armado = X.cuerpoDeAgregar('cliente', filas, []);
    assert.deepEqual(armado.posiciones, [0, 2]);
    assert.deepEqual(armado.auxiliares[0], {tercero: {identificacion: '0912345678', nombre: 'CLIENTE FICTICIO'},
        documento: {numero: '1-1-101', fecha: '2025-11-30'}, saldo_inicial: '2.000,00'});
    assert.equal(armado.auxiliares[1].cxc_id, 4);
    // proveedores: la cuenta por pagar; «es otro documento» exige la nota
    const distinto = X.cuerpoDeAgregar('proveedor', [{tercero_identificacion: '0990000001001', tercero_nombre: 'P', saldo_inicial: '1',
        distinto_de_operativo: true, nota: ''}], []);
    assert.deepEqual(distinto.errores, {'auxiliares.0.nota': ['Escribe en la nota por qué este documento es distinto del que ya tiene la aplicación.']});
    // inventario: el producto escrito se resuelve con la lista de GET kardex/productos/
    const productos = [{id: 7, codigo: 'INV1', nombre: 'PRODUCTO INV1'}];
    const inv = X.cuerpoDeAgregar('inventario', [{inventario_producto: 'INV1 · PRODUCTO INV1', inventario_cantidad: '10',
        inventario_costo_unitario: '200'}, {inventario_producto: 'NO-EXISTE', inventario_cantidad: '1', inventario_costo_unitario: '1'}], productos);
    assert.deepEqual(inv.auxiliares[0], {inventario: {producto_id: 7, cantidad: '10', costo_unitario: '200'}});
    assert.deepEqual(Object.keys(inv.errores), ['auxiliares.1.inventario_producto']);
    // banco, activo y tributario: sus bloques
    assert.deepEqual(X.cuerpoDeAgregar('banco', [{banco_nombre: 'BANCO FICTICIO', banco_numero: '123', saldo_inicial: '5000',
        banco_saldo_extracto: '5200'}], []).auxiliares[0], {banco: {nombre: 'BANCO FICTICIO', numero: '123', saldo_extracto: '5200'}, saldo_inicial: '5000'});
    assert.deepEqual(X.cuerpoDeAgregar('tributario', [{tributario_concepto: 'iva_por_pagar', tributario_periodo: '2025-12', saldo_inicial: '80'}], [])
        .auxiliares[0], {tributario: {concepto: 'iva_por_pagar', periodo: '2025-12'}, saldo_inicial: '80'});
});

test('los errores del servidor van a la fila y al campo de la captura', () => {
    const errores = {'auxiliares.0.tercero.identificacion': ['Escribe la identificación.'], 'auxiliares.1.saldo_inicial': ['Mayor que cero.'],
        'auxiliares.1.documento.fecha': ['Posterior al corte.'], 'auxiliares.1': ['Cada auxiliar es un objeto.'],
        'auxiliares.0.documento': ['Envía estos datos como un objeto.'], linea_id: ['Elige la línea.']};
    assert.deepEqual(X.erroresDeLaCaptura('cliente', errores, [0, 2]), {
        'auxiliares.0.tercero_identificacion': ['Escribe la identificación.'], 'auxiliares.2.saldo_inicial': ['Mayor que cero.'],
        'auxiliares.2.documento_fecha': ['Posterior al corte.'], 'auxiliares.2.fila': ['Cada auxiliar es un objeto.'],
        'auxiliares.0.fila': ['Envía estos datos como un objeto.'], linea_id: ['Elige la línea.']});
    assert.deepEqual(X.erroresDeLaCaptura('inventario', {'auxiliares.0.inventario.producto_id': ['Elige el producto.']}, [3]),
        {'auxiliares.3.inventario_producto': ['Elige el producto.']});
    // los nombres de los campos son los que encuentra fp.pintarErrores en una fila (`<lista>.<n>.<palabra>`)
    for (const grupo of Object.keys(X.CAMPOS)) {
        for (const campo of X.CAMPOS[grupo]) assert.match(`auxiliares.0.${campo[0]}`, /^([a-z_]+)\.(\d+)\.([A-Za-z_]\w*)$/);
    }
});

test('el 409 auxiliar_duplica_operativo del alta, por la fila de la tabla', () => {
    const datos = {codigo: 'auxiliar_duplica_operativo', documentos: [{posicion: 1, cxc_id: 3, numero: '001-001-000000001'}]};
    assert.deepEqual(X.duplicadosDeLaCaptura(datos, [0, 4]), {4: {campo: 'cxc_id', id: 3, numero: '001-001-000000001'}});
    assert.deepEqual(X.duplicadosDeLaCaptura({documentos: [{posicion: 0, cxp_id: 8, numero: '001-002-000000271'}]}, [2]),
        {2: {campo: 'cxp_id', id: 8, numero: '001-002-000000271'}});
});

test('desvincular: el motivo y, si es otro documento, la casilla con su nota en el mismo envío', () => {
    assert.deepEqual(X.cuerpoDeDesvincular({motivo: ' Se cobra  aquí ', distinto: false, nota: 'x'}), {motivo: 'Se cobra aquí'});
    assert.deepEqual(X.cuerpoDeDesvincular({motivo: 'Vinculada por error.', distinto: true, nota: ' Es otra factura. '}),
        {motivo: 'Vinculada por error.', distinto_de_operativo: true, nota: 'Es otra factura.'});
    const r409 = {codigo: 'auxiliar_duplica_operativo', datos: {documentos: [{auxiliar_id: 1, cxc_id: 2, numero: '001-001-000000002'}]}};
    assert.deepEqual(X.duplicadoDeDesvincular(r409), {campo: 'cxc_id', id: 2, numero: '001-001-000000002'});
    assert.deepEqual(X.duplicadoDeDesvincular({codigo: 'auxiliar_duplica_operativo', datos: {documentos: [{auxiliar_id: 1, cxp_id: 5, numero: 'N'}]}}),
        {campo: 'cxp_id', id: 5, numero: 'N'});
    assert.equal(X.duplicadoDeDesvincular({codigo: 'sin_vinculo', datos: {}}), null);
});

test('completar y partidas: solo lo escrito, con las posiciones para los errores', () => {
    assert.deepEqual(X.cuerpoDeCompletar(['vencimiento', 'clave_acceso'], {vencimiento: '2026-02-01', clave_acceso: ' ', documento_total: '9'}),
        {campos: {vencimiento: '2026-02-01'}});
    const armado = X.cuerpoDePartidas([{tipo: 'deposito_transito', fecha: '2025-12-30', referencia: 'DEP-1', importe: '200'}, {tipo: 'otra'},
        {tipo: 'otra', sentido: 'egreso', importe: '50', descripcion: 'Comisión'}, {tipo: 'cheque_pendiente', sentido: 'ingreso', importe: '10'}]);
    assert.deepEqual(armado.posiciones, [0, 2, 3]);
    assert.deepEqual(armado.partidas, [{tipo: 'deposito_transito', importe: '200', fecha: '2025-12-30', referencia: 'DEP-1'},
        {tipo: 'otra', importe: '50', sentido: 'egreso', descripcion: 'Comisión'}, {tipo: 'cheque_pendiente', importe: '10'}]);
    assert.deepEqual(X.erroresDePartidas({'partidas.1.importe': ['x'], 'partidas.0': ['y'], partidas: ['z']}, [0, 2]),
        {'partidas.2.importe': ['x'], 'partidas.0.fila': ['y'], partidas: ['z']});
});

test('un auxiliar en la tabla: lo que lo identifica y su vínculo (roto, sin la página de cobro)', () => {
    const cliente = {tercero: {nombre: 'CLIENTE', identificacion: '0912345678'}, documento: {numero: '001-001-000000101', fecha: '2025-11-30', vencimiento: null}};
    assert.deepEqual(X.descripcionDe(cliente), {principal: 'CLIENTE · 0912345678', secundario: 'Documento 001-001-000000101 · del 2025-11-30'});
    assert.match(X.descripcionDe({inventario: {producto: {codigo: 'INV1', nombre: 'P', existe: false}, cantidad: 10, costo_unitario: '200.000000', almacen: ''}}).principal,
        /ya no está en el catálogo/);
    const vigente = X.textoDeVinculo({tipo: 'cxc', id: 2, numero: '001-001-000000002', estado: 'no_concilia', saldo_operativo_al_corte: '600.00',
        url: '/pos/ctas/collect/'}, importe);
    assert.equal(vigente.url, '/pos/ctas/collect/');
    assert.match(vigente.texto, /al corte tenía 600,00/);
    const roto = X.textoDeVinculo({tipo: 'cxp', id: 9, numero: '001-002-000000271', estado: 'roto', url: null}, importe);
    assert.equal(roto.url, null);
    assert.match(roto.texto, /Desvincúlalo con su motivo/);
    assert.equal(X.textoDeVinculo(null, importe), null);
});

test('el archivo antes de subirlo: el límite de los auxiliares (no el de la tabla) y el de nginx', () => {
    const auxiliares = {bytes: 5 * 1024 * 1024, filas: 20000, extensiones: ['.csv', '.xlsx'], texto: 'CSV (UTF-8) o XLSX, hasta 5 MB y 20 000 filas.'};
    const peticion = {bytes: 10 * 1024 * 1024};
    assert.equal(X.revisarArchivo({name: 'cartera.csv', size: 3 * 1024 * 1024}, auxiliares, peticion), null);   // la tabla admite 2 MB
    assert.match(X.revisarArchivo({name: 'cartera.csv', size: 6 * 1024 * 1024}, auxiliares, peticion), /máximo es 5 MB/);
    assert.match(X.revisarArchivo({name: 'cartera.pdf', size: 10}, auxiliares, peticion), /no es de un tipo admitido/);
    assert.equal(X.revisarArchivo(null, auxiliares, peticion), 'Elige un archivo.');
    assert.deepEqual(X.erroresDelArchivo({tipo: 'grande', texto: 'Pesa más de 10 MB.'}), {archivo: ['Pesa más de 10 MB.']});
    assert.deepEqual(X.erroresDelArchivo({tipo: 'validacion', codigo: 'formato', texto: 'Separado con tabuladores.', errores: {}}),
        {archivo: ['Separado con tabuladores.']});
    assert.deepEqual(X.lotesDeAuxiliares([{clase: 'importacion', tipo: 'saldos', id: 1}, {clase: 'importacion', tipo: 'auxiliares', id: 2},
        {clase: 'respaldo', id: 3}]).map(l => l.id), [2]);
});

test('el lote: su resumen en vista previa y aplicado, las decisiones por fila y sus errores', () => {
    const previa = {estado: 'vista_previa', resumen: {filas: 3, validas: 2, con_error: 1, omitidas: 0, saldo: '3000.00', en_la_linea: 1}};
    assert.match(X.textoDelLote(previa, fechaHora, importe), /3 filas leídas: 2 filas listas, 1 con error, 0 omitidas; las listas suman 3\.000,00\. La línea ya tiene 1 auxiliar/);
    const aplicado = {estado: 'aplicado', aplicado_por: 'propietario.demo', aplicado_en: '2026-11-18T14:30:00+00:00',
        resumen: {filas: 3, validas: 2, con_error: 0, omitidas: 1, saldo: '3000.00', creados: 2, anulados: 0, modo: 'agregar'}};
    assert.equal(X.textoDelLote(aplicado, fechaHora, importe),
        'Aplicado por propietario.demo el 18/11/2026 09:30 (agregado al detalle): 2 auxiliares creados, 1 fila omitida; suma 3.000,00.');
    assert.equal(X.aplicado(aplicado), true);
    const armado = X.decisionesDelLote({4: {omitir: true, motivo: ' fila del  total '}, 2: {omitir: false, motivo: 'x'}, 7: {omitir: true}});
    assert.deepEqual(armado, {decisiones: [{fila: 4, omitir: true, motivo: 'fila del total'}, {fila: 7, omitir: true, motivo: ''}], posiciones: [4, 7]});
    assert.deepEqual(X.erroresDelLote({'filas.4.tercero.identificacion': ['a'], 'filas.5': ['b'], 'decisiones.1.motivo': ['c'],
        'decisiones.0.fila': ['d'], 'columnas.saldo': ['e']}, [4, 7]),
    {'filas.4.fila': ['a', 'd'], 'filas.5.fila': ['b'], 'filas.7.motivo': ['c'], 'columnas.saldo': ['e']});
    const lote = {columnas_posibles: ['identificacion', 'nombre', 'saldo'], columnas: {identificacion: 'Id', nombre: 'Nombre', saldo: 'Saldo'}};
    assert.equal(X.columnasCambiadas(lote, {identificacion: 'Id', nombre: 'Nombre', saldo: 'Saldo'}), null);
    assert.deepEqual(X.columnasCambiadas(lote, {identificacion: 'Id', nombre: 'Nombre', saldo: ''}), {identificacion: 'Id', nombre: 'Nombre', saldo: null});
});

test('P2: los productos de las advertencias y de los bloqueos, y lo que se anula en el kardex', () => {
    const advertencia = {codigo: 'compra_anterior_al_corte', productos: [{producto: {id: 1, codigo: 'INV1', nombre: 'PRODUCTO INV1'},
        compras: [{id: 4, numero: '001-002-000000101'}], cantidad: 10, texto: 'INV1: la compra …'}]};
    assert.deepEqual(X.filasDeProductos(advertencia), [{id: 1, codigo: 'INV1', nombre: 'PRODUCTO INV1', texto: 'INV1: la compra …',
        kardex: '/contabilidad/kardex/?producto=1', compras: [{id: 4, numero: '001-002-000000101', url: '/pos/purchase/complete/4/'}]}]);
    // el bloqueo trae ids; la advertencia de producto_no_inventariado, {id, codigo, nombre}
    assert.deepEqual(X.filasDeProductos({productos: [3]}).map(p => [p.id, p.codigo, p.kardex]), [[3, null, '/contabilidad/kardex/?producto=3']]);
    // los ids de un bloqueo se nombran con lo que traen las advertencias de la misma validación
    const conocidos = X.productosConocidos([advertencia, {productos: [3]}, {productos: [{id: 7, codigo: 'AJENO', nombre: 'P'}]}]);
    assert.deepEqual(conocidos, {1: {codigo: 'INV1', nombre: 'PRODUCTO INV1'}, 7: {codigo: 'AJENO', nombre: 'P'}});
    assert.equal(X.filasDeProductos({productos: [1]}, conocidos)[0].codigo, 'INV1');
    assert.equal(X.filasDeProductos({productos: [{id: 7, codigo: 'AJENO', nombre: 'P'}]})[0].codigo, 'AJENO');
    assert.deepEqual(X.movimientosAnulables({codigo: 'saldo_inicial_posterior', productos: [1], movimientos: [1, 2], de_otra_apertura: [1]}), [2]);
    assert.deepEqual(X.movimientosAnulables({movimientos: [5], de_otra_apertura: [5]}), []);
    assert.equal(X.accionDelInventario('stock_no_concilia').url, '/pos/product/stock/adjustment/');
    assert.equal(X.accionDelInventario('kardex_difiere'), null);
});

test('P3: las cuentas de control con lo que falta o sobra y su efecto', () => {
    const cartera = {falta: '3500.00', sobra: '0.00', cuentas: [
        {linea_id: 2, cuenta: {codigo: '1.1.03', nombre: 'Clientes'}, ambito: 'clientes', diferencia: '1000.00', estado: 'incompleto', efecto: 'advertencia'},
        {linea_id: 1, cuenta: {codigo: '1.1.02', nombre: 'Bancos'}, diferencia: '-500.00', estado: 'no_concilia', efecto: 'bloqueo'},
        {linea_id: 3, cuenta: {codigo: '1.1.04', nombre: 'Inventario'}, diferencia: '200.00', estado: 'incompleto', efecto: 'aceptada'},
        {linea_id: 4, cuenta: {codigo: '2.1.01', nombre: 'Proveedores'}, diferencia: '100.00', estado: 'incompleto', efecto: null}]};
    const filas = X.cuentasDeControl(cartera, importe);
    assert.equal(filas[0].texto, 'Falta detallar 1.000,00: al confirmar hay que aceptarla incompleta');
    assert.equal(filas[1].texto, 'Sobra 500,00: impide enviar y confirmar');
    assert.equal(filas[2].texto, 'Incompleto aceptado al confirmar');
    assert.equal(filas[3].texto, 'Falta detallar 100,00 (quedó así después de confirmar)');
    assert.equal(X.textoFaltaSobra(cartera, importe), 'Falta detallar 3.500,00');
    assert.equal(X.textoFaltaSobra({falta: '0.00', sobra: '500.00'}, importe), 'Sobra 500,00');
    assert.equal(X.textoFaltaSobra({falta: '100.00', sobra: '500.00'}, importe), 'Falta detallar 100,00 · sobra 500,00');
    assert.match(X.textoFaltaSobra({falta: '0.00', sobra: '0.00'}, importe), /^Nada por detallar/);
    assert.match(X.textoFaltaSobra({falta: null, sobra: null, cuentas: []}, importe), /pendiente/);
    assert.equal(X.textoFaltaSobra({}, importe), '');
});

test('P8, P2, P1 y P7 en la historia y en las líneas de una apertura confirmada', () => {
    const DETALLES = {cliente: 'Clientes', proveedor: 'Proveedores'};
    assert.equal(X.textoDetalleDifiere({detalle_difiere: false, auxiliar_de_la_cuenta: 'proveedor'}, DETALLES), null);
    assert.match(X.textoDetalleDifiere({detalle_difiere: true, auxiliar_de_la_cuenta: 'proveedor'}, DETALLES), /^La cuenta declara hoy: Proveedores\./);
    assert.match(X.textoDetalleDifiere({detalle_difiere: true, auxiliar_de_la_cuenta: ''}, DETALLES), /ningún auxiliar/);
    const evento = {accion: 'auxiliar_de_cuenta_cambiado', usuario: 'propietario.a', detalle: {codigo: '1.1.01', anterior: '', nuevo: 'cliente',
        detalle_fijado: '', difiere: true, motivo: 'La caja chica pasa a clientes.'}};
    assert.equal(X.textoDelEvento(evento), 'propietario.a cambió el auxiliar de la cuenta 1.1.01 de «ninguno» a «cliente» (La caja chica pasa a clientes.). La apertura conserva «ninguno».');
    assert.equal(X.textoDelKardex({modo: 'reiniciar_kardex', fecha: '2026-01-01', productos: 2, movimientos: 2, unidades: 15, valor: '2166.67'}, fecha, importe),
        'Se registró el saldo inicial de 2 productos en el kardex con fecha 01/01/2026 (15 unidades, 2.166,67).');
    assert.match(X.textoDelKardex({modo: 'solo_conciliar', productos: 1, movimientos: 0}, fecha, importe), /el kardex no cambió/);
    assert.equal(X.textoDelKardex(null, fecha, importe), '');
    assert.match(X.textoDelEvento({accion: 'auxiliar_desvinculado', detalle: {auxiliar_id: 1, numero: '001-001-000000001', roto: false,
        motivo: 'Vinculada por error.', cambios: [{campo: 'distinto_de_operativo', anterior: false, nuevo: true}]}}), /Declarado distinto/);
    assert.match(X.textoDelEvento({accion: 'auxiliares_agregados', detalle: {creados: 2, anulados: 0, saldo: '3000.00', lote_id: 1}}, {importe}),
        /^2 auxiliares por 3\.000,00, desde un archivo$/);
    assert.match(X.textoDelEvento({accion: 'partidas_agregadas', detalle: {auxiliar_id: 4, partidas: [1, 2], importe: '250.00'}}, {importe}), /^2 partidas/);
    assert.equal(X.textoDelEvento({accion: 'guarda_importacion_cambiada', detalle: {activa: true, motivo: 'Documentos del año anterior.'}}),
        'Encendida: Documentos del año anterior.');
    assert.equal(X.textoDelEvento({accion: 'confirmada', detalle: {}}), '');
    assert.equal(X.textoDeLosAuxiliares({vigentes: 3, lineas: 2, detallado: '5000.00'}, importe), 'Detalle confirmado: 3 auxiliares en 2 líneas por 5.000,00');
    assert.deepEqual(X.cuerpoDeGuarda({version: 2}, {activa: true, motivo: '  Comprobantes  del año anterior '}),
        {version: 2, activa: true, motivo: 'Comprobantes del año anterior'});
});
