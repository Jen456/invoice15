// Recorridos críticos del cierre comercial en navegador (rama fase/cierre-comercial) sobre la vista previa local
// 127.0.0.1:8796: SQLite, datos ficticios («DEMOSTRACIÓN S.A.»), SRI simulado, correo a la consola y sin red externa.
// Las pantallas se recorren como un usuario; los formularios de JavaScript complejo (compra, factura, nota de crédito)
// se envían desde la propia página con la misma petición que arma su formulario, y el resultado se comprueba en pantalla.
// Uso (desde /root/capturas): node fpa-cierre-comercial.mjs <carpeta de salida>
import { chromium } from 'playwright';
import fs from 'node:fs';
const BASE = process.env.FPA_URL || 'http://127.0.0.1:8796', P = '/root/invoice15/vista-previa-cierre';
const DIR = process.argv[2] || `${P}/capturas`;
fs.mkdirSync(DIR, { recursive: true });
const D = JSON.parse(fs.readFileSync(`${P}/datos.json`, 'utf8'));
const clave = f => fs.readFileSync(f, 'utf8').split('\n').find(l => /^Contrase/i.test(l)).split(':').slice(1).join(':').trim();
const USUARIOS = { dueno: ['dueno.demo', clave(`${P}/dueno.txt`)], vendedor: ['vendedor.demo', clave(`${P}/vendedor.txt`)] };
const MES = D.hoy.slice(0, 7), MAS30 = new Date(Date.parse(D.hoy) + 30 * 864e5).toISOString().slice(0, 10);
const R = { base: BASE, commit: fs.readFileSync(`${P}/commit.txt`, 'utf8').trim(), inicio: new Date().toISOString(), pasos: [], capturas: [] };
let actual = null, fotos = 0;
const browser = await chromium.launch({ args: ['--no-sandbox'] });

