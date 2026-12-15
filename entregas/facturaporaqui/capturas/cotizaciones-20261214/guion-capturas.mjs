// Capturas reales de «Cotizaciones dentro de Comprobantes emitidos» (rama fase/cotizaciones-en-comprobantes) sobre la vista
// previa local 127.0.0.1:8795 (SQLite, datos ficticios, SRI simulado y red externa bloqueada). Recorre la pantalla como un
// usuario: convierte, emite e intenta convertir otra vez desde una pestaña que quedó abierta.
// Uso (desde /root/capturas): node fpa-cotizaciones-capturas.mjs <carpeta de salida>
import { chromium } from 'playwright';
import fs from 'node:fs';
const BASE = process.env.FPA_URL || 'http://127.0.0.1:8795', dir = process.argv[2];
fs.mkdirSync(dir, { recursive: true });
const clave = fs.readFileSync('/root/invoice15/vista-previa-cotizaciones/dueno.txt', 'utf8').split('\n').find(l => /^Contrase/i.test(l)).split(':').slice(1).join(':').trim();
const R = { errores: [], comprobaciones: [], fallos: [], archivos: [] };
const ok = (c, t, extra) => (c ? R.comprobaciones : R.fallos).push(extra === undefined ? t : `${t}: ${JSON.stringify(extra)}`);
const browser = await chromium.launch({ args: ['--no-sandbox'] });

async function sesion(ancho, alto) {
  const movil = ancho < 800;
  const context = await browser.newContext({ viewport: { width: ancho, height: alto }, deviceScaleFactor: 2, locale: 'es-EC', timezoneId: 'America/Guayaquil', hasTouch: movil, isMobile: movil });
  const page = await context.newPage();
  escuchar(page, ancho);
  await page.goto(`${BASE}/login/`, { waitUntil: 'networkidle' });
  await page.fill('#id_username', 'dueno.demo'); await page.fill('#id_password', clave);
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('.fpa-btn-primary')]);
  if (/empresas/.test(page.url())) await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('button:has-text("DEMOSTRACIÓN S.A.")')]);
  return { context, page, ancho, alto };
}
function escuchar(page, ancho) {
  page.on('pageerror', e => R.errores.push(`${ancho}: ${String(e).slice(0, 300)}`));
  page.on('console', m => { if (m.type() === 'error' && !/favicon|Failed to load resource/.test(m.text())) R.errores.push(`${ancho} consola: ${m.text().slice(0, 300)}`); });
}
async function foto(s, page, nombre, entero = true) {
  await page.waitForTimeout(500);
  if (entero) {
    const h = await page.evaluate(() => Math.max(document.body.scrollHeight, document.querySelector('.content-wrapper')?.scrollHeight || 0) + 70);
    await page.setViewportSize({ width: s.ancho, height: Math.min(Math.max(h, s.alto), 5000) });
    await page.waitForTimeout(300);
  }
  const desborde = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  ok(desborde <= 1, `${nombre}: sin desplazamiento horizontal de la página`, desborde);
  await page.screenshot({ path: `${dir}/${nombre}.png` });
  await page.setViewportSize({ width: s.ancho, height: s.alto });
  R.archivos.push(`${nombre}.png`);
}
const ir = (page, ruta) => page.goto(BASE + ruta, { waitUntil: 'networkidle' });
const lineasFicha = page => page.evaluate(() => [...document.querySelectorAll('table tbody tr')].map(tr => [...tr.children].map(td => td.innerText.trim())).filter(f => f.length >= 6));

