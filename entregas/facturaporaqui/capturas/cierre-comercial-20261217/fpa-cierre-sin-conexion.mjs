// Pérdida de conexión al emitir (rama fase/cierre-comercial), en navegador sobre la vista previa local 127.0.0.1:8796:
// SQLite, datos ficticios («DEMOSTRACIÓN S.A.»), SRI simulado, correo a la consola y sin red externa.
// Se usan las pantallas reales de factura y de nota de crédito (su botón, su confirmación y su aviso); el guion solo corta
// la conexión del navegador en el envío: antes de llegar al servidor, después de que el servidor guardó (corte de la
// respuesta) y con un 504 del servidor intermedio. Cada comprobante debe quedar una sola vez.
// Uso (desde /root/capturas, con la base recién sembrada): node fpa-cierre-sin-conexion.mjs <carpeta de salida>
import { chromium } from 'playwright';
import fs from 'node:fs';
const BASE = process.env.FPA_URL || 'http://127.0.0.1:8796', P = '/root/invoice15/vista-previa-cierre';
const DIR = process.argv[2] || `${P}/capturas-sin-conexion`;
fs.mkdirSync(DIR, { recursive: true });
const D = JSON.parse(fs.readFileSync(`${P}/datos.json`, 'utf8'));
const clave = f => fs.readFileSync(f, 'utf8').split('\n').find(l => /^Contrase/i.test(l)).split(':').slice(1).join(':').trim();
const MAS30 = new Date(Date.parse(D.hoy) + 30 * 864e5).toISOString().slice(0, 10);
const R = { base: BASE, commit: fs.readFileSync(`${P}/commit.txt`, 'utf8').trim(), inicio: new Date().toISOString(), comprobaciones: [], errores_consola: [], envios: [], capturas: [] };
let fallos = 0;
function ok(c, texto, extra) {
  const linea = `${c ? 'OK' : 'FALLO'} ${texto}${extra === undefined ? '' : ': ' + JSON.stringify(extra).slice(0, 400)}`;
  R.comprobaciones.push(linea); console.log(linea);
  if (!c) fallos += 1;
  return c;
}
const browser = await chromium.launch({ args: ['--no-sandbox'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'es-EC', timezoneId: 'America/Guayaquil' });
const page = await context.newPage();
page.on('pageerror', e => R.errores_consola.push(String(e).slice(0, 300)));
page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) R.errores_consola.push(m.text().slice(0, 300)); });
await page.goto(`${BASE}/login/`, { waitUntil: 'networkidle' });
await page.fill('#id_username', 'dueno.demo'); await page.fill('#id_password', clave(`${P}/dueno.txt`));
await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('.fpa-btn-primary, button[type=submit]')]);
if (/empresas/.test(page.url())) await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('button:has-text("DEMOSTRACIÓN S.A.")')]);

