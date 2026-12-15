// Complemento de fpa-cotizaciones-capturas.mjs: el borrador de factura en móvil es más alto que una captura legible, así
// que se fotografía por tramos (PRO-000001, convertida y sin emitir). Uso: node fpa-cotizaciones-movil-borrador.mjs <carpeta>
import { chromium } from 'playwright';
import fs from 'node:fs';
const BASE = 'http://127.0.0.1:8795', dir = process.argv[2];
const clave = fs.readFileSync('/root/invoice15/vista-previa-cotizaciones/dueno.txt', 'utf8').split('\n').find(l => /^Contrase/i.test(l)).split(':').slice(1).join(':').trim();
const browser = await chromium.launch({ args: ['--no-sandbox'] });
const page = await (await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, locale: 'es-EC', timezoneId: 'America/Guayaquil', hasTouch: true, isMobile: true })).newPage();
await page.goto(`${BASE}/login/`, { waitUntil: 'networkidle' });
await page.fill('#id_username', 'dueno.demo'); await page.fill('#id_password', clave);
await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('.fpa-btn-primary')]);
if (/empresas/.test(page.url())) await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('button:has-text("DEMOSTRACIÓN S.A.")')]);
await page.goto(`${BASE}/proformas/ver/1/`, { waitUntil: 'networkidle' });
await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('[data-accion="facturar"]')]);
await page.waitForTimeout(1500);
const datos = await page.evaluate(() => ({ url: location.pathname + location.search, aviso: document.querySelector('.fp-proforma-aviso').innerText.split('\n')[0],
  total: [...document.querySelectorAll('tr, .row, div')].filter(e => /^Total a pagar/.test(e.innerText || '')).pop()?.innerText.replace(/\s+/g, ' ') }));
await page.setViewportSize({ width: 390, height: 1500 });
const tramo = async (selector, nombre, bloque = 'start') => { await page.locator(selector).first().evaluate((e, b) => e.scrollIntoView({ block: b }), bloque); await page.evaluate(() => window.scrollBy(0, -70)); await page.waitForTimeout(400); await page.screenshot({ path: `${dir}/${nombre}.png` }); };
await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(300);
await page.screenshot({ path: `${dir}/M06a-movil-borrador-aviso-y-cliente.png` });
await tramo('text=Productos y servicios', 'M06b-movil-borrador-lineas-conservadas');
await page.locator('#fp-sale-submit-label').evaluate(e => e.scrollIntoView({ block: 'end' })); await page.evaluate(() => window.scrollBy(0, 200)); await page.waitForTimeout(400);
await page.screenshot({ path: `${dir}/M06c-movil-borrador-total-y-emitir-factura.png` });
console.log(JSON.stringify(datos));
await browser.close();