async function flujo(s, id, pre, nombres) {
  const { page, context } = s;
  // Pestaña que se queda abierta en la ficha, con el botón «Convertir en factura» todavía a la vista.
  const vieja = await context.newPage(); escuchar(vieja, s.ancho);
  await ir(vieja, `/proformas/ver/${id}/`);
  await ir(page, `/proformas/ver/${id}/`);
  const numero = (await page.title(), await page.evaluate(() => document.body.innerText.match(/PRO-\d+/)[0]));
  const cot = await lineasFicha(page);
  const totalCot = await page.evaluate(() => [...document.querySelectorAll('tr')].find(tr => /TOTAL USD/.test(tr.innerText)).innerText.replace(/\s+/g, ' '));
  ok(await page.locator('[data-accion="facturar"]').count() === 1, `${pre} ${numero}: la ficha ofrece «Convertir en factura»`);
  await page.locator('[data-accion="facturar"]').scrollIntoViewIfNeeded();
  await foto(s, page, nombres.ficha);
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('[data-accion="facturar"]')]);
  const urlBorrador = page.url();
  ok(/\/pos\/sale\/admin\/add\/\?borrador=\d+/.test(urlBorrador), `${pre} ${numero}: convertir abre la factura en borrador`, urlBorrador);
  await page.waitForSelector('#tblProducts tbody tr, table tbody tr');
  await page.waitForTimeout(1200);
  const borrador = await page.evaluate(() => ({
    aviso: document.querySelector('.fp-proforma-aviso')?.innerText || '',
    cliente: document.querySelector('.select2-selection__rendered')?.innerText || '',
    lineas: [...document.querySelectorAll('table tbody tr')].map(tr => [...tr.querySelectorAll('input[type=text],input[type=number],textarea')].map(i => i.value)).filter(f => f.length >= 3),
    total: document.querySelector('[name="total"]')?.value, emitir: document.querySelector('#fp-sale-submit-label')?.innerText,
  }));
  ok(borrador.aviso.includes(`Facturando la cotización ${numero}`) && borrador.aviso.includes('«Emitir factura» es lo único que la envía al SRI'), `${pre} ${numero}: el borrador avisa que nada se envió`, borrador.aviso.slice(0, 120));
  ok(borrador.emitir === 'Emitir factura', `${pre} ${numero}: botón «Emitir factura» presente`);
  ok(borrador.lineas.length === cot.length, `${pre} ${numero}: mismas líneas en el borrador`, { cotizacion: cot, borrador: borrador.lineas });
  ok(totalCot.replace(',', '.').includes(borrador.total), `${pre} ${numero}: mismo total`, { totalCot, total: borrador.total });
  await foto(s, page, nombres.borrador);
  // Convertir otra vez antes de emitir: el mismo borrador, no otro.
  const otra = await page.evaluate(async id => { const r = await fetch('/proformas/', { method: 'POST', headers: { 'X-CSRFToken': csrftoken, 'Content-Type': 'application/x-www-form-urlencoded' }, body: `action=convertir&id=${id}` }); return r.json(); }, id);
  ok(urlBorrador.endsWith(otra.url) && otra.creado === false, `${pre} ${numero}: convertir de nuevo reabre el mismo borrador`, otra);
  if (!nombres.emitida) { await vieja.close(); return { numero }; }
  // Emitir (SRI simulado): la confirmación explícita.
  await page.fill('[name="nota_cobro"]', 'Transferencia ficticia de prueba, sin comprobante.');
  await page.locator('#fp-sale-submit-label').scrollIntoViewIfNeeded();
  await page.locator('#fp-sale-submit-label').click();
  await page.waitForSelector('.jconfirm-box', { state: 'visible' });
  if (nombres.confirmar) await foto(s, page, nombres.confirmar, false);
  await page.locator('.jconfirm-buttons button', { hasText: 'SI' }).click();
  await page.waitForFunction(() => /Imprimir/.test(document.querySelector('.jconfirm-box')?.innerText || '') || document.querySelector('.swal2-popup'), null, { timeout: 60000 });
  const tras = await page.evaluate(() => (document.querySelector('.jconfirm-box, .swal2-popup')?.innerText || '').replace(/\s+/g, ' ').slice(0, 300));
  ok(/Imprimir/.test(tras), `${pre} ${numero}: la factura se emite solo tras confirmar`, tras);
  await foto(s, page, nombres.emitida, false);
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }).catch(() => {}), page.locator('.jconfirm-buttons button', { hasText: 'NO' }).click().catch(() => {})]);
  await page.waitForLoadState('networkidle').catch(() => {});
  R.comprobaciones.push(`${pre} tras emitir: ${page.url()}`);
  await ir(page, `/proformas/ver/${id}/`);
  const ficha = await page.evaluate(() => ({ texto: document.body.innerText, enlace: [...document.querySelectorAll('a')].find(a => /print\/a4/.test(a.getAttribute('href') || ''))?.outerHTML, convertir: !!document.querySelector('[data-accion="facturar"]') }));
  ok(/Ya facturada/.test(ficha.texto) && !!ficha.enlace && !ficha.convertir, `${pre} ${numero}: «Ya facturada» con enlace a la factura y sin «Convertir»`, ficha.enlace);
  await foto(s, page, nombres.facturada);
  // La pestaña vieja todavía muestra «Convertir en factura»: no crea nada y lleva a la cotización.
  await vieja.bringToFront();
  await vieja.locator('[data-accion="facturar"]').scrollIntoViewIfNeeded();
  await vieja.click('[data-accion="facturar"]');
  await vieja.waitForSelector('.swal2-popup', { state: 'visible' });
  const aviso = await vieja.evaluate(() => document.querySelector('.swal2-popup').innerText.replace(/\s+/g, ' '));
  ok(/No se creó otra factura/.test(aviso) && /ya se facturó con la factura/.test(aviso), `${pre} ${numero}: aviso de protección frente a duplicados`, aviso);
  await foto(s, vieja, nombres.duplicado, false);
  await Promise.all([vieja.waitForNavigation({ waitUntil: 'networkidle' }), vieja.click('.swal2-confirm')]);
  ok(vieja.url().endsWith(`/proformas/ver/${id}/`), `${pre} ${numero}: el aviso lleva a la cotización`, vieja.url());
  await vieja.close();
  return { numero };
}

