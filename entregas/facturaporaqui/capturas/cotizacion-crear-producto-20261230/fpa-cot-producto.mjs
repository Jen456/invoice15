// Recorrido en navegador de «Crear producto aquí» en la cotización y en la factura, contra la vista previa local con datos
// ficticios (127.0.0.1:8796). No emite facturas. Uso: node fpa-cot-producto.mjs [dir de capturas]
import { chromium } from "playwright";
import fs from "node:fs";
const APP = "http://127.0.0.1:8796";
const P = "/root/invoice15/vista-previa-cot-producto";
const CAP = process.argv[2] || P + "/cap";
fs.mkdirSync(CAP, { recursive: true });
const cred = Object.fromEntries(fs.readFileSync(P + "/dueno.txt", "utf8").split("\n").filter(l => l.includes(":")).map(l => [l.split(":")[0].trim(), l.slice(l.indexOf(":") + 1).trim()]));
const S = (process.argv[3] || Date.now().toString(36).slice(-5)).toUpperCase();   // sufijo de esta corrida
const resultados = []; let fallos = 0;
const ok = (nombre, cond, detalle = "") => { resultados.push(`${cond ? "OK  " : "FALLA"} ${nombre}${detalle ? " — " + detalle : ""}`); if (!cond) fallos += 1; };
const nav = await chromium.launch({ args: ["--no-sandbox"] });

async function sesion(viewport, escala = 1) {
  const ctx = await nav.newContext({ viewport, deviceScaleFactor: escala, locale: "es-EC" });
  const page = await ctx.newPage();
  const errores = [];
  page.on("pageerror", e => errores.push("pageerror: " + e.message));
  page.on("console", m => { if (m.type() === "error") errores.push("console: " + m.text().slice(0, 200)); });
  await page.goto(APP + "/login/", { waitUntil: "networkidle" });
  await page.fill("#id_username", cred["Usuario"]); await page.fill("#id_password", cred["Contraseña"]);
  await Promise.all([page.waitForNavigation({ waitUntil: "networkidle" }), page.click(".fpa-btn-primary")]);
  if (page.url().includes("/empresas/")) {
    const b = page.locator("form[action='/empresas/cambiar/'] button").first();
    await Promise.all([page.waitForNavigation({ waitUntil: "networkidle" }), b.click()]);
  }
  return { ctx, page, errores };
}

// Abre el diálogo, lo llena y lo envía. Devuelve el texto del botón de guardar antes de enviar.
async function crear(page, { codigo, nombre, precio, inventariado = false, esperaCierre = true }) {
  await page.click(".fp-open-product");
  await page.waitForSelector("#fp-product-form:not([hidden])", { timeout: 15000 });
  const f = page.locator("#fp-product-form");
  if (nombre !== undefined) await f.locator("[name=name]").fill(nombre);
  await f.locator("[name=code]").fill(codigo);
  const cat = f.locator("[name=category]");
  const valor = await cat.locator("option").evaluateAll(os => (os.find(o => o.value) || {}).value);
  await cat.selectOption(valor);
  await f.locator("[name=precio_con_iva]").fill(precio);
  const inv = f.locator("[name=inventoried]");
  if ((await inv.isChecked()) !== inventariado) await inv.click();
  const boton = (await page.textContent("#fp-product-save")).trim();
  await page.click("#fp-product-save");
  if (esperaCierre) await page.waitForFunction(() => !document.getElementById("fp-product-dialog").open, null, { timeout: 20000 });
  return boton;
}