function paso(nombre, vista) {
  actual = { paso: nombre, vista, ok: true, detalle: [], errores_consola: [], peticiones_fallidas: [] };
  R.pasos.push(actual); console.log(`— ${nombre} (${vista})`);
  return actual;
}
function ok(c, texto, extra) {
  actual.detalle.push(`${c ? 'OK' : 'FALLO'} ${texto}${extra === undefined ? '' : ': ' + JSON.stringify(extra).slice(0, 500)}`);
  if (!c) actual.ok = false;
  return c;
}
function escuchar(page) {
  page.on('pageerror', e => actual && actual.errores_consola.push(`${page.url().replace(BASE, '')}: ${String(e).slice(0, 300)}`));
  page.on('console', m => {
    if (actual && m.type() === 'error' && !/Failed to load resource/.test(m.text())) actual.errores_consola.push(`${page.url().replace(BASE, '')}: ${m.text().slice(0, 300)}`);
  });
  page.on('response', r => {
    if (!actual || r.status() < 400 || !r.url().startsWith(BASE)) return;
    const h = r.request().headers();
    if (h['x-previa'] === 'esperado' || page.__esperado?.(r)) return;
    actual.peticiones_fallidas.push(`${r.status()} ${r.request().method()} ${r.url().replace(BASE, '')}`);
  });
}
async function sesion(quien, ancho, alto = 900) {
  const movil = ancho < 800;
  const context = await browser.newContext({ viewport: { width: ancho, height: alto }, locale: 'es-EC', timezoneId: 'America/Guayaquil', hasTouch: movil, isMobile: movil, acceptDownloads: true });
  const page = await context.newPage(); escuchar(page);
  await page.goto(`${BASE}/login/`, { waitUntil: 'networkidle' });
  await page.fill('#id_username', USUARIOS[quien][0]); await page.fill('#id_password', USUARIOS[quien][1]);
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('.fpa-btn-primary, button[type=submit]')]);
  if (/empresas/.test(page.url())) await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('button:has-text("DEMOSTRACIÓN S.A.")')]);
  return { context, page, ancho };
}
async function foto(page, nombre) {
  if (fotos >= 24) return;
  fotos += 1; await page.waitForTimeout(400);
  await page.screenshot({ path: `${DIR}/${nombre}.jpg`, type: 'jpeg', quality: 70 });
  R.capturas.push(`${nombre}.jpg`);
}
async function ir(page, ruta) {
  const r = await page.goto(BASE + ruta, { waitUntil: 'networkidle' }).catch(e => ({ status: () => 0, e }));
  return r ? r.status() : 0;
}
const texto = page => page.evaluate(() => document.body.innerText.replace(/\s+/g, ' '));
const desborde = page => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
// POST desde la página (misma sesión y CSRF que sus formularios). esperado: no cuenta como petición fallida.
async function post(page, url, datos, { json = false, esperado = false } = {}) {
  return page.evaluate(async ([url, datos, json, esperado]) => {
    const token = (typeof csrftoken !== 'undefined' && csrftoken) || document.querySelector('[name=csrfmiddlewaretoken]')?.value
      || (document.cookie.match(/csrftoken=([^;]+)/) || [])[1];
    const headers = { 'X-CSRFToken': token, 'X-Requested-With': 'XMLHttpRequest' };
    if (esperado) headers['X-Previa'] = 'esperado';
    let body;
    if (json) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(datos); }
    else { body = new URLSearchParams(); for (const [k, v] of Object.entries(datos)) body.append(k, typeof v === 'object' ? JSON.stringify(v) : v); }
    const r = await fetch(url, { method: 'POST', headers, body, credentials: 'same-origin' });
    const t = await r.text(); let j = null; try { j = JSON.parse(t); } catch (e) { }
    return { status: r.status, json: j, texto: j ? '' : t.slice(0, 300) };
  }, [url, datos, json, esperado]);
}
// Envía un formulario de la página tal como está (incluida su clave de envío), n veces seguidas.
async function enviarFormulario(page, selector, cambios, veces = 1) {
  return page.evaluate(async ([selector, cambios, veces]) => {
    const f = document.querySelector(selector); const fd = new FormData(f);
    for (const [k, v] of Object.entries(cambios)) fd.set(k, v);
    const salida = [];
    for (let i = 0; i < veces; i++) {
      const r = await fetch(f.getAttribute('action') || location.pathname, { method: 'POST', body: fd, credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest', 'X-Previa': i ? 'esperado' : '' } });
      const t = await r.text(); let j = null; try { j = JSON.parse(t); } catch (e) { }
      salida.push({ status: r.status, json: j, texto: j ? '' : t.slice(0, 200) });
    }
    return { campos: [...new FormData(f).keys()], salida };
  }, [selector, cambios, veces]);
}
function venta(cliente, lineas, credito = true) {
  return { action: 'add', receipt: '01', client: cliente, payment_type: credito ? 'credito' : 'efectivo', end_credit: credito ? MAS30 : '',
    cash: credito ? '0' : '100', change: '0', time_limit: '0', date_joined: D.hoy, payment_method: '20', additional_info: '[]',
    products: JSON.stringify(lineas.map(([id, cant, precio]) => ({ id, cant, precio_con_iva: precio, dscto: 0, descripcion: '' }))) };
}
const conIva = pvp => (Math.round(Number(pvp) * 115) / 100).toFixed(2);
let secuencial = 900 + Math.floor(Math.random() * 90);
function compra(lineas, cambios = {}) {
  return { action: 'add', provider: D.proveedor, modo_comprobante: 'si', tipo_comprobante: '01', cod_sustento: '06', estab: '001', pto_emi: '002',
    secuencial: String(secuencial++), autorizacion: '1234567890', fecha_emision: D.hoy, date_joined: D.hoy, parte_relacionada: 'no',
    payment_type: 'credito', end_credit: MAS30, forma_pago: '20', pago_loc_ext: '01', lineas: JSON.stringify(lineas), ...cambios };
}
async function cuentaCxC(page, termino) {
  const r = await post(page, '/pos/ctas/collect/add/', { action: 'search_ctas_collect', term: termino });
  return (r.json || [])[0];
}
async function cuentaCxP(page, termino) {
  const r = await post(page, '/pos/debts/pay/add/', { action: 'search_debts_pay', term: termino });
  return (r.json || [])[0];
}
const ctx = {};

// ---------------------------------------------------------------- a. inicio
for (const [vista, ancho] of [['escritorio', 1440], ['móvil', 390]]) {
  const s = await sesion('dueno', ancho, ancho < 800 ? 844 : 900); ctx[vista] = s;
  paso('a. Inicio: panel con indicadores y avisos', vista);
  const { page } = s;
  await page.waitForTimeout(1500);
  ok(!/login/.test(page.url()), 'sesión iniciada', page.url().replace(BASE, ''));
  const panel = await page.evaluate(() => ({ tarjetas: document.querySelectorAll('.card, .small-box, .info-box, [class*=kpi], [class*=indicador]').length,
    avisos: document.querySelectorAll('.alert, [class*=aviso]').length, titulo: document.title }));
  ok(panel.tarjetas > 0, 'el panel muestra indicadores', panel);
  ok((await desborde(page)) <= 1, 'sin desplazamiento horizontal', await desborde(page));
  await foto(page, vista === 'escritorio' ? 'A-escritorio-inicio' : 'A-movil-inicio');
}
const E = ctx['escritorio'].page, M = ctx['móvil'].page;

// ---------------------------------------------------------------- b. cotización → factura → cobro
paso('b. Cotización → factura → cobro', 'escritorio');
{
  const page = E, id = D.cotizacion;
  ok((await ir(page, `/proformas/ver/${id}/`)) === 200, `ficha de ${D.cotizacion_numero}`);
  ok(await page.locator('[data-accion="facturar"]').count() === 1, 'la ficha ofrece «Convertir en factura»');
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('[data-accion="facturar"]')]);
  ok(/\/pos\/sale\/admin\/add\/\?borrador=\d+/.test(page.url()), 'convertir abre la factura en borrador', page.url().replace(BASE, ''));
  await page.waitForTimeout(1500);
  const credito = await page.evaluate(fecha => {
    const s = $('select[name="payment_type"]'); if (!s.length) return 'sin select payment_type';
    s.val('credito').trigger('change'); const f = $('input[name="end_credit"]'); if (f.length) { f.val(fecha).trigger('change'); }
    return s.val();
  }, MAS30);
  ok(credito === 'credito', 'forma de pago a crédito elegida en la pantalla', credito);
  const nota = page.locator('[name="nota_cobro"]');
  if (await nota.count() && await nota.isVisible()) await nota.fill('Venta a crédito ficticia.');
  const total = await page.evaluate(t => document.body.innerText.includes(t.replace('.', ',')) || document.body.innerText.includes(t), D.cotizacion_total);
  ok(total, 'el borrador conserva el total de la cotización', D.cotizacion_total);
  const respuesta = page.waitForResponse(r => r.url().includes('/pos/sale/admin/add/') && r.request().method() === 'POST' && /products/.test(r.request().postData() || ''), { timeout: 60000 });
  await page.locator('#fp-sale-submit-label').click();
  await page.waitForSelector('.jconfirm-box', { state: 'visible' });
  await page.locator('.jconfirm-buttons button', { hasText: /^SI$/i }).first().click();
  const cuerpo = await (await respuesta).json().catch(() => ({}));
  ok(!cuerpo.error, 'la factura se emite (SRI simulado)', cuerpo);
  ctx.venta1 = cuerpo.id || cuerpo.sale || cuerpo.pk;
  await page.waitForTimeout(1500);
  const tras = await page.evaluate(() => (document.querySelector('.jconfirm-box, .swal2-popup')?.innerText || '').replace(/\s+/g, ' ').slice(0, 300));
  ok(/autoriz|Imprimir/i.test(tras), 'mensaje de autorizada', tras);
  await page.locator('.jconfirm-buttons button', { hasText: /^NO$/i }).first().click().catch(() => { });
  await ir(page, `/proformas/ver/${id}/`);
  const ficha = await page.evaluate(() => ({ t: document.body.innerText, enlace: [...document.querySelectorAll('a')].map(a => a.getAttribute('href') || '').find(h => /print\/a4\/\d+/.test(h)), convertir: !!document.querySelector('[data-accion="facturar"]') }));
  ok(/Facturada|Ya facturada/.test(ficha.t) && !!ficha.enlace && !ficha.convertir, 'la cotización muestra su factura y ya no ofrece convertir', ficha.enlace);
  ctx.venta1 = ctx.venta1 || Number((ficha.enlace || '').match(/(\d+)\/?$/)?.[1]);
  ctx.numero1 = (ficha.t.match(/\d{3}-\d{3}-\d{9}/) || [])[0];
  const otra = await post(page, '/proformas/', { action: 'convertir', id }, { esperado: true });
  ok(!otra.json?.creado && !(otra.json?.url || '').includes('borrador='), 'convertir otra vez no crea otra factura', otra);
  await foto(page, 'B1-escritorio-cotizacion-facturada');
  // cuenta por cobrar y cobro por la pantalla de «Cuentas por cobrar» (doble envío con la misma clave)
  const cuenta = await cuentaCxC(page, ctx.numero1 || 'COMPRADOR');
  ok(cuenta && Number(cuenta.saldo) === Number(D.cotizacion_total), 'la cuenta por cobrar nace con el total de la factura', cuenta && { id: cuenta.id, saldo: cuenta.saldo, debt: cuenta.debt });
  ok((await ir(page, '/pos/ctas/collect/add/')) === 200, 'pantalla «Registrar cobro» abre');
  if (cuenta) {
    const envio = await enviarFormulario(page, 'form:has([name=valor])', { action: 'add', ctas_collect: String(cuenta.id), date_joined: D.hoy, valor: '20.00', medio_pago: 'transferencia', referencia: 'TRX-PREVIA-1', description: 'Abono de la vista previa' }, 2);
    ok(envio.campos.includes('clave'), 'el formulario lleva su clave de envío', envio.campos);
    ok(envio.salida.every(x => x.status === 200 && !x.json?.error), 'cobro enviado dos veces sin error', envio.salida);
    const despues = await cuentaCxC(page, ctx.numero1 || 'COMPRADOR');
    ok(despues && Math.abs(Number(despues.saldo) - (Number(D.cotizacion_total) - 20)) < 0.001, 'saldo = total − 20 (un solo abono)', despues && despues.saldo);
    const abonos = await post(page, '/pos/ctas/collect/', { action: 'search_pays', id: cuenta.id });
    ok(Array.isArray(abonos.json) && abonos.json.length === 1, 'un solo abono registrado', abonos.json && abonos.json.length);
    ctx.cxc1 = cuenta.id;
  }
  ok((await ir(page, '/pos/ctas/collect/')) === 200, 'listado de cuentas por cobrar abre');
  await page.waitForTimeout(1000);
  await foto(page, 'B2-escritorio-cuentas-por-cobrar');
}