const ir = async ruta => { const r = await page.goto(BASE + ruta, { waitUntil: 'networkidle' }).catch(() => null); return r ? r.status() : 0; };
async function post(url, datos) {
  return page.evaluate(async ([url, datos]) => {
    const token = (typeof csrftoken !== 'undefined' && csrftoken) || (document.cookie.match(/csrftoken=([^;]+)/) || [])[1];
    const body = new URLSearchParams(); for (const [k, v] of Object.entries(datos)) body.append(k, v);
    const r = await fetch(url, { method: 'POST', headers: { 'X-CSRFToken': token, 'X-Requested-With': 'XMLHttpRequest' }, body, credentials: 'same-origin' });
    const t = await r.text(); try { return JSON.parse(t); } catch (e) { return { texto: t.slice(0, 200) }; }
  }, [url, datos]);
}
const filas = j => (Array.isArray(j) ? j : (j?.filas || []));
const facturas = async () => filas(await post('/pos/sale/admin/', { action: 'search', start_date: '', end_date: '' }));
const notas = async () => filas(await post('/pos/credit/note/admin/', { action: 'search', start_date: '', end_date: '' }));
async function foto(nombre) {
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${DIR}/${nombre}.jpg`, type: 'jpeg', quality: 70 }); R.capturas.push(`${nombre}.jpg`);
}

// Corte controlado del envío («action=add») de una pantalla. modo: cortar-antes | cortar-despues | 504-despues | pasar
let modo = 'pasar';
const envios = R.envios;
async function interceptar(ruta) {
  await page.route(u => u.pathname === ruta, async route => {
    const req = route.request(), cuerpo = req.method() === 'POST' ? (req.postData() || '') : '';
    if (!/name="action"\r\n\r\nadd\r\n/.test(cuerpo)) return route.continue();
    const e = { ruta, modo, clave: (cuerpo.match(/name="clave_envio"\r\n\r\n([0-9a-f]+)/) || [])[1] || null };
    envios.push(e);
    try {
      if (modo === 'cortar-antes') { await route.abort('internetdisconnected'); return; }
      const r = await route.fetch(); e.servidor = r.status();
      try { const j = await r.json(); e.respuesta = { id: j.id, repetido: j.repetido === true, error: j.error, mensaje: j.mensaje }; } catch (x) { }
      if (modo === 'cortar-despues') await route.abort('connectionreset');
      else if (modo === '504-despues') await route.fulfill({ status: 504, contentType: 'text/html', body: '<html><body><h1>504 Gateway Time-out</h1></body></html>' });
      else await route.fulfill({ response: r });
    } finally { e.hecho = true; }
  });
}
const llegar = async n => {
  for (let i = 0; i < 300 && !(envios[n - 1] && envios[n - 1].hecho); i++) await page.waitForTimeout(200);
  await page.waitForTimeout(1200);
};
const aviso = () => page.evaluate(() => {
  const p = document.querySelector('.swal2-popup');
  if (!p || p.offsetParent === null) return null;
  const visible = s => { const b = p.querySelector(s); return !!b && getComputedStyle(b).display !== 'none'; };
  return { titulo: p.querySelector('.swal2-title')?.innerText || '', texto: (p.querySelector('.swal2-html-container')?.innerText || '').replace(/\s+/g, ' '),
    reintentar: visible('.swal2-confirm') ? p.querySelector('.swal2-confirm').innerText : '', cerrar: visible('.swal2-cancel') };
});
const confirmar = async () => {
  await page.waitForSelector('.jconfirm-box', { state: 'visible' });
  await page.locator('.jconfirm-buttons button', { hasText: /^SI$/i }).first().click();
};
const avisoCorrecto = a => !!a && a.titulo === 'Sin respuesta del servidor' && /No recargue ni cierre esta página/.test(a.texto) && /no se creará otro/.test(a.texto) && a.reintentar === 'Reintentar' && a.cerrar;

// ---------------------------------------------------------------- factura (borrador de la cotización sembrada)
console.log('— Factura: tres envíos de la misma pantalla con cortes de conexión');
ok((await ir(`/proformas/ver/${D.cotizacion}/`)) === 200, `ficha de ${D.cotizacion_numero}`);
await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('[data-accion="facturar"]')]);
ok(/\/pos\/sale\/admin\/add\/\?borrador=\d+/.test(page.url()), 'convertir abre la factura en borrador', page.url().replace(BASE, ''));
await page.waitForTimeout(1500);
await page.evaluate(fecha => {
  const s = $('select[name="payment_type"]'); s.val('credito').trigger('change');
  const f = $('input[name="end_credit"]'); if (f.length) f.val(fecha).trigger('change');
}, MAS30);
const urlFactura = page.url();
const claveF = await page.inputValue('input[name="clave_envio"]');
ok(/^[0-9a-f]{32}$/.test(claveF), 'la pantalla de factura trae su clave del envío');
const antesF = (await facturas()).map(f => f.id);
await interceptar('/pos/sale/admin/add/');

modo = 'cortar-antes';
await page.locator('#fp-sale-submit-label').click(); await confirmar(); await llegar(1);
let a = await aviso();
ok(avisoCorrecto(a), '1.º envío sin conexión (no llega al servidor): aviso «Sin respuesta del servidor» con «Reintentar»', a);
ok((await facturas()).length === antesF.length, '1.º envío: no se creó ninguna factura');
ok(page.url() === urlFactura && (await page.inputValue('input[name="clave_envio"]')) === claveF, '1.º envío: la pantalla sigue abierta con sus datos y su clave');
await foto('S1-factura-sin-respuesta');

modo = '504-despues';
await page.click('.swal2-confirm'); await llegar(2);
a = await aviso();
ok(envios[1]?.servidor === 200 && !envios[1]?.respuesta?.error && !envios[1]?.respuesta?.repetido, '2.º envío («Reintentar»): el servidor emite la factura, pero el navegador recibe un 504', envios[1]);
ok(avisoCorrecto(a), '2.º envío: la pantalla vuelve a avisar y ofrece «Reintentar»', a);
let ahora = await facturas();
const nuevasF = ahora.filter(f => !antesF.includes(f.id));
ok(nuevasF.length === 1, '2.º envío: la factura quedó guardada aunque la pantalla no lo supo', nuevasF.map(f => f.id));

modo = 'pasar';
await page.click('.swal2-confirm'); await llegar(3);
ok(envios[2]?.servidor === 200 && envios[2]?.respuesta?.repetido === true && envios[2]?.respuesta?.id === nuevasF[0]?.id, '3.º envío («Reintentar», ya con conexión): el servidor responde con la factura ya guardada', envios[2]);
ok((await facturas()).length === antesF.length + 1, 'tres envíos de la pantalla: una sola factura nueva');
ok(envios.length === 3 && envios.every(e => e.clave === claveF), 'los tres envíos llevaron la misma clave', envios.map(e => e.clave));
const trasF = await page.evaluate(() => (document.querySelector('.jconfirm-box, .swal2-popup')?.innerText || '').replace(/\s+/g, ' ').slice(0, 300));
ok(/ya quedó guardada|Imprimir/i.test(trasF), 'la pantalla informa de la factura ya guardada', trasF);
await foto('S2-factura-reintento');
await page.locator('.jconfirm-buttons button', { hasText: /^NO$/i }).first().click().catch(() => { });
await page.waitForTimeout(800);
if (page.unrouteAll) await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => { });

// ---------------------------------------------------------------- nota de crédito (pantalla real, sobre esa factura)
console.log('— Nota de crédito: la respuesta se pierde y se vuelve a pulsar el botón de la pantalla');
const factura = nuevasF[0];
const numero = (JSON.stringify(factura || {}).match(/\d{3}-\d{3}-\d{9}/) || [])[0];
ok((await ir('/pos/credit/note/admin/add/')) === 200, 'pantalla de nota de crédito abre');
const claveN = await page.inputValue('input[name="clave_envio"]');
ok(/^[0-9a-f]{32}$/.test(claveN) && claveN !== claveF, 'la pantalla de nota de crédito trae su propia clave');
const candidatas = await post('/pos/credit/note/admin/add/', { action: 'search_sale', term: (numero || '').slice(-9) || D.cliente_dni });
const elegida = (Array.isArray(candidatas) ? candidatas : []).find(v => v.id === factura?.id);
ok(!!elegida && elegida.detail.length > 0, 'la factura recién emitida se puede acreditar', { numero, lineas: elegida?.detail?.length });
await page.evaluate(obj => {
  select_sale.append(new Option(obj.text, obj.id, true, true)).trigger('change');
  select_sale.trigger({ type: 'select2:select', params: { data: obj } });
}, elegida);
await page.locator('[name="motive"]').fill('Devolución ficticia: prueba de pérdida de conexión');
await page.waitForTimeout(600);
const antesN = (await notas()).map(n => n.id);
await interceptar('/pos/credit/note/admin/add/');

modo = 'cortar-despues';
await page.locator('#frmForm button[type="submit"]').first().click(); await confirmar(); await llegar(4);
a = await aviso();
ok(envios[3]?.servidor === 200 && !envios[3]?.respuesta?.error && !envios[3]?.respuesta?.repetido, '1.º envío: el servidor emite la nota de crédito, pero la conexión se corta antes de la respuesta', envios[3]);
ok(avisoCorrecto(a), '1.º envío: aviso «Sin respuesta del servidor» con «Reintentar»', a);
ok((await notas()).length === antesN.length + 1, '1.º envío: la nota quedó guardada aunque la pantalla no lo supo');
await foto('S3-nota-de-credito-sin-respuesta');

modo = 'pasar';
await page.click('.swal2-cancel'); await page.waitForTimeout(600);          // cierra el aviso y vuelve a pulsar el botón de la pantalla
ok((await page.inputValue('input[name="clave_envio"]')) === claveN, 'tras cerrar el aviso, la pantalla conserva sus datos y su clave');
await page.locator('#frmForm button[type="submit"]').first().click(); await confirmar(); await llegar(5);
ok(envios[4]?.servidor === 200 && envios[4]?.respuesta?.repetido === true && !!envios[4]?.respuesta?.id, '2.º envío (botón de la pantalla): el servidor responde con la nota ya guardada', envios[4]);
const trasN = await notas();
ok(trasN.length === antesN.length + 1, 'dos envíos de la pantalla: una sola nota de crédito nueva');
ok(envios.slice(3).every(e => e.clave === claveN), 'los dos envíos llevaron la misma clave', envios.slice(3).map(e => e.clave));
await page.waitForTimeout(1500);
ok(/\/pos\/credit\/note\/admin\/$/.test(page.url()), 'la pantalla pasa al listado de notas de crédito', page.url().replace(BASE, ''));
const resto = await post('/pos/credit/note/admin/add/', { action: 'search_sale', term: (numero || '').slice(-9) });
const queda = (Array.isArray(resto) ? resto : []).find(v => v.id === factura?.id);
ok(!queda || queda.detail.length === 0, 'la factura quedó acreditada una sola vez (no queda cantidad por devolver)', queda?.detail?.map(l => l.quantity));
await foto('S4-notas-de-credito-listado');

ok(R.errores_consola.length === 0, 'sin errores de JavaScript en consola', R.errores_consola);
R.fin = new Date().toISOString(); R.fallos = fallos; R.total = R.comprobaciones.length;
fs.writeFileSync(`${DIR}/sin-conexion.json`, JSON.stringify(R, null, 1));
console.log(`\n${R.total - fallos} comprobaciones correctas, ${fallos} fallos · ${DIR}/sin-conexion.json`);
await browser.close();
process.exit(fallos ? 1 : 0);