// ───────────── Cotización (escritorio) ─────────────
{
  const { ctx, page, errores } = await sesion({ width: 1366, height: 900 }, 2);
  await page.goto(APP + "/proformas/add/", { waitUntil: "networkidle" });
  ok("cotización: botón «Crear producto aquí»", await page.locator(".fp-open-product").isVisible());
  await page.click("label[for=fp-tipo-prospecto]");
  await page.fill("#fp-cliente-nombre", "PROSPECTO FICTICIO S.A.");
  // Búsqueda sin resultados → ayuda bajo el buscador.
  await page.locator("#fp-buscar-producto").pressSequentially(("Soporte remoto ficticio " + S), { delay: 15 });
  await page.waitForSelector("#fp-proforma-sin-resultados:not([hidden])", { timeout: 8000 }).catch(() => {});
  ok("cotización: ayuda «no encontramos productos»", await page.locator("#fp-proforma-sin-resultados").isVisible(),
    (await page.textContent("#fp-proforma-sin-resultados")).trim().slice(0, 120));
  await page.screenshot({ path: CAP + "/01-cotizacion-sin-resultados.png" });
  // Diálogo: el nombre llega con lo buscado y el botón nombra la cotización.
  await page.click(".fp-open-product");
  await page.waitForSelector("#fp-product-form:not([hidden])", { timeout: 15000 });
  ok("cotización: el nombre trae lo buscado", (await page.inputValue("#fp-product-form [name=name]")) === ("Soporte remoto ficticio " + S));
  ok("cotización: encabezado del diálogo", (await page.textContent("#fp-product-dialog .fp-eyebrow")).trim() === "SIN SALIR DE TU COTIZACIÓN");
  await page.screenshot({ path: CAP + "/02-cotizacion-dialogo.png" });
  await page.click("#fp-product-dialog .fp-product-footer .fp-product-close");
  let boton = await crear(page, { codigo: ("COT-NAV-01-" + S), precio: "23.00" });
  ok("cotización: botón «Guardar y añadir a la cotización»", boton === "Guardar y añadir a la cotización", boton);
  let estado = (await page.textContent("#fp-product-status")).trim();
  ok("cotización: aviso de producto añadido", estado.startsWith("Producto creado y añadido: ") && estado.endsWith("antes de guardar."), estado);
  let filas = await page.locator("#tblLineas tbody tr").count();
  ok("cotización: la línea quedó en la tabla", filas === 1 && (await page.textContent("#tblLineas tbody tr td.fp-col-codigo")).trim() === ("COT-NAV-01-" + S), "filas=" + filas);
  ok("cotización: precio con IVA de la línea", (await page.inputValue("#tblLineas tbody tr [name=precio_con_iva]")) === "23.00");
  ok("cotización: el buscador quedó limpio", (await page.inputValue("#fp-buscar-producto")) === "");
  ok("cotización: la ayuda «no encontramos» se retira al añadir", !(await page.locator("#fp-proforma-sin-resultados").isVisible()));
  await page.screenshot({ path: CAP + "/03-cotizacion-producto-anadido.png" });
  // Inventariado: nace sin existencias y en la cotización se añade igual.
  await page.click(".fp-open-product");
  await page.waitForSelector("#fp-product-form:not([hidden])", { timeout: 15000 });
  await page.locator("#fp-product-form [name=inventoried]").check();
  ok("cotización: nota de inventario", (await page.locator("#fp-product-stock-note").isVisible()) && (await page.textContent("#fp-product-stock-note")).includes("Se añade igual a tu cotización"));
  ok("cotización: con inventario el botón sigue añadiendo", (await page.textContent("#fp-product-save")).trim() === "Guardar y añadir a la cotización");
  await page.click("#fp-product-dialog .fp-product-footer .fp-product-close");
  await crear(page, { codigo: ("COT-NAV-02-" + S), nombre: ("Equipo ficticio con inventario " + S), precio: "115.00", inventariado: true });
  filas = await page.locator("#tblLineas tbody tr").count();
  ok("cotización: el inventariado sin existencias se añade", filas === 2, "filas=" + filas);
  ok("cotización: la línea informa el stock", (await page.locator("#tblLineas tbody tr").nth(1).locator(".fp-desc-tarifa").textContent()).includes("stock 0"));
  // Código repetido: el diálogo lo dice y no crea otro.
  await crear(page, { codigo: ("COT-NAV-01-" + S), nombre: ("Otro nombre ficticio " + S), precio: "5.00", esperaCierre: false });
  await page.waitForSelector("#fp-product-error:not([hidden])", { timeout: 15000 });
  ok("cotización: código repetido avisa en el campo", (await page.locator("#fp-product-form .fp-field-error").textContent()).includes("Este código ya existe"));
  ok("cotización: el diálogo sigue abierto con el error", await page.evaluate(() => document.getElementById("fp-product-dialog").open));
  await page.click("#fp-product-dialog .fp-product-footer .fp-product-close");
  ok("cotización: tras el error siguen 2 líneas", (await page.locator("#tblLineas tbody tr").count()) === 2);
  // Guardar la cotización con los productos recién creados.
  await page.click("#frmForm button[type=submit]");
  await page.waitForURL(/\/proformas\/ver\/\d+\/$/, { timeout: 20000 });
  const id = page.url().match(/ver\/(\d+)\//)[1];
  const ficha = await page.textContent("body");
  ok("cotización: se guardó con los dos productos", ficha.includes(("COT-NAV-01-" + S)) && ficha.includes(("COT-NAV-02-" + S)), page.url().replace(APP, ""));
  // Al editar también se puede crear.
  await page.goto(APP + `/proformas/update/${id}/`, { waitUntil: "networkidle" });
  await crear(page, { codigo: ("COT-NAV-03-" + S), nombre: ("Instalación ficticia " + S), precio: "40.25" });
  ok("cotización (editar): tercera línea añadida", (await page.locator("#tblLineas tbody tr").count()) === 3);
  // Pestaña armada para otra empresa: el servidor rechaza y el diálogo lo explica.
  await page.evaluate(() => { document.querySelector('meta[name="fpa-empresa"]').content = "999999"; });
  await page.click(".fp-open-product");
  await page.waitForSelector("#fp-product-error:not([hidden])", { timeout: 15000 });
  const rechazo = (await page.textContent("#fp-product-error")).trim();
  ok("cotización: otra empresa en la pestaña → no crea", rechazo.includes("La empresa activa cambió") && rechazo.endsWith("No se ha creado ningún producto."), rechazo.slice(0, 140));
  ok("cotización: sin errores de consola", errores.filter(e => !e.includes("409")).length === 0, errores.join(" | ").slice(0, 300));
  await ctx.close();
}

// ───────────── Cotización (teléfono) ─────────────
{
  const { ctx, page, errores } = await sesion({ width: 390, height: 844 }, 2);
  await page.goto(APP + "/proformas/add/", { waitUntil: "networkidle" });
  await page.locator(".fp-open-product").scrollIntoViewIfNeeded();
  const caja = await page.locator(".fp-open-product").boundingBox();
  ok("teléfono: el botón cabe en la pantalla", caja && caja.x >= 0 && caja.x + caja.width <= 390 && caja.height >= 44, JSON.stringify(caja));
  ok("teléfono: sin desplazamiento horizontal", await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1));
  await page.screenshot({ path: CAP + "/04-telefono-cotizacion.png" });
  await page.click(".fp-open-product");
  await page.waitForSelector("#fp-product-form:not([hidden])", { timeout: 15000 });
  await page.screenshot({ path: CAP + "/05-telefono-dialogo.png" });
  await page.click("#fp-product-dialog .fp-product-footer .fp-product-close");
  await crear(page, { codigo: ("COT-TEL-01-" + S), nombre: ("Servicio ficticio en teléfono " + S), precio: "9.99" });
  ok("teléfono: producto creado y añadido", (await page.locator("#tblLineas tbody tr").count()) === 1);
  ok("teléfono: sin errores de consola", errores.length === 0, errores.join(" | ").slice(0, 300));
  await ctx.close();
}