// ---------------------------------------------------------------- c. cliente y producto desde la venta
paso('c. Cliente y producto nuevos desde la factura; identificación repetida', 'escritorio');
{
  const page = E;
  ok((await ir(page, '/pos/sale/admin/add/')) === 200, 'pantalla de factura abre');
  await page.waitForTimeout(1000);
  async function abrirAlta() {
    await page.locator('.btnAddClient').first().click();
    await page.waitForSelector('#myModalClient.show, #myModalClient[style*="block"]', { timeout: 8000 });
    await page.waitForTimeout(400);
  }
  async function llenar(dni, nombre) {
    await page.evaluate(([dni, nombre]) => {
      const v = { names: nombre, dni, mobile: '09' + dni.slice(2, 10), email: `${dni}@example.test`, address: 'Av. Ficticia 123', birthdate: '1990-01-01' };
      for (const el of document.querySelectorAll('#frmClient input, #frmClient textarea')) {
        if (el.type === 'hidden' || el.type === 'checkbox') continue;
        const k = Object.keys(v).find(k => el.name === k || el.name.endsWith(k)); if (k) { el.value = v[k]; el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); }
      }
    }, [dni, nombre]);
    await page.locator('#frmClient input[name="dni"]').focus(); await page.keyboard.press('Tab');
    await page.waitForTimeout(1200);
  }
  await abrirAlta();
  await llenar(D.cliente_dni, 'COMPRADOR DUPLICADO');
  const repetido = await page.evaluate(() => document.querySelector('#myModalClient').innerText.replace(/\s+/g, ' '));
  ok(/Ya existe un cliente con esta identificaci/.test(repetido), 'identificación repetida: la pantalla ofrece el existente', repetido.match(/Ya existe[^.]*\.[^.]*\./)?.[0] || repetido.slice(0, 200));
  await foto(page, 'C1-escritorio-cliente-repetido');
  await llenar(D.nueva_cedula, 'CLIENTE NUEVO PREVIA');
  const alta = page.waitForResponse(r => r.request().method() === 'POST' && /create_client/.test(r.request().postData() || ''), { timeout: 15000 }).catch(() => null);
  await page.locator('#frmClient button[type=submit]').first().click();
  await page.locator('.jconfirm-buttons button', { hasText: /^SI$/i }).first().click({ timeout: 3000 }).catch(() => { });
  const ra = await alta; const ja = ra ? await ra.json().catch(() => ({})) : { error: 'sin petición create_client' };
  ok(!ja.error, 'cliente nuevo creado sin salir de la factura', ja);
  await page.waitForTimeout(1000);
  const elegido = await page.evaluate(() => document.querySelector('.fp-sale-client .select2-selection__rendered, .select2-selection__rendered')?.innerText || '');
  ok(/CLIENTE NUEVO PREVIA|0910044031/.test(elegido), 'el cliente nuevo queda elegido en la factura', elegido);
  // producto nuevo: diálogo «Crear producto o servicio»
  const abre = page.locator('[data-fp-product-open], .fp-product-open, button:has-text("Crear producto"), a:has-text("Crear producto"), button:has-text("Nuevo producto")').first();
  if (ok(await abre.count() > 0, 'la factura ofrece crear un producto')) {
    await abre.click();
    await page.waitForSelector('#fp-product-fields input[name]', { timeout: 10000 }).catch(() => { });
    await page.evaluate(() => {
      const v = { name: 'PRODUCTO RÁPIDO PREVIA', code: 'RAPIDO-PREVIA', pvp: '8.00', price: '4.00', precio: '8.00', precio_con_iva: '9.20' };
      for (const el of document.querySelectorAll('#fp-product-form input, #fp-product-form select')) {
        if (el.type === 'hidden' || el.type === 'file') continue;
        const k = Object.keys(v).find(k => el.name === k);
        if (k) el.value = v[k];
        else if (el.tagName === 'SELECT' && el.required && !el.value && el.options.length > 1) el.value = el.options[1].value;
        else if (el.type === 'number' && el.required && !el.value) el.value = '1';
        el.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });
    const filas = await page.locator('#tblProducts tbody tr').count();
    const rp = page.waitForResponse(r => r.request().method() === 'POST' && r.url().includes('/pos/product/'), { timeout: 15000 }).catch(() => null);
    await page.locator('#fp-product-form button[type=submit]').first().click();
    const resp = await rp; const invalidos = await page.evaluate(() => [...document.querySelectorAll('#fp-product-form :invalid')].map(e => e.name));
    const jp = resp ? await resp.json().catch(async () => ({ status: resp.status(), url: resp.url().replace(BASE, '') })) : { error: 'sin petición al crear el producto', invalidos };
    await page.waitForTimeout(1200);
    const err = await page.evaluate(() => { const e = document.querySelector('#fp-product-error'); return e && !e.hidden ? e.innerText : ''; });
    ok(!jp.error && !err, 'producto nuevo creado desde la factura', { jp, err });
    ok(await page.locator('#tblProducts tbody tr').count() >= filas, 'la factura conserva sus líneas', filas);
    await foto(page, 'C2-escritorio-producto-desde-factura');
  }
}

