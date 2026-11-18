/* Lógica sin DOM de las pantallas del plan de cuentas (static/contabilidad/js/cuentas_comun.js, paquete U1).
   `node --test tests/frontend/`. Las respuestas son las de la API (C2 y C3 del contrato v9), con datos ficticios. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const C = require('../../static/contabilidad/js/cuentas_comun.js');
const {clasificar} = require('../../static/contabilidad/js/api.js');

function cuenta(id, codigo, padre_id, tipo, extra = {}) {
    return {id, codigo, nombre: 'Cuenta ' + codigo, padre_id, tipo, activa: true, clase: '', auxiliar: '', hijas: 0, version: 1,
        ...extra};
}

// El plan como lo manda GET cuentas/ (orden natural de código). La 9.1 cuelga de 1 aunque su código vaya al final.
const PLAN = [
    cuenta(1, '1', null, 'grupo', {clase: 'activo', hijas: 3}),
    cuenta(2, '1.1', 1, 'grupo', {clase: 'activo', hijas: 2}),
    cuenta(3, '1.1.01', 2, 'movimiento', {clase: 'activo'}),
    cuenta(4, '1.1.02', 2, 'movimiento', {clase: 'activo', auxiliar: 'banco'}),
    cuenta(5, '1.2', 1, 'grupo', {hijas: 1, activa: false}),
    cuenta(6, '1.2.01', 5, 'movimiento', {activa: false}),
    cuenta(7, '2', null, 'grupo', {clase: 'pasivo', hijas: 1}),
    cuenta(8, '2.1', 7, 'movimiento'),
    cuenta(9, '9.1', 1, 'movimiento', {clase: 'activo'})
];

test('las rutas son las de la API del plan y de su importación', () => {
    assert.equal(C.ruta('cuentas'), 'cuentas/');
    assert.equal(C.ruta('cuenta', 7), 'cuentas/7/');
    assert.equal(C.ruta('clasificar'), 'cuentas/clasificar/');
    assert.equal(C.ruta('importar'), 'cuentas/importar/');
    assert.equal(C.ruta('lote', 3), 'cuentas/importar/3/');
    assert.equal(C.ruta('mapeo', 3), 'cuentas/importar/3/mapeo/');
    assert.equal(C.ruta('confirmar', 3), 'cuentas/importar/3/confirmar/');
    assert.throws(() => C.ruta('cuenta'), /necesita un id/);
    assert.throws(() => C.ruta('borrar', 1), /Ruta desconocida/);
});

test('el árbol pone cada cuenta debajo de su padre, con su nivel y sus antepasados', () => {
    const filas = C.arbol(PLAN);
    assert.deepEqual(filas.map(f => [f.cuenta.codigo, f.nivel]),
        [['1', 0], ['1.1', 1], ['1.1.01', 2], ['1.1.02', 2], ['1.2', 1], ['1.2.01', 2], ['9.1', 1], ['2', 0], ['2.1', 1]]);
    const de = codigo => filas.find(f => f.cuenta.codigo === codigo);
    assert.deepEqual(de('1.1.02').antepasados, [1, 2]);
    assert.deepEqual(de('1').hijas, [2, 5, 9]);
    // Inactivas debajo no cuentan: el grupo 1.2 (inactivo) no tiene ninguna activa debajo.
    assert.deepEqual([de('1').activasDebajo, de('1.2').activasDebajo], [4, 0]);
});

test('una cuenta cuyo padre no está en la lista va en la raíz, y un ciclo no cuelga la página', () => {
    const filas = C.arbol([cuenta(3, '1.1.01', 2, 'movimiento'), cuenta(10, 'A', 11, 'grupo'), cuenta(11, 'B', 10, 'grupo')]);
    assert.deepEqual(filas.map(f => [f.cuenta.id, f.nivel]), [[3, 0], [10, 0], [11, 1]]);
    assert.deepEqual(C.arbol(null), []);
});

test('el filtro de siempre esconde las inactivas, salvo el grupo que tiene alguna activa debajo', () => {
    const filas = C.arbol([...PLAN, cuenta(12, '1.2.02', 5, 'movimiento')]);
    const activas = C.seleccion(filas, 'activas', null);
    assert.ok(activas.has(5) && activas.has(12) && !activas.has(6));
    assert.equal(C.seleccion(filas, 'todas', null).size, 10);
    assert.deepEqual([...C.seleccion(filas, 'inactivas', null)].sort(), [1, 5, 6]);   // con sus antepasados
    // De movimiento, activas y sin clase (si una línea de la apertura va a una, no se envía), con sus antepasados.
    assert.deepEqual([...C.seleccion(filas, 'sin_clase', null)].sort((a, b) => a - b), [1, 5, 7, 8, 12]);
});

test('la búsqueda del servidor se pinta con los antepasados de lo que coincide', () => {
    const filas = C.arbol(PLAN);
    // GET cuentas/?q=bancos devuelve la cuenta y sus antepasadas; aquí basta con sus ids.
    const elegidas = C.seleccion(filas, 'activas', new Set([1, 2, 4]));
    assert.deepEqual([...elegidas].sort(), [1, 2, 4]);
    // Con búsqueda se ve todo lo elegido aunque el grupo esté plegado.
    assert.deepEqual(C.visibles(filas, elegidas, new Set([2]), true), [1, 2, 4]);
    assert.deepEqual(C.visibles(filas, elegidas, new Set([2]), false), [1, 2]);
});

test('la búsqueda compara como el servidor: sin tildes, sin mayúsculas y sin espacios sobrantes', () => {
    const credito = cuenta(20, '1.1.05', 2, 'movimiento', {nombre: 'Crédito tributario de IVA'});
    assert.equal(C.plano('  Crédito   TRIBUTARIO '), 'credito tributario');
    assert.ok(C.coincide(credito, 'CREDITO'));
    assert.ok(C.coincide(credito, 'crédito  tributario'));
    assert.ok(C.coincide(credito, '1.1.0'));            // también por el código
    assert.ok(!C.coincide(credito, 'débito'));
    assert.ok(!C.coincide(credito, '   '));             // una búsqueda vacía no coincide con nada
});

test('de la respuesta de la búsqueda solo coincide lo que se buscó, no los grupos que el servidor añade', () => {
    // GET cuentas/?q=caja con la 1.1.01 Caja inactiva: el servidor devuelve la caja y su antepasada, sin distinguirlas.
    const caja = cuenta(3, '1.1.01', 2, 'movimiento', {nombre: 'Caja', clase: 'activo', activa: false});
    const plan = PLAN.map(c => (c.id === 3 ? caja : c));
    const respuesta = [plan[0], plan[1], caja];   // 1 ACTIVO, 1.1 y 1.1.01 Caja
    const coinciden = C.coincidencias(respuesta, 'caja');
    assert.deepEqual([...coinciden], [3]);
    const filas = C.arbol(plan);
    // Con «Las activas» no se pinta nada (ni los grupos como si coincidieran): «Ninguna cuenta coincide».
    assert.equal(C.seleccion(filas, 'activas', coinciden).size, 0);
    // Con «Todas», la caja y los grupos de los que cuelga.
    assert.deepEqual([...C.seleccion(filas, 'todas', coinciden)].sort(), [1, 2, 3]);
    // Un grupo que coincide por sí mismo sí cuenta (1.1, por su código); su antepasado 1, no.
    assert.deepEqual([...C.coincidencias(respuesta, '1.1')].sort(), [2, 3]);
    // Lo que no tiene debajo ninguna otra devuelta coincide por fuerza (el servidor solo añade antepasadas), aunque la
    // comparación de aquí no lo vea (casefold de Python: «ß» es «ss»).
    const calle = cuenta(30, '9', null, 'movimiento', {nombre: 'Straße'});
    assert.deepEqual([...C.coincidencias([calle], 'strasse')], [30]);
    assert.deepEqual([...C.coincidencias(null, 'caja')], []);
});

test('al abrir se ven las raíces y sus hijas; plegar esconde lo de debajo', () => {
    const filas = C.arbol(PLAN);
    const plegadas = C.plegadasAlEmpezar(filas);
    assert.deepEqual([...plegadas].sort(), [2, 5]);
    const todas = C.seleccion(filas, 'todas', null);
    assert.deepEqual(C.visibles(filas, todas, plegadas, false), [1, 2, 5, 9, 7, 8]);
    assert.deepEqual(C.visibles(filas, todas, new Set([1]), false), [1, 7, 8]);
    assert.deepEqual(C.visibles(filas, todas, new Set(), false).length, 9);
});

test('las cifras del plan cuentan las de movimiento activas sin clase', () => {
    assert.deepEqual(C.resumen(PLAN), {total: 9, grupos: 4, movimiento: 5, sin_clase: 1, inactivas: 2});
    assert.deepEqual(C.resumen([]), {total: 0, grupos: 0, movimiento: 0, sin_clase: 0, inactivas: 0});
});

test('el padre se elige entre los grupos, sin la cuenta ni lo que cuelga de ella', () => {
    assert.deepEqual(C.opcionesDePadre(PLAN, null).map(c => c.id), [1, 2, 5, 7]);
    assert.deepEqual(C.opcionesDePadre(PLAN, 1).map(c => c.id), [7]);           // todo lo demás cuelga de 1
    assert.deepEqual(C.opcionesDePadre(PLAN, 2).map(c => c.id), [1, 5, 7]);
    assert.deepEqual(C.opcionesDePadre(PLAN, 3).map(c => c.id), [1, 2, 5, 7]);  // una de movimiento no tiene hijas
});

test('el alta manda código, nombre, tipo y padre; la clase y el auxiliar van después en un PATCH', () => {
    const valores = {codigo: ' 1.1.03 ', nombre: 'Clientes', tipo: 'movimiento', padre_id: '2', clase: 'activo',
        auxiliar: 'cliente', activa: true, motivo: ''};
    assert.deepEqual(C.datosDelAlta(valores), {codigo: ' 1.1.03 ', nombre: 'Clientes', tipo: 'movimiento', padre_id: 2});
    assert.deepEqual(C.datosDelAlta({...valores, padre_id: ''}).padre_id, null);
    assert.deepEqual(C.clasificacionDelAlta(valores), {clase: 'activo', auxiliar: 'cliente'});
    assert.deepEqual(C.clasificacionDelAlta({...valores, tipo: 'grupo'}), {clase: 'activo'});   // un grupo no lleva auxiliar
    assert.deepEqual(C.clasificacionDelAlta({...valores, clase: '', auxiliar: ''}), {});
});

test('un cambio manda solo lo que cambió, como lo compara el servidor', () => {
    const caja = cuenta(3, '1.1.01', 2, 'movimiento', {nombre: 'Caja', clase: 'activo'});
    const igual = {codigo: '1.1.01', nombre: '  Caja ', tipo: 'movimiento', padre_id: '2', clase: 'activo', auxiliar: '',
        activa: true, motivo: ''};
    assert.deepEqual(C.cambios(caja, igual), {});   // el nombre con espacios sobrantes es el mismo
    assert.deepEqual(C.cambios(caja, {...igual, nombre: 'Caja general', padre_id: '', activa: false}),
        {nombre: 'Caja general', padre_id: null, activa: false});
    assert.deepEqual(C.cambios(caja, {...igual, clase: ''}), {clase: ''});   // quitar la clase también es un cambio
    // El auxiliar con su motivo (P8); el motivo solo acompaña a un cambio de auxiliar.
    assert.deepEqual(C.cambios(caja, {...igual, auxiliar: 'banco', motivo: 'Es la cuenta del banco'}),
        {auxiliar: 'banco', motivo: 'Es la cuenta del banco'});
    assert.deepEqual(C.cambios(caja, {...igual, motivo: 'Sin cambio de auxiliar'}), {});
    // Pasar a grupo una cuenta con auxiliar lo deja vacío en el mismo envío.
    const bancos = cuenta(4, '1.1.02', 2, 'movimiento', {nombre: 'Bancos', auxiliar: 'banco'});
    assert.deepEqual(C.cambios(bancos, {...igual, nombre: 'Bancos', clase: '', tipo: 'grupo', auxiliar: 'banco'}),
        {tipo: 'grupo', auxiliar: ''});
});

test('el mapeo manda los cinco datos, con null para «ninguna columna»', () => {
    assert.deepEqual(C.CAMPOS_DEL_MAPEO, ['codigo', 'nombre', 'padre', 'tipo', 'clase']);
    assert.deepEqual(C.cuerpoDelMapeo({codigo: 'Código', nombre: 'Cuenta', padre: '', tipo: 'Tipo'}),
        {codigo: 'Código', nombre: 'Cuenta', padre: null, tipo: 'Tipo', clase: null});
    assert.deepEqual(C.cuerpoDelMapeo(null), {codigo: null, nombre: null, padre: null, tipo: null, clase: null});
});

test('una columna elegida y sin aplicar es un mapeo pendiente: no se confirma con él', () => {
    const lote = {id: 4, estado: 'vista_previa', encabezados: ['Código', 'Nombre', 'Categoria'],
        columnas: {codigo: 'Código', nombre: 'Nombre', padre: null, tipo: null, clase: null}};
    const comoSeVe = {codigo: 'Código', nombre: 'Nombre', padre: '', tipo: '', clase: ''};
    assert.equal(C.mapeoPendiente(lote, comoSeVe), false);
    assert.equal(C.mapeoPendiente(lote, {...comoSeVe, clase: 'Categoria'}), true);
    assert.equal(C.mapeoPendiente(lote, {...comoSeVe, codigo: 'Categoria'}), true);
    assert.equal(C.mapeoPendiente(lote, {...comoSeVe, nombre: ''}), true);
    // Un encabezado guardado que el archivo no trae es «sin columna», como en importar_cuentas.vista_previa.
    assert.equal(C.mapeoPendiente({...lote, columnas: {...lote.columnas, clase: 'Clase'}}, comoSeVe), false);
    assert.equal(C.mapeoPendiente(null, {}), false);
});

test('antes de subir solo se mira el peso; lo demás lo decide el servidor', () => {
    const limite = {bytes: 2097152, filas: 5000, extensiones: ['.csv', '.xlsx'], texto: 'CSV (UTF-8) o XLSX, hasta 2 MB y 5 000 filas.'};
    assert.equal(C.revisarArchivo({name: 'plan.csv', size: 1200}, limite), null);
    assert.equal(C.revisarArchivo({name: 'plan.csv', size: 2097152}, limite), null);
    assert.equal(C.revisarArchivo({name: 'plan.csv', size: 3 * 1048576}, limite),
        'El archivo pesa 3 MB y la importación admite hasta 2 MB: deja solo la hoja del plan de cuentas o divídelo.');
    assert.equal(C.revisarArchivo({name: 'plan.pdf', size: 10}, limite), null);   // el tipo se reconoce por el contenido
    assert.equal(C.revisarArchivo(null, limite), null);                          // sin archivo responde el servidor
    assert.equal(C.tamano(1572864), '1,5 MB');
});

test('un archivo rechazado pinta su error junto al campo: errores.archivo, el 413 de nginx y un servidor anterior a P9', () => {
    const texto = 'El CSV no está en UTF-8: en la hoja de cálculo, guárdalo como «CSV UTF-8» o sube el XLSX.';
    const formato = clasificar({estado: 400, datos: {error: texto, codigo: 'formato', errores: {archivo: [texto]}}});
    assert.deepEqual(C.erroresDelArchivo(formato), {archivo: [texto]});
    const sinArchivo = clasificar({estado: 400, datos: {error: 'Revisa los datos marcados.', codigo: 'validacion',
        errores: {archivo: ['Elige el archivo del plan de cuentas (CSV o XLSX).']}}});
    assert.deepEqual(C.erroresDelArchivo(sinArchivo), {archivo: ['Elige el archivo del plan de cuentas (CSV o XLSX).']});
    const grande = clasificar({estado: 413, datos: null});   // nginx, en HTML
    assert.equal(grande.tipo, 'grande');
    assert.deepEqual(C.erroresDelArchivo(grande), {archivo: [grande.texto]});
    const anterior = clasificar({estado: 400, datos: {error: 'El archivo pesa más de 2 MB…', codigo: 'archivo_grande'}});
    assert.deepEqual(C.erroresDelArchivo(anterior), {archivo: ['El archivo pesa más de 2 MB…']});
    // Lo que no es del archivo no se pinta en él: la sesión, la empresa, la clave.
    for (const r of [clasificar({estado: 200, redirigida: true, datos: null}),
        clasificar({estado: 409, datos: {error: 'La empresa activa cambió en otra pestaña.', codigo: 'empresa_cambiada'}}),
        clasificar({estado: 409, datos: {error: 'Esta clave ya se usó…', codigo: 'clave_usada'}}),
        clasificar({estado: 200, datos: {lote: {}}})]) {
        assert.equal(C.erroresDelArchivo(r), null, r.tipo);
    }
});

const LOTE = {id: 4, estado: 'vista_previa', archivo: 'plan.csv',
    filas: [{fila: 2, codigo: '1', nombre: 'Activo', padre: null, tipo: 'grupo', clase: '', estado: 'duplicada', errores: []},
        {fila: 3, codigo: '1.1.05', nombre: 'Bancos', padre: '1', tipo: 'movimiento', clase: '', estado: 'valida', errores: []},
        {fila: 4, codigo: '1.9.01', nombre: 'Otros', padre: '1', tipo: null, clase: '', estado: 'error',
            errores: ['Tipo no reconocido («X»): escribe grupo o movimiento.']}],
    resumen: {validas: 1, con_error: 1, duplicadas: 1, faltan_columnas: [], texto: null}};

test('la vista previa abre en las filas con error y filtra por estado', () => {
    assert.equal(C.filtroInicial(LOTE), 'error');
    assert.equal(C.filtroInicial({...LOTE, resumen: {...LOTE.resumen, con_error: 0}}), 'todas');
    assert.deepEqual(C.filasDe(LOTE, 'error').map(f => f.fila), [4]);
    assert.deepEqual(C.filasDe(LOTE, 'todas').map(f => f.fila), [2, 3, 4]);
    assert.deepEqual(C.filasDe(LOTE, 'valida').map(f => f.fila), [3]);
});

test('el archivo del lote: sin las columnas obligatorias no se dicen «0 filas leídas»', () => {
    const faltan = {archivo: 'encabezados-raros.csv', filas: [],
        resumen: {validas: 0, con_error: 0, duplicadas: 0, faltan_columnas: ['codigo', 'nombre'], texto: 'Elige qué columna…'}};
    assert.equal(C.textoDelArchivo(faltan), 'Archivo «encabezados-raros.csv». Elige qué columna trae cada dato y aplica.');
    assert.equal(C.textoDelArchivo(LOTE), 'Archivo «plan.csv» · 3 filas leídas. Si una columna no es la que corresponde, '
        + 'elige otra y aplica.');
    assert.equal(C.textoDelArchivo({...LOTE, filas: LOTE.filas.slice(0, 1)}), 'Archivo «plan.csv» · 1 fila leída. Si una '
        + 'columna no es la que corresponde, elige otra y aplica.');
});

test('con una fila con error, o sin columnas, no se confirma; y el botón dice cuántas se crean', () => {
    assert.deepEqual(C.confirmable(LOTE), {puede: false, texto: 'Hay 1 fila con error: corrige el archivo (o las columnas '
        + 'elegidas) y vuelve a subirlo. Con una sola fila con error no se crea ninguna cuenta.'});
    const sinColumnas = {...LOTE, filas: [], resumen: {validas: 0, con_error: 0, duplicadas: 0, faltan_columnas: ['codigo', 'nombre'],
        texto: 'Elige qué columna del archivo trae el código y el nombre de cada cuenta.'}};
    assert.deepEqual(C.confirmable(sinColumnas), {puede: false, texto: sinColumnas.resumen.texto});
    const listo = {...LOTE, resumen: {...LOTE.resumen, con_error: 0, validas: 3}};
    assert.deepEqual(C.confirmable(listo), {puede: true, texto: ''});
    assert.equal(C.textoDelBoton(listo), 'Crear 3 cuentas');
    assert.equal(C.textoDelBoton({...LOTE, resumen: {...LOTE.resumen, validas: 1}}), 'Crear 1 cuenta');
    assert.equal(C.textoDelBoton({...LOTE, resumen: {...LOTE.resumen, validas: 0}}), 'Confirmar la importación');
    assert.equal(C.confirmable({...LOTE, estado: 'confirmado'}).puede, false);
});

test('el resultado de un lote confirmado, en una frase', () => {
    assert.equal(C.textoDelResultado({creadas: 4, actualizadas: 0, omitidas: 3}), 'Se crearon 4 cuentas y se omitieron 3 que ya existían.');
    assert.equal(C.textoDelResultado({creadas: 1, actualizadas: 2, omitidas: 1}),
        'Se creó 1 cuenta, se actualizó el nombre de 2 cuentas y se omitió 1 que ya existía.');
    assert.equal(C.textoDelResultado({creadas: 0, actualizadas: 0, omitidas: 0}), 'Se crearon 0 cuentas.');
});