// ───────────── Factura (no cambia de comportamiento; no se emite) ─────────────
{
  const { ctx, page, errores } = await sesion({ width: 1366, height: 900 }, 1);
  await page.goto(APP + "/pos/sale/admin/add/", { waitUntil: "networkidle" });
  ok("factura: botón «Crear producto aquí»", await page.locator(".fp-open-product").isVisible());
  await page.locator("[name=search_product]").pressSequentially(("Servicio ficticio de factura " + S), { delay: 15 });
  await page.waitForSelector("#fp-sale-no-results:not([hidden])", { timeout: 8000 }).catch(() => {});
  ok("factura: ayuda «no encontramos productos»", await page.locator("#fp-sale-no-results").isVisible());
  await page.click(".fp-open-product");
  await page.waitForSelector("#fp-product-form:not([hidden])", { timeout: 15000 });
  ok("factura: encabezado del diálogo", (await page.textContent("#fp-product-dialog .fp-eyebrow")).trim() === "SIN SALIR DE TU FACTURA");
  ok("factura: el nombre trae lo buscado", (await page.inputValue("#fp-product-form [name=name]")) === ("Servicio ficticio de factura " + S));
  await page.click("#fp-product-dialog .fp-product-footer .fp-product-close");
  let boton = await crear(page, { codigo: ("FAC-NAV-01-" + S), precio: "11.50" });
  ok("factura: botón «Guardar y añadir a la factura»", boton === "Guardar y añadir a la factura", boton);
  let estado = (await page.textContent("#fp-product-status")).trim();
  ok("factura: aviso de producto añadido", estado === `Producto creado y añadido: Servicio ficticio de factura ${S}. Revisa la cantidad y la tarifa antes de emitir.`, estado);
  ok("factura: la línea quedó en la tabla", (await page.textContent("#tblProducts tbody")).includes(("FAC-NAV-01-" + S)));
  ok("factura: la ayuda «no encontramos» se retira al añadir", !(await page.locator("#fp-sale-no-results").isVisible()));
  await page.screenshot({ path: CAP + "/06-factura-producto-anadido.png" });
  // Inventariado: en la factura NO se añade (sin existencias).
  await page.click(".fp-open-product");
  await page.waitForSelector("#fp-product-form:not([hidden])", { timeout: 15000 });
  await page.locator("#fp-product-form [name=inventoried]").check();
  ok("factura: con inventario el botón es «Guardar producto»", (await page.textContent("#fp-product-save")).trim() === "Guardar producto");
  ok("factura: nota de inventario de siempre", (await page.textContent("#fp-product-stock-note")).trim() === "Si controlas inventario, el producto se crea sin existencias. Registra su entrada antes de venderlo.");
  await page.click("#fp-product-dialog .fp-product-footer .fp-product-close");
  await crear(page, { codigo: ("FAC-NAV-02-" + S), nombre: ("Equipo ficticio de factura " + S), precio: "50.00", inventariado: true });
  estado = (await page.textContent("#fp-product-status")).trim();
  ok("factura: el inventariado sin existencias no se añade", estado.includes("No se añadió porque no tiene existencias") && estado.endsWith("Los datos de esta factura se conservan.") && !(await page.textContent("#tblProducts tbody")).includes(("FAC-NAV-02-" + S)), estado);
  ok("factura: sin errores de consola", errores.length === 0, errores.join(" | ").slice(0, 300));
  await ctx.close();
}

await nav.close();
console.log(resultados.join("\n"));
console.log(`\n${resultados.length - fallos} de ${resultados.length} comprobaciones correctas`);
process.exit(fallos ? 1 : 0);