// ---------------------------------------------------------------- escritorio
{
  const s = await sesion(1440, 1000), { page } = s;
  await ir(page, '/proformas/');
  const menu = await page.evaluate(() => [...document.querySelectorAll('.nav-sidebar > .nav-item.menu-open')].map(li => li.innerText.replace(/\n+/g, ' / ')));
  ok(menu.length === 1 && menu[0].startsWith('Comprobantes emitidos / Cotizaciones / Facturas emitidas'), 'menú: «Cotizaciones» es la primera opción de «Comprobantes emitidos»', menu);
  ok(!(await page.evaluate(() => document.querySelector('.nav-sidebar').innerText)).includes('Proformas'), 'menú: ya no hay «Proformas» ni grupo propio');
  await foto(s, page, 'E01-escritorio-menu-y-listado-cotizaciones');
  await ir(page, '/proformas/add/');
  await foto(s, page, 'E02-escritorio-nueva-cotizacion');
  await ir(page, '/proformas/update/3/');
  await page.waitForTimeout(800);
  await foto(s, page, 'E03-escritorio-editar-cotizacion');
  await flujo(s, 2, 'escritorio', { ficha: 'E04-escritorio-ficha-con-convertir-en-factura', borrador: 'E05-escritorio-borrador-de-factura-con-emitir', confirmar: 'E06-escritorio-confirmacion-al-emitir', emitida: 'E07-escritorio-factura-emitida', facturada: 'E08-escritorio-cotizacion-ya-facturada-con-vinculo', duplicado: 'E09-escritorio-aviso-no-se-creo-otra-factura' });
  await ir(page, '/proformas/');
  await page.waitForSelector('a.fp-factura-vinculada', { state: 'attached', timeout: 5000 }).catch(() => {});
  const fila = page.locator('table tbody tr', { hasText: 'PRO-000002' }).first();
  if (!(await page.locator('a.fp-factura-vinculada').first().isVisible().catch(() => false))) await fila.locator('td').first().click();
  const enlace = await page.evaluate(() => { const a = document.querySelector('a.fp-factura-vinculada'); return a && { href: a.getAttribute('href'), texto: a.innerText }; });
  ok(enlace && /print\/a4\/\d+/.test(enlace.href), 'listado: la columna Factura enlaza la factura', enlace);
  await foto(s, page, 'E10-escritorio-listado-con-factura-vinculada');
  for (const [ruta, nombre] of [['/comprobantes/retenciones/', 'E11-escritorio-retenciones-emitidas'], ['/comprobantes/notas-debito/', 'E12-escritorio-notas-de-debito'], ['/comprobantes/guias/', 'E13-escritorio-guias-de-remision'], ['/comprobantes/liquidaciones/', 'E14-escritorio-liquidaciones-de-compra'], ['/pos/sale/admin/', 'E15-escritorio-facturas-emitidas']]) {
    await ir(page, ruta);
    const texto = await page.evaluate(() => document.body.innerText);
    ok(/comprobantes emitidos/i.test(texto) && !/Comprobantes Electrónicos/i.test(texto), `${ruta}: nombra «Comprobantes emitidos»`);
    await foto(s, page, nombre, false);
  }
  await s.context.close();
}
// ---------------------------------------------------------------- móvil
{
  const s = await sesion(390, 844), { page } = s;
  await ir(page, '/proformas/');
  await foto(s, page, 'M01-movil-listado-cotizaciones');
  await page.click('[data-widget="pushmenu"]');
  await page.waitForTimeout(700);
  await foto(s, page, 'M02-movil-menu-comprobantes-emitidos', false);
  await ir(page, '/proformas/add/');
  await foto(s, page, 'M03-movil-nueva-cotizacion');
  await ir(page, '/proformas/update/3/');
  await page.waitForTimeout(800);
  await foto(s, page, 'M04-movil-editar-cotizacion');
  await flujo(s, 5, 'móvil', { ficha: 'M05-movil-ficha-con-convertir-en-factura', borrador: 'M06-movil-borrador-de-factura-con-emitir', emitida: 'M07-movil-factura-emitida', facturada: 'M08-movil-cotizacion-ya-facturada-con-vinculo', duplicado: 'M09-movil-aviso-no-se-creo-otra-factura' });
  await ir(page, '/proformas/');
  await foto(s, page, 'M10-movil-listado-tras-facturar');
  await s.context.close();
}
await browser.close();
fs.writeFileSync(`${dir}/resultado.json`, JSON.stringify(R, null, 1));
console.log(JSON.stringify(R, null, 1));