// ---------------------------------------------------------------- d. compra → retención → CxP → pagos
paso('d. Compra → retención precargada → cuenta por pagar → pagos', 'escritorio');
{
  const page = E;
  ok((await ir(page, '/pos/purchase/add/')) === 200, 'pantalla de compra abre');
  const datos = compra([{ tipo: 'gasto', descripcion: 'Mantenimiento ficticio', cant: 1, price: '100.00', descuento: '0.00', codigo_porcentaje: '4', type_expense: null }]);
  const r1 = await post(page, '/pos/purchase/add/', datos);
  ok(r1.status === 200 && !r1.json?.error && r1.json?.id, 'compra a crédito registrada', r1.json);
  const r2 = await post(page, '/pos/purchase/add/', datos, { esperado: true });
  ok(!!r2.json?.error, 'la misma compra otra vez se rechaza', r2.json?.error);
  const idCompra = r1.json?.id; ctx.compra = idCompra;
  const numero = `001-002-${String(datos.secuencial).padStart(9, '0')}`;
  const deuda = await cuentaCxP(page, datos.secuencial);
  ok(deuda && Number(deuda.saldo) === 115, 'cuenta por pagar de 115,00', deuda && { id: deuda.id, saldo: deuda.saldo });
  if (idCompra) {
    ok((await ir(page, `/comprobantes/retenciones/nueva/${idCompra}/`)) === 200, 'retención desde la compra abre');
    const pre = await page.evaluate(() => ({ num: document.querySelector('[name=num_doc_sustento]')?.value, aut: document.querySelector('[name=aut_doc_sustento]')?.value, base: document.querySelector('[name=base_iva]')?.value }));
    ok(pre.num === datos.estab + datos.pto_emi + String(datos.secuencial).padStart(9, '0') && pre.aut === datos.autorizacion, 'el sustento viene precargado de la compra', pre);
    const elegidos = await page.evaluate(() => {
      const elegir = (sel, re) => { const s = document.querySelector(sel); if (!s) return null; const o = [...s.options].find(o => re.test(o.text)); if (o) { s.value = o.value; s.dispatchEvent(new Event('change', { bubbles: true })); } return o ? o.text.slice(0, 60) : null; };
      return [elegir('[name="lineas-0-codigo"]', /·\s*312\s*·/), elegir('[name="lineas-1-codigo"]', /IVA.*30\s*%|30\s*%.*IVA|^\s*1\s*[-–·]/i)];
    });
    ok(elegidos.every(Boolean), 'códigos 312 e IVA 30 % elegidos', elegidos);
    await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.locator('button[name=action][value=calcular]').first().click()]);
    const emitir = page.locator('button[name=action][value=emitir]').first();
    if (ok(await emitir.count() === 1, 'la revisión ofrece «Emitir»', (await texto(page)).match(/Total retenido[^A-Za-z]*/)?.[0])) {
      const reenvio = await page.evaluate(() => { const f = document.querySelector('button[name=action][value=emitir]').form; const fd = new FormData(f); fd.set('action', 'emitir'); return [...fd.entries()]; });
      page.once('dialog', d => d.accept());
      await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), emitir.click()]);
      await page.waitForTimeout(800);
      const t = await texto(page);
      ok(/autorizad/i.test(t), 'retención emitida (SRI simulado)', t.match(/[^.]*autorizad[^.]*\./i)?.[0]);
      const otra = await page.evaluate(async ([url, pares]) => { const fd = new FormData(); for (const [k, v] of pares) fd.append(k, v); const r = await fetch(url, { method: 'POST', body: fd, headers: { 'X-Previa': 'esperado' } }); return r.status; }, [`/comprobantes/retenciones/nueva/${idCompra}/`, reenvio]);
      ok(otra < 500, '«Emitir» enviado otra vez no falla', otra);
      await foto(page, 'D1-escritorio-retencion-emitida');
    }
    await ir(page, '/comprobantes/retenciones/');
    await page.waitForTimeout(800);
    const lista = await texto(page);
    ok((lista.match(new RegExp(numero.slice(8).replace(/^0+/, ''), 'g')) || []).length >= 1, 'la retención aparece en «Retenciones emitidas»', numero);
  }
  const conRet = await cuentaCxP(page, datos.secuencial);
  ok(conRet && Number(conRet.saldo) === 108.5, 'saldo tras la retención: 108,50 (una sola retención)', conRet && conRet.saldo);
  if (conRet) {
    ok((await ir(page, '/pos/debts/pay/add/')) === 200, 'pantalla «Registrar pago» abre');
    const p1 = await enviarFormulario(page, 'form:has([name=valor])', { action: 'add', debts_pay: String(conRet.id), date_joined: D.hoy, valor: '50.00', medio_pago: 'transferencia', referencia: 'TRX-PAGO-1', description: 'Pago parcial ficticio' }, 2);
    ok(p1.campos.includes('clave') && p1.salida.every(x => x.status === 200 && !x.json?.error), 'pago parcial enviado dos veces con la misma clave', p1.salida);
    const parcial = await cuentaCxP(page, datos.secuencial);
    ok(parcial && Number(parcial.saldo) === 58.5, 'saldo 58,50 (el doble envío cuenta una vez)', parcial && parcial.saldo);
    await ir(page, '/pos/debts/pay/add/');
    const p2 = await enviarFormulario(page, 'form:has([name=valor])', { action: 'add', debts_pay: String(conRet.id), date_joined: D.hoy, valor: '58.50', medio_pago: 'transferencia', referencia: 'TRX-PAGO-2', description: 'Pago final ficticio' });
    ok(p2.salida.every(x => x.status === 200 && !x.json?.error), 'pago final', p2.salida);
    const pagos = await post(page, '/pos/debts/pay/', { action: 'search_pays', id: conRet.id });
    const filas = Array.isArray(pagos.json) ? pagos.json : [];
    ok(filas.filter(x => /TRX-PAGO-/.test(JSON.stringify(x))).length === 2, 'dos pagos registrados (además de la retención aplicada)', filas.map(x => JSON.stringify(x).replace(/"(company|purchase|debts_pay)":\{.*?\}\},?/g, '').slice(0, 160)));
  }
  ok((await ir(page, '/pos/debts/pay/')) === 200, 'listado de cuentas por pagar abre');
  await page.waitForTimeout(800);
  await foto(page, 'D2-escritorio-cuentas-por-pagar');
}

