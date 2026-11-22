/* Lógica sin DOM de la «Cartera inicial» (recorrido contable, paquete U4): las rutas de la API que consume cartera.js, los
   textos de los valores del modelo, el cuerpo de cada envío (cobro, pago u otro descargo; anular, contabilizar y
   recontabilizar), la revisión del archivo de respaldo antes de subirlo, qué contrapartidas se ofrecen, cómo casar una
   respuesta con su fila (el documento VIGENTE del linaje: por `auxiliar.id` o por `raiz`), los totales que devuelven las
   respuestas de escritura (sin el lado contrario) y los textos de la contabilidad y del vínculo de cada documento. La usa
   cartera.js (`window.FpCartera`); con Node la prueba tests/frontend/cartera.test.cjs.

   Aquí no hay ninguna regla contable: las decide el servidor (core/contabilidad/cartera_inicial.py; especificación del
   bloque 2, Parte D, con la respuesta 3 de la propietaria; lista única, entrada 7). Lo que se calcula aquí es presentación
   o la forma del envío; ante la duda se envía y el servidor responde por campo. Los importes escritos viajan como se
   escribieron (el servidor admite «1.234,56», «1,234.56» y «1234,56»). */
(function (global, fabrica) {
    'use strict';
    const modulo = fabrica();
    if (typeof module === 'object' && module && module.exports) {
        module.exports = modulo;
        return;
    }
    global.FpCartera = modulo;
}(typeof window !== 'undefined' ? window : globalThis, function () {
    'use strict';

    // Rutas de la API (bajo /contabilidad/api/). Las comprueba tests/test_pagina_cartera.py contra las URL del servidor.
    const RUTAS = {
        cartera: 'apertura/cartera/',
        documento: 'apertura/cartera/{id}/',
        aplicaciones: 'apertura/cartera/{id}/aplicaciones/',
        anular: 'apertura/cartera/aplicaciones/{id}/anular/',
        contabilizar: 'apertura/cartera/aplicaciones/{id}/contabilizar/',
        recontabilizar: 'apertura/cartera/aplicaciones/{id}/recontabilizar/',
        descargar: 'apertura/cartera/aplicaciones/{id}/descargar/',
        cuentas: 'cuentas/'
    };

    // Los valores del modelo con su texto (cartera_inicial.py y core/pos/choices.MEDIOS_DE_PAGO); los vigila
    // tests/test_pagina_cartera.py.
    const NATURALEZAS = [['cliente', 'Clientes'], ['proveedor', 'Proveedores']];
    // Lo que se registra sobre cada naturaleza (cartera_inicial.DE_LA_NATURALEZA) y cómo se llama en la pantalla.
    const DE_LA_NATURALEZA = {cliente: {tipo: 'cobro', accion: 'Cobrar', registrado: 'Cobro'},
        proveedor: {tipo: 'pago', accion: 'Pagar', registrado: 'Pago'}};
    const TIPOS = [['cobro', 'Cobro'], ['pago', 'Pago'], ['otro_descargo', 'Otro descargo']];
    const SUBTIPOS = [['retencion_recibida', 'Retención recibida'], ['nota_credito', 'Nota de crédito'], ['ajuste', 'Ajuste acordado']];
    const MEDIOS = [['efectivo', 'Efectivo'], ['transferencia', 'Transferencia'], ['deposito', 'Depósito'], ['cheque', 'Cheque'],
        ['tarjeta_debito', 'Tarjeta de débito'], ['tarjeta_credito', 'Tarjeta de crédito'], ['compensacion', 'Compensación de deudas'],
        ['otro', 'Otro']];
    const ESTADOS_LISTA = [['todas', 'Todos'], ['pendiente', 'Con saldo'], ['saldada', 'Saldados']];
    const ESTADOS_CONTABILIDAD = {confirmado: 'Contabilizado', con_excepcion: 'Sin contabilizar (excepción)',
        pendiente: 'Pendiente de contabilizar', anulado: 'Anulado', divergente: 'Divergente'};
    const DE_RESULTADOS = ['ingreso', 'costo', 'gasto'];   // cartera_inicial.DE_RESULTADOS: no van en un cobro ni en un pago
    // El respaldo de un cobro, pago o descargo (cartera_inicial.MAX_BYTES y ADMITIDOS): más estricto que el de la apertura.
    const LIMITE_RESPALDO = {bytes: 5 * 1024 * 1024, extensiones: ['.pdf', '.jpg', '.jpeg', '.png'], texto: 'PDF, JPG o PNG, hasta 5 MB.'};
    const REFERENCIA_MAX = 100, NOTA_MAX = 500, MOTIVO_MAX = 300;
    const TONO = {vigente: 'completada', anulado: 'descartada', confirmado: 'completada', con_excepcion: 'revisar',
        pendiente: 'pendiente', saldado: 'completada', con_saldo: 'pendiente', sin_respaldo: 'revisar', roto: 'revisar'};
    const MB = 1024 * 1024;

    function ruta(nombre, id) {
        const plantilla = RUTAS[nombre];
        if (!plantilla) throw new Error('Ruta desconocida: ' + nombre);
        if (plantilla.indexOf('{id}') === -1) return plantilla;
        if (id === null || id === undefined || id === '') throw new Error('La ruta ' + nombre + ' necesita un id');
        return plantilla.replace('{id}', encodeURIComponent(id));
    }

    function texto(pares, valor) {
        const par = pares.find(function (p) { return p[0] === valor; });
        return par ? par[1] : (valor || '');
    }

    function limpio(valor) {
        return String(valor === null || valor === undefined ? '' : valor).split(/\s+/).filter(Boolean).join(' ');
    }

    function plural(n, uno, varios) {
        return n + ' ' + (n === 1 ? uno : varios);
    }

    /* Los subtipos de otro descargo que admite cada naturaleza: la retención recibida solo es de clientes. */
    function subtiposDe(naturaleza) {
        return SUBTIPOS.filter(function (s) { return naturaleza === 'cliente' || s[0] !== 'retencion_recibida'; });
    }

    // ---------------------------------------------------------------- permisos y capacidades

    /* Lo que el rol puede hacer en la función `cartera_inicial` (`fp.pagina.funciones.cartera_inicial.acciones`; falsas con
       el plan vencido): ver, cobrar (también pagar y descargar) y anular (también contabilizar y recontabilizar). */
    function acciones(funcion) {
        const a = (funcion && funcion.acciones) || {};
        return {ver: !!a.ver, cobrar: !!a.cobrar, anular: !!a.anular};
    }

    /* Lo que se ofrece en una fila de la lista: la acción del rol y la capacidad del documento (propio, vigente, con saldo
       y del lado de su línea: un anticipo o un documento vinculado no se cobra aquí). */
    function accionesDeLaFila(funcion, fila) {
        const rol = acciones(funcion), c = (fila && fila.capacidades) || {};
        return {cobrar: rol.cobrar && !!c.cobrar, descargar: rol.cobrar && !!c.descargar_saldo};
    }

    function accionesDeLaAplicacion(funcion, aplicacion) {
        const rol = acciones(funcion), c = (aplicacion && aplicacion.capacidades) || {};
        return {anular: rol.anular && !!c.anular, contabilizar: rol.anular && !!c.contabilizar,
            recontabilizar: rol.anular && !!c.recontabilizar};
    }

    // ---------------------------------------------------------------- formulario

    /* Las cuentas que se ofrecen como contrapartida (GET cuentas/): de movimiento, activas y distintas de la del documento;
       en un cobro o un pago, además, ninguna de resultados (caja, bancos…); un descargo sí las admite. El servidor lo
       vuelve a revisar todo. */
    function contrapartidas(cuentas, tipo, cuentaDelDocumento) {
        return (cuentas || []).filter(function (c) {
            if (c.tipo !== 'movimiento' || !c.activa || c.id === cuentaDelDocumento) return false;
            return tipo === 'otro_descargo' || DE_RESULTADOS.indexOf(c.clase) === -1;
        });
    }

    /* El cuerpo de POST apertura/cartera/<id>/aplicaciones/ (sin `clave` ni `archivo`, que pone quien envía) con lo escrito
       en el formulario. El tipo es el de la naturaleza (cobro de un cliente, pago de un proveedor) u otro descargo, que
       lleva su subtipo y nunca medio. Lo vacío no se envía. */
    function cuerpoDeAplicacion(naturaleza, valores) {
        const natural = (DE_LA_NATURALEZA[naturaleza] || {}).tipo;
        const descargo = valores.tipo === 'otro_descargo';
        const cuerpo = {tipo: descargo ? 'otro_descargo' : natural, fecha: valores.fecha || '', importe: limpio(valores.importe)};
        if (descargo) {
            if (valores.subtipo) cuerpo.subtipo = valores.subtipo;
        } else if (valores.medio) {
            cuerpo.medio = valores.medio;
        }
        if (limpio(valores.referencia)) cuerpo.referencia = limpio(valores.referencia);
        if (limpio(valores.nota)) cuerpo.nota = limpio(valores.nota);
        if (valores.cuenta_contrapartida_id) cuerpo.cuenta_contrapartida_id = Number(valores.cuenta_contrapartida_id);
        return cuerpo;
    }

    /* Lo que se avisa antes de enviar, sin impedirlo (respuesta 3 de la propietaria): sin archivo ni referencia el registro
       se guarda igual, marcado «sin respaldo». null si lleva respaldo. Un otro descargo exige su archivo (lo dice el
       servidor). */
    function avisoDeRespaldo(valores, archivo) {
        if (valores.tipo === 'otro_descargo') {
            return archivo ? null : 'Un otro descargo necesita su archivo de respaldo (la retención, la nota de crédito o el acuerdo).';
        }
        if (archivo || limpio(valores.referencia)) return null;
        return 'Sin archivo ni referencia, se guardará igual y quedará marcado «Sin respaldo» en la lista y en el detalle.';
    }

    /* Lo que se revisa del archivo antes de subirlo (el servidor lo vuelve a revisar por su contenido): la extensión y el
       peso frente al límite del respaldo de un cobro (5 MB) y al de nginx (`peticion`, 10 MB). Devuelve el texto o null. */
    function revisarArchivo(archivo, peticion) {
        if (!archivo) return null;
        const nombre = String(archivo.name || '').toLowerCase();
        if (!LIMITE_RESPALDO.extensiones.some(function (e) { return nombre.endsWith(e); })) {
            return 'Este archivo no es de un tipo admitido: ' + LIMITE_RESPALDO.texto;
        }
        const maximo = Math.min(LIMITE_RESPALDO.bytes, (peticion && peticion.bytes) || Infinity);
        if (archivo.size > maximo) {
            return 'El archivo pesa ' + (Math.round(archivo.size / MB * 10) / 10).toString().replace('.', ',') + ' MB y el máximo es '
                + Math.round(maximo / MB) + ' MB: comprime el PDF o reduce la imagen.';
        }
        if (archivo.size === 0) return 'El archivo está vacío.';
        return null;
    }

    /* Los errores de un registro rechazado, con el del archivo en `errores.archivo` (también el 413 de nginx, que no es
       JSON). `aplicacion_no_soportada`, `importe_excede` y `archivo_grande` ya traen su campo. */
    function erroresDeAplicacion(respuesta) {
        if (respuesta.tipo === 'grande') return {archivo: [respuesta.texto]};
        return Object.assign({}, respuesta.errores || {});
    }

    /* El cuerpo de anular y de contabilizar: lo escrito, sin lo vacío (la fecha solo si el período del asiento está
       cerrado; la cuenta, si no se elige, la que ya tiene). */
    function cuerpoDeAnular(valores) {
        const cuerpo = {motivo: limpio(valores.motivo)};
        if (valores.fecha) cuerpo.fecha = valores.fecha;
        return cuerpo;
    }

    function cuerpoDeContabilizar(valores) {
        const cuerpo = {};
        if (valores.cuenta_contrapartida_id) cuerpo.cuenta_contrapartida_id = Number(valores.cuenta_contrapartida_id);
        if (valores.fecha) cuerpo.fecha = valores.fecha;
        return cuerpo;
    }

    function cuerpoDeRecontabilizar(valores) {
        return cuerpoDeAnular(valores);
    }

    // ---------------------------------------------------------------- respuestas de escritura

    /* La fila de la lista que corresponde a una respuesta de escritura: el documento VIGENTE del linaje (tras un ajuste o una
       sustitución, el sucesor), por `auxiliar.id` o, si la lista todavía muestra el anterior, por la `raiz` de la
       aplicación. -1 si no está en la página. */
    function casar(filas, respuesta) {
        const lista = filas || [];
        const aux = respuesta && respuesta.auxiliar;
        const raiz = respuesta && respuesta.aplicacion ? respuesta.aplicacion.raiz : (aux && aux.raiz);
        let i = aux ? lista.findIndex(function (f) { return f.id === aux.id; }) : -1;
        if (i === -1 && raiz !== undefined && raiz !== null) i = lista.findIndex(function (f) { return f.raiz === raiz; });
        return i;
    }

    /* La fila con el saldo de la respuesta (`auxiliar {id, saldo_inicial, aplicado, saldo}`), que pasa a ser la del
       documento vigente. */
    function filaActualizada(fila, auxiliar) {
        if (!auxiliar) return fila;
        return Object.assign({}, fila, {id: auxiliar.id, saldo_inicial: auxiliar.saldo_inicial, aplicado: auxiliar.aplicado,
            saldo: auxiliar.saldo});
    }

    /* Los totales de la lista con los de la respuesta (`cartera {tipo, saldo_inicial, aplicado, saldo}`: los de toda la
       cartera del tipo, sin los documentos del lado contrario, como `totales` de GET apertura/cartera/). Solo si la
       respuesta es de la cartera que se está viendo. */
    function totalesActualizados(totales, cartera, tipo) {
        if (!cartera || (cartera.tipo && cartera.tipo !== tipo)) return totales;
        return Object.assign({}, totales || {}, {saldo_inicial: cartera.saldo_inicial, aplicado: cartera.aplicado, saldo: cartera.saldo});
    }

    // ---------------------------------------------------------------- textos

    /* El vínculo de un documento: `{texto, url}` o null si es propio (se cobra aquí). */
    function textoDeVinculo(vinculo, urlApertura) {
        if (!vinculo) return null;
        if (vinculo.roto) {
            return {texto: 'Vínculo roto: desvincúlalo en el detalle de la apertura para cobrarlo aquí.', url: urlApertura || null, roto: true};
        }
        if (vinculo.tipo === 'cxc') return {texto: 'Se cobra en Cuentas por cobrar (' + (vinculo.numero || vinculo.id) + ').', url: vinculo.url || null};
        if (vinculo.tipo === 'cxp') return {texto: 'Se paga en Cuentas por pagar (' + (vinculo.numero || vinculo.id) + ').', url: vinculo.url || null};
        return {texto: 'Viene de un documento importado (' + (vinculo.numero || vinculo.id) + ').', url: vinculo.url || null};
    }

    /* «Sin respaldo (2)» de una fila (cuántos cobros, pagos o descargos vigentes del documento no tienen respaldo), o ''. */
    function marcaDeLaFila(fila) {
        const n = (fila && fila.aplicaciones_sin_respaldo) || 0;
        return n > 0 ? 'Sin respaldo (' + n + ')' : '';
    }

    /* «Sin respaldo» de una aplicación solo cuando `sin_respaldo === true` (`null` no se pinta). */
    function sinRespaldo(aplicacion) {
        return !!aplicacion && aplicacion.sin_respaldo === true;
    }

    /* Qué es una aplicación, para leerla: «Cobro · Transferencia · TRX-1», «Otro descargo · Retención recibida». */
    function queEs(aplicacion) {
        const a = aplicacion || {};
        return [texto(TIPOS, a.tipo), a.subtipo ? texto(SUBTIPOS, a.subtipo) : '', a.medio ? texto(MEDIOS, a.medio) : '', a.referencia || '']
            .filter(Boolean).join(' · ');
    }

    /* El estado contable de una aplicación, con sus excepciones: `{estado, texto, excepciones: [textos]}`. */
    function contabilidadDe(aplicacion) {
        const c = (aplicacion && aplicacion.contabilidad) || {};
        let estado = c.estado || 'pendiente';
        if (c.divergente) estado = 'divergente';
        let t = ESTADOS_CONTABILIDAD[estado] || estado;
        if (c.anulacion_pendiente) t = 'Reverso pendiente: contabilízalo cuando se pueda';
        return {estado: estado, texto: t, excepciones: (c.excepciones || []).map(function (e) { return e.texto; })};
    }

    /* El diario de los asientos de un cobro (el de su registro y, si se anuló, su reverso): con la fecha del cobro (sin
       fechas el diario muestra el mes en curso, REV-U3-5). */
    function consultaDelDiario(aplicacion) {
        return {origen_tipo: 'aplicacion_auxiliar', origen_id: aplicacion.id, desde: aplicacion.fecha, hasta: aplicacion.fecha};
    }

    /* El mensaje de un registro hecho, según su contabilidad y su respaldo (`importe`: fp.formato.importe). */
    function textoDelRegistro(datos, naturaleza, importe) {
        if (datos.repetido) return 'Ese registro ya estaba guardado con este mismo envío: no se duplicó nada.';
        const a = datos.aplicacion || {};
        const que = a.tipo === 'otro_descargo' ? 'Descargo' : (DE_LA_NATURALEZA[naturaleza] || {}).registrado || 'Registro';
        const c = contabilidadDe(a);
        let t = que + ' de ' + importe(a.importe) + ' registrado';
        if (c.estado === 'confirmado' && a.contabilidad && a.contabilidad.asiento) t += ' y contabilizado (asiento ' + a.contabilidad.asiento.numero + ')';
        else if (c.estado === 'con_excepcion') t += ', sin contabilizar todavía: ' + c.excepciones.join(' ').replace(/\.$/, '');
        t += '. Saldo del documento: ' + importe(datos.auxiliar && datos.auxiliar.saldo) + '.';
        if (sinRespaldo(a)) t += ' Quedó marcado «Sin respaldo» (sin archivo ni referencia) en la lista y en el detalle.';
        return t;
    }

    return {
        RUTAS: RUTAS, NATURALEZAS: NATURALEZAS, DE_LA_NATURALEZA: DE_LA_NATURALEZA, TIPOS: TIPOS, SUBTIPOS: SUBTIPOS, MEDIOS: MEDIOS,
        ESTADOS_LISTA: ESTADOS_LISTA, ESTADOS_CONTABILIDAD: ESTADOS_CONTABILIDAD, DE_RESULTADOS: DE_RESULTADOS,
        LIMITE_RESPALDO: LIMITE_RESPALDO, REFERENCIA_MAX: REFERENCIA_MAX, NOTA_MAX: NOTA_MAX, MOTIVO_MAX: MOTIVO_MAX, TONO: TONO,
        ruta: ruta, texto: texto, limpio: limpio, plural: plural, subtiposDe: subtiposDe, acciones: acciones,
        accionesDeLaFila: accionesDeLaFila, accionesDeLaAplicacion: accionesDeLaAplicacion, contrapartidas: contrapartidas,
        cuerpoDeAplicacion: cuerpoDeAplicacion, avisoDeRespaldo: avisoDeRespaldo, revisarArchivo: revisarArchivo,
        erroresDeAplicacion: erroresDeAplicacion, cuerpoDeAnular: cuerpoDeAnular, cuerpoDeContabilizar: cuerpoDeContabilizar,
        cuerpoDeRecontabilizar: cuerpoDeRecontabilizar, casar: casar, filaActualizada: filaActualizada,
        totalesActualizados: totalesActualizados, textoDeVinculo: textoDeVinculo, marcaDeLaFila: marcaDeLaFila,
        sinRespaldo: sinRespaldo, queEs: queEs, contabilidadDe: contabilidadDe, consultaDelDiario: consultaDelDiario,
        textoDelRegistro: textoDelRegistro
    };
}));