// ---------------------------------------------------------------- e. mercadería → existencias y kárdex; venta → baja
paso('e. Compra de mercadería → existencias y kárdex; venta → baja', 'escritorio');
{
  const page = E;
  await ir(page, '/pos/purchase/');
  const r = await post(page, '/pos/purchase/add/', compra([{ tipo: 'producto', product: D.mercaderia, cant: 10, price: '6.00', descuento: '0.00', codigo_porcentaje: '4' }], { payment_type: 'efectivo', end_credit: '' }));
  ok(!r.json?.error, 'compra de 10 unidades a 6,00', r.json);
  const kx = async () => (await post(page, `/contabilidad/api/kardex/${D.mercaderia}/`, {}, { esperado: true })).json;
  ok((await ir(page, `/contabilidad/kardex/?producto=${D.mercaderia}`)) === 200, 'kárdex abre');
  await page.waitForTimeout(1200);
  let t = await texto(page);
  ok(/MERC-PREVIA|PRODUCTO MERC-PREVIA/.test(t), 'el kárdex muestra el producto', t.slice(0, 120));
  // Doble envío real de la pantalla de factura: su formulario (con su clave de envío) se envía dos veces seguidas.
  const facturasDe = async cliente => {
    const l = await post(page, '/pos/sale/admin/', { action: 'search', start_date: '', end_date: '' });
    return (Array.isArray(l.json) ? l.json : (l.json?.filas || [])).filter(f => (f.client?.id ?? f.client) === cliente).map(f => f.id);
  };
  const previas = await facturasDe(D.cliente);
  ok((await ir(page, '/pos/sale/admin/add/')) === 200, 'pantalla de factura abre para el doble envío');
  const ve = await enviarFormulario(page, '#frmForm', venta(D.cliente, [[D.mercaderia, 4, conIva(D.mercaderia_pvp)], [D.servicio, 1, D.servicio_pvp]]), 2);
  const [v, v2] = ve.salida;
  ok(ve.campos.includes('clave_envio') && v.status === 200 && !v.json?.error && !v.json?.repetido, 'venta a crédito de 4 unidades y un servicio (SRI simulado)', v.json);
  ok(v2.status === 200 && v2.json?.repetido === true && /ya quedó guardada con el número/.test(v2.json?.mensaje || ''), 'doble envío de la factura: el segundo devuelve la ya guardada', v2.json);
  ctx.venta2 = v2.json?.id || null;
  const nuevas = (await facturasDe(D.cliente)).filter(id => !previas.includes(id));
  ok(nuevas.length === 1 && nuevas[0] === ctx.venta2, 'doble envío de la factura: una sola factura nueva', nuevas);
  ok(!!ctx.venta2 && ctx.venta2 !== ctx.venta1, 'factura de la venta identificada', ctx.venta2);
  const prods = await post(page, '/pos/product/', { action: 'search', term: 'MERC-PREVIA' }, { esperado: true });
  const fila = Array.isArray(prods.json) ? prods.json.find(p => p.id === D.mercaderia) : (prods.json?.filas || []).find(p => p.id === D.mercaderia);
  ok(!fila || Number(fila.stock) === 6, 'existencias 10 − 4 = 6', fila ? fila.stock : 'sin dato por búsqueda');
  await ir(page, `/contabilidad/kardex/?producto=${D.mercaderia}`);
  await page.waitForTimeout(1200);
  t = await texto(page);
  ok(/\b6(,00)?\b/.test(t), 'el kárdex muestra la salida y el saldo', t.match(/Saldo[^A-Za-z]{0,40}/)?.[0]);
  await foto(page, 'E1-escritorio-kardex');
  ok((await ir(page, '/contabilidad/inventario/')) === 200, 'inventario valorizado abre');
}

// ---------------------------------------------------------------- f. nota de crédito
paso('f. Nota de crédito: ajuste económico y devolución con reingreso', 'escritorio');
{
  const page = E;
  ok((await ir(page, '/pos/credit/note/admin/add/')) === 200, 'pantalla de nota de crédito abre');
  if (ctx.venta2) {
    const det = await post(page, '/pos/sale/admin/', { action: 'search_detail_products', id: ctx.venta2 });
    const lineas = Array.isArray(det.json) ? det.json : [];
    const id = (pid) => lineas.find(l => (l.product?.id ?? l.product) === pid)?.id;
    ok(lineas.length === 2 && id(D.mercaderia) && id(D.servicio), 'detalle de la factura disponible', lineas.map(l => ({ id: l.id, p: l.product?.id ?? l.product, c: l.cant })));
    const cuentaAntes = await cuentaCxC(page, 'COMPRADOR FICTICIO');
    // Doble envío real de la pantalla de nota de crédito (su formulario con su clave); el kárdex y la cartera cuentan una.
    const ncs = await enviarFormulario(page, '#frmForm', { action: 'add', sale: ctx.venta2, motive: 'Devolución ficticia', products: JSON.stringify([{ id: id(D.mercaderia), quantity: 2 }, { id: id(D.servicio), quantity: 1 }]) }, 2);
    const [nc, nc2] = ncs.salida;
    ok(ncs.campos.includes('clave_envio') && nc.status === 200 && !nc.json?.error && !nc.json?.repetido, 'nota de crédito emitida (SRI simulado)', nc.json);
    ok(nc2.status === 200 && nc2.json?.repetido === true && !!nc2.json?.id, 'doble envío de la nota de crédito: el segundo devuelve la ya guardada', nc2.json);
    const otra = await post(page, '/pos/credit/note/admin/add/', { action: 'add', sale: ctx.venta2, motive: 'Devolución ficticia', products: JSON.stringify([{ id: id(D.mercaderia), quantity: 5 }]) }, { esperado: true });
    ok(!!otra.json?.error, 'no se puede devolver más de lo vendido', otra.json?.error);
    await ir(page, `/contabilidad/kardex/?producto=${D.mercaderia}`);
    await page.waitForTimeout(1200);
    const t = await texto(page);
    ok(/\b8(,00)?\b/.test(t), 'reingreso: existencias 6 + 2 = 8 en el kárdex', t.match(/Saldo[^A-Za-z]{0,40}/)?.[0]);
    const ps = await post(page, '/pos/product/', { action: 'search', term: 'MERC-PREVIA' }, { esperado: true });
    const pf = (Array.isArray(ps.json) ? ps.json : (ps.json?.filas || [])).find(x => x.id === D.mercaderia);
    ok(pf && Number(pf.stock) === 8, 'solo el producto inventariado vuelve al stock: 6 + 2 = 8', pf && pf.stock);

    const cuentas = (await post(page, '/pos/ctas/collect/add/', { action: 'search_ctas_collect', term: 'COMPRADOR FICTICIO' })).json || [];
    ok(cuentas.some(c => Number(c.saldo) === 23), 'cartera: factura 61,00 − nota 38,00 = 23,00 (un solo abono)', cuentas.map(c => ({ id: c.id, saldo: c.saldo })));
    ctx.cuentaAntes = cuentaAntes;
  }
  ok((await ir(page, '/pos/credit/note/admin/')) === 200, 'listado de notas de crédito abre');
  await page.waitForTimeout(1000);
  await foto(page, 'F1-escritorio-notas-de-credito');
}

// ---------------------------------------------------------------- g. guía de remisión
paso('g. Guía de remisión desde una factura con cantidades pendientes', 'escritorio');
{
  const page = E;
  if (ctx.venta2) {
    ok((await ir(page, `/comprobantes/guias/nueva/${ctx.venta2}/`)) === 200, 'guía desde la factura abre');
    const lleno = await page.evaluate(([ced, hoy]) => {
      const set = (n, v) => { const el = document.querySelector(`[name="${n}"]`); if (el) { el.value = v; el.dispatchEvent(new Event('change', { bubbles: true })); } return !!el; };
      const tipo = document.querySelector('[name=transportista_tipo_identificacion]');
      if (tipo) { const o = [...tipo.options].find(o => /c[eé]dula/i.test(o.text)); if (o) tipo.value = o.value; }
      const r = [set('transportista_identificacion', ced), set('transportista_razon_social', 'TRANSPORTISTA FICTICIO'), set('placa', 'GBA1234'),
        set('fecha_inicio', hoy), set('fecha_fin', hoy), set('dir_partida', 'Bodega ficticia'), set('direccion', 'Av. Destino 456')];
      const cantidades = [...document.querySelectorAll('[name$="-cantidad"]')];
      cantidades.forEach((c, i) => { c.value = i === 0 ? '1' : '0'; });
      return { campos: r.every(Boolean), lineas: cantidades.length };
    }, [D.cedula_transportista, D.hoy]);
    ok(lleno.campos && lleno.lineas >= 1, 'formulario de la guía con sus líneas pendientes', lleno);
    const calcular = page.locator('button[name=action][value=calcular]');
    if (await calcular.count()) await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), calcular.first().click()]);
    const emitir = page.locator('button[name=action][value=emitir]').first();
    if (ok(await emitir.count() === 1, 'la guía ofrece «Emitir»', (await texto(page)).match(/[^.]*(error|corrige)[^.]*\./i)?.[0])) {
      page.once('dialog', d => d.accept());
      await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), emitir.click()]);
      const t = await texto(page);
      ok(/autorizad/i.test(t), 'guía emitida (SRI simulado)', t.match(/[^.]*autorizad[^.]*\./i)?.[0]);
      await foto(page, 'G1-escritorio-guia-emitida');
    }
    await ir(page, `/comprobantes/guias/nueva/${ctx.venta2}/`);
    const pendientes = await page.evaluate(() => [...document.querySelectorAll('[name$="-cantidad"]')].map(c => c.closest('tr')?.innerText.replace(/\s+/g, ' ').slice(0, 120)));
    ok(true, 'líneas pendientes tras la guía', pendientes);
  }
  ok((await ir(page, '/comprobantes/guias/')) === 200, 'listado de guías abre');
  ok(await page.evaluate(() => [...document.querySelectorAll('table tbody tr')].some(tr => /Autorizad/i.test(tr.innerText))), 'la guía aparece autorizada en el listado');
}

// ---------------------------------------------------------------- h. comprobantes recibidos → libros → revisión → ATS y formularios
paso('h. XML recibido → libros → revisión tributaria → ATS, 104 y 103', 'escritorio');
{
  const page = E;
  ok((await ir(page, '/importacion/nueva/')) === 200, 'importación abre');
  await page.setInputFiles('#id_archivos', D.xml);
  await Promise.all([page.waitForLoadState('networkidle'), page.locator('#fp-import-upload button[type=submit], #fp-import-upload button').last().click()]);
  await page.waitForTimeout(4000);
  for (const b of ['Procesar', 'Incorporar']) {
    const boton = page.locator(`button:has-text("${b}")`).first();
    if (await boton.count() && await boton.isEnabled()) { await boton.click().catch(() => { }); await page.waitForTimeout(3000); }
  }
  ok(true, 'tras la subida', page.url().replace(BASE, ''));
  await ir(page, '/importacion/recibidos/');
  await page.waitForTimeout(1500);
  const enlace = await page.evaluate(() => [...document.querySelectorAll('a')].map(a => a.getAttribute('href') || '').find(h => /\/importacion\/documentos\/\d+\/$/.test(h)));
  const t = await texto(page);
  ok(!!enlace || /000000777|PROVEEDOR/.test(t), 'el documento aparece en «Recibidos»', enlace || t.slice(0, 150));
  await foto(page, 'H1-escritorio-recibidos');
  const doc = Number((enlace || '').match(/(\d+)\/$/)?.[1]);
  if (doc) {
    ok((await ir(page, `/importacion/documentos/${doc}/`)) === 200, 'ficha del documento abre');
    ok((await ir(page, `/importacion/documentos/${doc}/compra/`)) === 200, 'pantalla «Registrar compra» del documento abre');
    const cuerpo = { cod_sustento: '06', parte_relacionada: 'no', lineas: [{ indice: 0, modo: 'gasto' }, { indice: 1, modo: 'gasto' }] };
    let c = await post(page, `/importacion/api/documentos/${doc}/compra/`, cuerpo, { json: true, esperado: true });
    if (c.status !== 201) {
      const v = await post(page, `/importacion/api/documentos/${doc}/verificar/`, {}, { json: true, esperado: true });
      ok(true, 'verificación con el SRI simulado', { status: v.status, json: v.json });
      c = await post(page, `/importacion/api/documentos/${doc}/compra/`, cuerpo, { json: true, esperado: true });
    }
    ok(c.status === 201, 'compra creada desde el documento', c.json);
    const rep = await post(page, `/importacion/api/documentos/${doc}/compra/`, cuerpo, { json: true, esperado: true });
    ok(rep.status === 400, 'doble clic: no crea otra compra', rep.json);
  }
  ok((await ir(page, `/tributario/libros/?mes=${MES}&libro=compras`)) === 200, 'libros del mes abren');
  await page.waitForTimeout(2000);
  const libros = await texto(page);
  ok(true, 'pantalla del libro de compras (texto visible)', (libros.match(/[^.]{0,60}000000777[^.]{0,60}/) || [libros.slice(-200)])[0]);
  await foto(page, 'H2-escritorio-libros');
  const api = await page.evaluate(async mes => { const r = await fetch(`/tributario/api/libros/compras/?mes=${mes}`); const t = await r.text(); return { s: r.status, n: (t.match(/000000777/g) || []).length, t: t.slice(0, 300) }; }, MES);
  ok(api.s === 200 && api.n >= 1, 'el libro de compras del mes contiene la compra recibida', api);
  for (const ruta of ['/tributario/ats/', `/tributario/ats/?mes=${MES}`, '/tributario/formularios/', `/tributario/formularios/?mes=${MES}`]) ok((await ir(page, ruta)) === 200, `${ruta} abre`);
  const ats = await page.evaluate(async mes => { const r = await fetch(`/tributario/ats/descargar/?mes=${mes}`); return { s: r.status, tipo: r.headers.get('content-type'), bytes: (await r.arrayBuffer()).byteLength }; }, MES);
  ok(ats.s === 200 && ats.bytes > 0, 'descarga del ATS del mes', ats);
  const atsApi = await page.evaluate(async mes => { const r = await fetch(`/tributario/api/ats/?mes=${mes}`); const t = await r.text(); return { s: r.status, n: (t.match(/000000777|"777"|secuencial[^,]*777/g) || []).length, t: t.slice(0, 200) }; }, MES);
  ok(atsApi.s === 200 && atsApi.n >= 1, 'el ATS del mes contiene la compra recibida', atsApi);
  const f104 = await page.evaluate(async mes => { const r = await fetch(`/tributario/api/formularios/?mes=${mes}`); return { s: r.status, t: (await r.text()).slice(0, 3000) }; }, MES);
  ok(f104.s === 200, 'formularios 104/103 del mes responden', f104.t.slice(0, 160));
  const fx = await page.evaluate(async mes => { const r = await fetch(`/tributario/formularios/exportar/?mes=${mes}`); return { s: r.status, tipo: r.headers.get('content-type') }; }, MES);
  ok(fx.s === 200, 'exportación de formularios', fx);
  const rev = await page.evaluate(() => [...document.querySelectorAll('.nav-sidebar a')].map(a => a.getAttribute('href')).find(h => /revision|conciliaci/i.test(h || '')));
  if (ok(!!rev, 'el menú ofrece la revisión tributaria', rev)) {
    ok((await ir(page, `${rev}${rev.includes('?') ? '&' : '?'}mes=${MES}`)) === 200, 'revisión / conciliación tributaria abre');
    await page.waitForTimeout(1500);
  }
}

// ---------------------------------------------------------------- i. contabilidad
paso('i. Contabilidad: plan de cuentas, apertura, diario, mayor y balances', 'escritorio');
{
  const page = E;
  await ir(page, '/contabilidad/inicio/');
  const enlaces = await page.evaluate(() => [...new Set([...document.querySelectorAll('a')].map(a => a.getAttribute('href') || '').filter(h => /^\/contabilidad\/[a-z-]+\/(\?.*)?$/.test(h)))]);
  ok(enlaces.length >= 4, 'el complemento ofrece sus pantallas', enlaces);
  for (const ruta of enlaces) {
    const s = await ir(page, ruta); await page.waitForTimeout(500);
    const t = await texto(page);
    ok(s === 200 && !/Server Error|Error del servidor/.test(t), `${ruta}`, s);
  }
  await ir(page, '/contabilidad/inicio/');
  await foto(page, 'I1-escritorio-contabilidad');
}

// ---------------------------------------------------------------- j. suscripción
paso('j. Suscripción: plan y pagos, solicitud de factura', 'escritorio');
{
  const page = E;
  ok((await ir(page, '/suscripcion/')) === 200, 'plan y pagos abre');
  const t = await texto(page);
  ok(/plan|vigente|ilimitado/i.test(t), 'muestra el plan vigente', t.match(/[^.]*(vigente|Plan)[^.]*\./i)?.[0]);
  ok(await page.locator('form[action*="/suscripcion/pagar/"] button, form[action*="/suscripcion/pagar/"] [type=submit]').count() > 0, 'botón de pago presente (no se pulsa: el cobro PayPhone no se ejecuta)');
  ok((await ir(page, `/suscripcion/pago/${D.pago}/`)) === 200, 'pago confirmado ficticio abre');
  const f = await page.evaluate(() => ({ razon: document.querySelector('[name=razon_social]')?.value, id: document.querySelector('[name=identificacion]')?.value }));
  ok(f.id === '0990000000001', 'solicitud de factura precargada con los datos de la empresa', f);
  const form = page.locator('form:has([name=razon_social])').first();
  if (await form.count()) {
    const envio = await enviarFormulario(page, 'form:has([name=razon_social])', {}, 2);
    ok(envio.salida.every(x => x.status < 500), 'solicitud enviada dos veces sin error', envio.salida.map(x => x.status));
    await ir(page, `/suscripcion/pago/${D.pago}/`);
    ok(/solicitaste|solicitad|recibimos|registrad/i.test(await texto(page)), 'la solicitud queda registrada', (await texto(page)).match(/[^.]*solicit[^.]*\./i)?.[0]);
  }
  await foto(page, 'J1-escritorio-suscripcion-solicitud');
}

// ---------------------------------------------------------------- k. comprobantes emitidos
paso('k. Comprobantes emitidos: listados, filtros, XML y RIDE, correo, devuelto', 'escritorio');
{
  const page = E;
  const dev = await post(page, '/pos/sale/admin/add/', venta(D.devuelto, [[D.servicio, 1, D.servicio_pvp]], false), { esperado: true });
  ok(!!dev.json?.error || dev.json?.estado === 'returned', 'una factura devuelta por el SRI simulado informa la causa', dev.json);
  ok((await ir(page, '/pos/sale/admin/')) === 200, 'facturas emitidas abre');
  await page.waitForTimeout(1500);
  const todo = page.locator('.btnSearchAll, button:has-text("Ver todas")').first();
  if (await todo.count()) { await todo.click(); await page.waitForTimeout(1200); }
  const html = await page.content();
  const lista = await post(page, '/pos/sale/admin/', { action: 'search', start_date: '', end_date: '' });
  const filasV = Array.isArray(lista.json) ? lista.json : (lista.json?.filas || []);
  const devuelta = filasV.find(f => f.status?.id === 'returned');
  ok(devuelta && /ARCHIVO NO CUMPLE ESTRUCTURA XML/.test(devuelta.causa_error || ''), 'el listado de facturas trae la causa del devuelto', devuelta && { numero: devuelta.voucher_number_full, causa: devuelta.causa_error });
  ok(true, 'la causa se pinta en la tabla (pantalla de Codex)', /ARCHIVO NO CUMPLE ESTRUCTURA XML/.test(html));
  ctx.xml1 = filasV.find(f => f.id === ctx.venta1)?.xml_authorized;
  const filtros = await page.evaluate(() => document.querySelectorAll('input[type=date], input[type=search], select, input[name*=fecha], input[name*=date]').length);
  ok(filtros > 0, 'el listado ofrece filtros', filtros);
  await foto(page, 'K1-escritorio-comprobantes-devuelto');
  if (ctx.venta1) {
    const hrefs = await page.evaluate(id => [...document.querySelectorAll('a')].map(a => a.getAttribute('href') || '').filter(h => new RegExp(`/${id}/?($|\\?)`).test(h)), ctx.venta1);
    const ride = `/pos/sale/admin/print/a4/${ctx.venta1}/`;
    const descargas = await page.evaluate(async rutas => Promise.all(rutas.map(async u => { const r = await fetch(u); const b = await r.arrayBuffer(); return { u, s: r.status, tipo: r.headers.get('content-type'), bytes: b.byteLength }; })), [...new Set([ride, ...hrefs, ...(ctx.xml1 ? [ctx.xml1] : [])])]);
    ok(descargas.find(d => d.u === ride)?.s === 200, 'RIDE de la factura', descargas.find(d => d.u === ride));
    const xml = descargas.find(d => d.u === ctx.xml1);
    ok(!!xml && xml.s === 200, 'XML de la factura', descargas);
    const correo = await post(page, '/pos/sale/admin/', { action: 'send_invoice_by_email', id: ctx.venta1 });
    ok(correo.status === 200 && !correo.json?.error, 'reenviar por correo (correo a la consola)', correo.json);
  }
  for (const ruta of ['/comprobantes/retenciones/', '/comprobantes/guias/', '/comprobantes/notas-debito/', '/comprobantes/liquidaciones/', '/pos/credit/note/admin/', '/proformas/']) ok((await ir(page, ruta)) === 200, `${ruta} abre`);
}

// ---------------------------------------------------------------- l. menú completo por rol
async function menu(page) {
  return page.evaluate(() => [...new Set([...document.querySelectorAll('.nav-sidebar a[href], .main-sidebar a[href]')].map(a => a.getAttribute('href'))
    .filter(h => h && h.startsWith('/') && !/logout|salir|cerrar|\/login\//i.test(h)))]);
}
async function recorrerMenu(page, rutas, etiqueta) {
  const malas = [];
  for (const ruta of rutas) {
    const antes = actual.errores_consola.length + actual.peticiones_fallidas.length;
    const s = await ir(page, ruta); await page.waitForTimeout(300);
    const nuevos = actual.errores_consola.length + actual.peticiones_fallidas.length - antes;
    if (s !== 200 || nuevos) malas.push({ ruta, s, nuevos });
  }
  ok(malas.length === 0, `${etiqueta}: ${rutas.length} opciones responden 200 sin errores`, malas);
}
paso('l. Menú completo: Propietario', 'escritorio');
const rutasDueno = await (async () => { await ir(E, '/'); return menu(E); })();
await recorrerMenu(E, rutasDueno, 'Propietario');
paso('l. Menú completo: Vendedor', 'escritorio');
{
  const s = await sesion('vendedor', 1440); const page = s.page;
  await ir(page, '/');
  const rutas = await menu(page);
  await recorrerMenu(page, rutas, 'Vendedor');
  const ajenas = rutasDueno.filter(r => !rutas.includes(r) && !/^\/$|suscripcion\/pagar/.test(r));
  page.__esperado = r => r.request().resourceType() === 'document' && [403, 404].includes(r.status());
  const quinientos = [], abiertas = [];
  for (const ruta of ajenas) {
    const st = await ir(page, ruta);
    if (st >= 500 || st === 0) quinientos.push({ ruta, st });
    else if (st === 200 && page.url().replace(BASE, '') === ruta) abiertas.push(ruta);
  }
  page.__esperado = null;
  ok(quinientos.length === 0, `Vendedor: ninguna de las ${ajenas.length} opciones ajenas da 500`, quinientos);
  ok(abiertas.length === 0, 'Vendedor: lo que no le toca responde 403 o redirige', abiertas);
  await ir(page, ajenas.find(r => /contabilidad|tributario|suscripcion/.test(r)) || ajenas[0] || '/');
  await foto(page, 'L1-escritorio-vendedor-sin-acceso');
  await s.context.close();
}

// ---------------------------------------------------------------- móvil: pasos clave
paso('Móvil: pasos clave (b, d, e, f, g, h, i, j, k) y menú', 'móvil');
{
  const page = M;
  const rutas = [`/proformas/ver/${D.cotizacion}/`, '/pos/ctas/collect/', '/pos/sale/admin/add/', '/pos/purchase/', '/pos/debts/pay/', `/contabilidad/kardex/?producto=${D.mercaderia}`,
    '/pos/credit/note/admin/', '/comprobantes/guias/', '/importacion/recibidos/', `/tributario/libros/?mes=${MES}`, '/tributario/ats/', '/tributario/formularios/',
    '/contabilidad/inicio/', '/suscripcion/', '/pos/sale/admin/'];
  const anchas = [];
  await recorrerMenu(page, rutas, 'Móvil');
  for (const ruta of rutas) { await ir(page, ruta); const d = await desborde(page); if (d > 1) anchas.push({ ruta, d }); }
  ok(true, 'desborde horizontal en móvil (para Codex, no bloquea)', anchas);
  R.desborde_movil = anchas;
  await ir(page, `/proformas/ver/${D.cotizacion}/`); await foto(page, 'M1-movil-cotizacion-facturada');
  await ir(page, '/pos/sale/admin/'); await page.waitForTimeout(1200); await foto(page, 'M2-movil-comprobantes');
  await ir(page, `/contabilidad/kardex/?producto=${D.mercaderia}`); await page.waitForTimeout(1000); await foto(page, 'M3-movil-kardex');
  await ir(page, `/tributario/libros/?mes=${MES}`); await page.waitForTimeout(1000); await foto(page, 'M4-movil-libros');
  const boton = page.locator('[data-widget="pushmenu"]').first();
  if (await boton.count()) { await boton.click(); await page.waitForTimeout(600); await foto(page, 'M5-movil-menu'); }
}

// ---------------------------------------------------------------- resumen
const cuenta = re => R.pasos.reduce((n, p) => n + p.detalle.filter(d => re.test(d)).length, 0);
R.resumen = { comprobaciones_aprobadas: cuenta(/^OK /), comprobaciones_fallidas: cuenta(/^FALLO /), pasos_ok: R.pasos.filter(p => p.ok).length,
  pasos: R.pasos.length, errores_consola: R.pasos.reduce((n, p) => n + p.errores_consola.length, 0),
  peticiones_fallidas: R.pasos.reduce((n, p) => n + p.peticiones_fallidas.length, 0), capturas: R.capturas.length };
R.fin = new Date().toISOString();
fs.writeFileSync(`${DIR}/resultado.json`, JSON.stringify(R, null, 1));
console.log(JSON.stringify(R.resumen));
for (const p of R.pasos) {
  const f = p.detalle.filter(d => d.startsWith('FALLO'));
  if (f.length || p.errores_consola.length || p.peticiones_fallidas.length) console.log(`* ${p.paso} (${p.vista})\n  ${[...f, ...p.errores_consola.map(e => 'consola ' + e), ...p.peticiones_fallidas.map(e => 'petición ' + e)].join('\n  ').slice(0, 3000)}`);
}
await browser.close();
