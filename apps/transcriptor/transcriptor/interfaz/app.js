// Transcriptor: interfaz en el navegador. Habla solo con el programa local.
"use strict";

const TOKEN = document.querySelector('meta[name="token"]').content;
const COLORES = ["#1E5A66", "#B4532A", "#5E7A1F", "#8E3B7A", "#2E6DB4", "#A3781B", "#2F8A74", "#B03A48",
                 "#5856D6", "#6E6E73"];
const $ = (selector) => document.querySelector(selector);

const estado = {
  subidas: [],         // subidas en curso: {nombre, porcentaje, error}
  vista: null,         // transcripción abierta
  inicios: [],         // inicio (s) de cada palabra, por su índice global
  iniciosTurno: [],    // inicio (s) de cada intervención
  palabraActual: null, // <span> de la palabra que suena
  turnoActual: -1,
  propuesta: null,     // última revisión con IA de la transcripción abierta
  revisando: new Set(), // transcripciones que Claude está leyendo ahora
  filtro: new Set(),   // hablantes que se muestran (vacío = todos)
  coincidencias: [],   // [primera, última] palabra de cada resultado de la búsqueda
  coincidencia: -1,
  sondeo: null,
};
let ultimoEstado = { trabajos: [] };

// --- Utilidades ---------------------------------------------------------------------

async function api(ruta, { metodo = "GET", datos } = {}) {
  const respuesta = await fetch("/api/" + ruta, {
    method: metodo,
    headers: { "X-Token": TOKEN, "Content-Type": "application/json" },
    body: datos === undefined ? undefined : JSON.stringify(datos),
  });
  const cuerpo = await respuesta.json().catch(() => ({}));
  if (!respuesta.ok) throw new Error(cuerpo.error || `Error ${respuesta.status}`);
  return cuerpo;
}

function escapar(texto) {
  return String(texto).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function reloj(segundos) {
  const total = Math.max(0, Math.floor(segundos || 0));
  const h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60), s = total % 60;
  return [h, m, s].map((n) => String(n).padStart(2, "0")).join(":");
}

const minutos = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
const color = (n) => (n == null ? "#AEAEB2" : COLORES[(n - 1) % COLORES.length]);
const enEditor = () => !$("#editor").hidden;

let temporizadorMensaje;
function avisar(texto, esError = false) {
  const caja = $("#mensaje");
  caja.textContent = texto;
  caja.classList.toggle("mensaje--error", esError);
  caja.hidden = false;
  clearTimeout(temporizadorMensaje);
  temporizadorMensaje = setTimeout(() => { caja.hidden = true; }, esError ? 9000 : 3500);
}

// --- Claves ------------------------------------------------------------------------------

function abrirClaves(mensaje = "") {
  $("#error-claves").textContent = mensaje;
  $("#clave-deepgram").value = "";
  $("#clave-anthropic").value = "";
  $("#estado-deepgram").textContent = ultimoEstado.clave ? "✓ guardada" : "";
  $("#estado-anthropic").textContent = ultimoEstado.clave_ia ? "✓ guardada" : "";
  $("#dialogo-claves").showModal();
}

$("#boton-claves").addEventListener("click", () => abrirClaves());
$("#poner-clave").addEventListener("click", () => abrirClaves());
$("#cancelar-claves").addEventListener("click", () => $("#dialogo-claves").close());
$("#form-claves").addEventListener("submit", async (evento) => {
  evento.preventDefault();
  const claves = [["deepgram", $("#clave-deepgram").value.trim()], ["anthropic", $("#clave-anthropic").value.trim()]];
  try {
    for (const [servicio, clave] of claves) {
      if (clave) await api("clave", { metodo: "POST", datos: { servicio, clave } });
    }
    $("#dialogo-claves").close();
    if (claves.some(([, c]) => c)) avisar("Guardado en este ordenador.");
    refrescar();
  } catch (error) {
    $("#error-claves").textContent = error.message;
  }
});

// --- Opciones y subida -------------------------------------------------------------------

function opciones() {
  const motor = $("#motor").value;
  return {
    terminos: $("#terminos").value,
    motor: motor === "local" ? "local" : "deepgram",
    servidor: motor === "deepgram-us" ? "us" : "eu",
    permitir_mejora: !$("#excluir").checked,
    realzar: $("#realzar").checked,
    hablantes: $("#hablantes").value,
    revision: $("#revision").value,
    carpeta: ultimoEstado.destino === ultimoEstado.carpeta ? "" : ultimoEstado.destino,
  };
}

$("#motor").addEventListener("change", () => {
  const local = $("#motor").value === "local";
  $("#campo-hablantes").hidden = !local;
  $("#casilla-mejora").hidden = local;
  explicarRevision();
  refrescar();
});

// Revisión con IA automática: se elige antes y se recuerda para la próxima vez.
function explicarRevision() {
  const textos = {
    no: "Claude pone nombre a cada voz y corrige frases atribuidas a otra persona. También puedes pedirla después.",
    proponer: "Pone los nombres; los cambios de frases esperan a que los aceptes.",
    aplicar: "Pone los nombres y cambia las frases sin preguntarte. Quedan anotados para que los compruebes.",
  };
  const modo = $("#revision").value;
  let envio = "";
  if (modo !== "no") {
    envio = $("#motor").value === "local"
      ? " Atención: el sonido no sale de este ordenador, pero el texto sí se envía a Anthropic, que no ofrece tratarlo solo en la Unión Europea."
      : " Se envía el texto a Anthropic, que no ofrece tratarlo solo en la Unión Europea: valora antes el secreto profesional.";
  }
  $("#nota-revision").textContent = textos[modo] + envio;
}
const faltaClaveIa = () => $("#revision").value !== "no" && !ultimoEstado.clave_ia;
$("#revision").addEventListener("change", async () => {
  explicarRevision();
  if (faltaClaveIa()) abrirClaves("Para la revisión con IA hace falta la clave de Anthropic.");
  try { await api("ajustes", { metodo: "POST", datos: { revision: $("#revision").value } }); }
  catch (error) { avisar(error.message, true); }
});

// Carpeta de destino: la ventana la abre el programa, porque el navegador no puede dar una ruta.
async function cambiarDestino(datos) {
  const { destino } = await api("destino", { metodo: "POST", datos });
  if (destino !== null) { ultimoEstado.destino = destino; pintarDestino(); }
  return destino;
}
function pintarDestino() {
  const propio = ultimoEstado.destino !== ultimoEstado.carpeta;
  $("#destino").textContent = `${ultimoEstado.destino} · una carpeta por grabación, con su sonido y sus documentos`;
  $("#destino-habitual").hidden = !propio;
}
$("#destino-elegir").addEventListener("click", async (e) => {
  const boton = e.currentTarget;
  boton.disabled = true;
  boton.textContent = "Elige en la ventana…";
  try {
    await cambiarDestino({ ventana: true });
  } catch (error) {
    // Sin ventana (o si la carpeta no vale) se puede escribir la ruta.
    $("#destino-ruta").value = "";
    $("#error-destino").textContent = error.message;
    $("#dialogo-destino").showModal();
  }
  boton.disabled = false;
  boton.textContent = "Elegir carpeta…";
});
$("#destino-habitual").addEventListener("click", () => cambiarDestino({ carpeta: "" }).catch((e) => avisar(e.message, true)));
$("#cancelar-destino").addEventListener("click", () => $("#dialogo-destino").close());
$("#form-destino").addEventListener("submit", async (evento) => {
  evento.preventDefault();
  if (!$("#destino-ruta").value.trim()) { $("#error-destino").textContent = "Escribe la ruta de la carpeta."; return; }
  try {
    await cambiarDestino({ carpeta: $("#destino-ruta").value });
    $("#dialogo-destino").close();
  } catch (error) {
    $("#error-destino").textContent = error.message;
  }
});

const zona = $("#zona");
["dragenter", "dragover"].forEach((tipo) => zona.addEventListener(tipo, (e) => {
  e.preventDefault();
  zona.classList.add("zona--encima");
}));
["dragleave", "drop"].forEach((tipo) => zona.addEventListener(tipo, () => zona.classList.remove("zona--encima")));
zona.addEventListener("drop", (e) => { e.preventDefault(); subirVarios(e.dataTransfer.files); });
// Soltar fuera de la zona no debe abrir el vídeo en el navegador.
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => e.preventDefault());
$("#archivos").addEventListener("change", (e) => { subirVarios(e.target.files); e.target.value = ""; });
zona.addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("#archivos").click(); }
});

let colaSubidas = Promise.resolve();
function subirVarios(archivos) {
  if (faltaClaveIa()) { // mejor ahora que descubrirlo al volver, con la transcripción sin revisar
    abrirClaves("Has pedido la revisión con IA: falta la clave de Anthropic. Guárdala y vuelve a soltar los vídeos, o elige «No».");
    return;
  }
  const elegidas = opciones();
  for (const archivo of archivos) {
    const subida = { nombre: archivo.name, porcentaje: 0, error: "" };
    estado.subidas.push(subida);
    // De una en una: el ordenador no gana nada subiendo dos a la vez.
    colaSubidas = colaSubidas.then(() => subir(archivo, subida, elegidas));
  }
  pintarLista();
}

function subir(archivo, subida, elegidas) {
  return new Promise((resolver) => {
    const peticion = new XMLHttpRequest();
    const consulta = new URLSearchParams({ nombre: archivo.name, opciones: JSON.stringify(elegidas) });
    peticion.open("POST", "/api/subir?" + consulta);
    peticion.setRequestHeader("X-Token", TOKEN);
    peticion.upload.onprogress = (e) => {
      if (e.lengthComputable) { subida.porcentaje = Math.round((e.loaded / e.total) * 100); pintarLista(); }
    };
    peticion.onload = () => {
      if (peticion.status >= 400) {
        let texto = "No se ha podido subir.";
        try { texto = JSON.parse(peticion.responseText).error || texto; } catch (_) { /* respuesta no JSON */ }
        subida.error = texto;
      } else {
        estado.subidas = estado.subidas.filter((s) => s !== subida);
      }
      refrescar();
      resolver();
    };
    peticion.onerror = () => { subida.error = "Se ha cortado la conexión con el programa."; pintarLista(); resolver(); };
    peticion.send(archivo);
  });
}

// --- Lista de transcripciones ------------------------------------------------------------

let ajustesPuestos = false;
async function refrescar() {
  try {
    ultimoEstado = await api("estado");
  } catch (error) {
    avisar("No hay conexión con el programa. ¿Has cerrado su ventana?", true);
    return;
  }
  $("#aviso-clave").hidden = ultimoEstado.clave || $("#motor").value === "local";
  $("#carpeta").textContent = "Carpeta habitual: " + ultimoEstado.carpeta;
  if (!ajustesPuestos) { $("#revision").value = ultimoEstado.revision; ajustesPuestos = true; }
  explicarRevision();
  pintarDestino();
  pintarLista();
  const activos = estado.subidas.length || ultimoEstado.trabajos.some((t) => !["lista", "error"].includes(t.estado));
  clearTimeout(estado.sondeo);
  if (activos && !enEditor()) estado.sondeo = setTimeout(refrescar, 1500);
}

function textoEstado(t) {
  const tiempo = ` · ${minutos(t.segundos)}`;
  switch (t.estado) {
    case "subiendo": return `<span class="girando">Recibiendo el archivo…</span>`;
    case "en cola": return "En espera";
    case "extrayendo": return `<span class="girando">Extrayendo el sonido…</span>${tiempo}`;
    case "transcribiendo": return `<span class="girando">${escapar(t.mensaje || "Transcribiendo…")}</span>${tiempo}`;
    case "revisando": return `<span class="girando">${escapar(t.mensaje)}</span>${tiempo}`;
    default: return "";
  }
}

function pintarLista() {
  const filas = [];
  for (const s of estado.subidas) {
    filas.push(`<li><span class="lista__nombre">${escapar(s.nombre)}</span>` + (s.error
      ? `<span class="lista__estado lista__estado--error">${escapar(s.error)}</span>`
      : `<span class="lista__estado">${s.porcentaje ? `Subiendo ${s.porcentaje} %` : "Esperando para subir"}</span>
         <span class="progreso"><span style="width:${s.porcentaje}%"></span></span>`) + "</li>");
  }
  for (const t of ultimoEstado.trabajos) {
    let derecha;
    const eliminar = `<button type="button" class="boton-texto boton-texto--peligro" data-eliminar="${escapar(t.id)}"
      aria-label="${t.ausente ? "Quitar de la lista" : "Eliminar"} ${escapar(t.nombre)}">${t.ausente ? "Quitar de la lista" : "Eliminar"}</button>`;
    if (t.estado === "lista") {
      const nota = t.nota ? `<span class="lista__estado${t.nota_error ? " lista__estado--error" : ""}">${escapar(t.nota)}</span>` : "";
      derecha = `${nota}${eliminar}<button type="button" class="boton boton--peque" data-abrir="${escapar(t.id)}">Abrir</button>`;
    } else if (t.estado === "error") {
      derecha = `<span class="lista__estado lista__estado--error">${escapar(t.mensaje)}</span>
                 ${t.reintentable ? `<button type="button" class="boton-texto" data-reintentar="${escapar(t.id)}">Reintentar</button>` : ""}${eliminar}`;
    } else {
      derecha = `<span class="lista__estado">${textoEstado(t)}</span>`;
    }
    const donde = t.carpeta && !t.ausente ? `<small title="${escapar(t.carpeta)}">${escapar(t.carpeta)}</small>` : "";
    filas.push(`<li><span class="lista__nombre">${escapar(t.nombre)}${donde}</span>${derecha}</li>`);
  }
  $("#lista").innerHTML = filas.join("") ||
    `<li class="lista__vacia">Aún no hay ninguna. Arrastra un vídeo al recuadro de arriba.</li>`;
}

$("#lista").addEventListener("click", async (e) => {
  const abrir = e.target.closest("[data-abrir]");
  const reintentar = e.target.closest("[data-reintentar]");
  const eliminar = e.target.closest("[data-eliminar]");
  if (eliminar) preguntarEliminar(eliminar.dataset.eliminar);
  if (abrir) abrirEditor(abrir.dataset.abrir);
  if (reintentar) {
    try { await api("reintentar/" + encodeURIComponent(reintentar.dataset.reintentar), { metodo: "POST" }); }
    catch (error) { avisar(error.message, true); }
    refrescar();
  }
});

let porEliminar = null;
function preguntarEliminar(id) {
  const trabajo = ultimoEstado.trabajos.find((t) => t.id === id);
  if (trabajo?.ausente) { quitarAusente(id); return; }
  porEliminar = id;
  $("#eliminar-nombre").textContent = `«${trabajo?.nombre || id}»`;
  $("#dialogo-eliminar").returnValue = "";
  $("#dialogo-eliminar").showModal();
  $("#cancelar-eliminar").focus();
}
async function quitarAusente(id) {
  try {
    const { carpeta } = await api("eliminar/" + encodeURIComponent(id), { metodo: "POST" });
    avisar(`Quitada de la lista. Sus archivos no se han borrado: siguen en ${carpeta} si esa carpeta existe.`);
  } catch (error) {
    avisar(error.message, true);
  }
  refrescar();
}
$("#cancelar-eliminar").addEventListener("click", () => $("#dialogo-eliminar").close());
$("#dialogo-eliminar").addEventListener("close", async () => {
  if ($("#dialogo-eliminar").returnValue !== "si") return;
  try {
    const r = await api("eliminar/" + encodeURIComponent(porEliminar), { metodo: "POST" });
    avisar(r.quedan ? `Eliminada. En ${r.carpeta} quedan archivos que no son del Transcriptor.` : "Eliminada.");
  } catch (error) {
    avisar(error.message, true);
  }
  refrescar();
});

// --- Editor ------------------------------------------------------------------------------

// Si has cambiado de transcripción mientras llegaba una respuesta, esa respuesta ya no es de aquí.
const sigueAbierta = (id) => estado.vista?.id === id;

async function abrirEditor(id) {
  try {
    estado.vista = await api("transcripcion/" + encodeURIComponent(id));
  } catch (error) {
    avisar(error.message, true);
    return;
  }
  estado.filtro = new Set();
  estado.propuesta = null;
  olvidarPreguntas();
  $("#word").textContent = "Descargar Word";
  $("#buscar").value = "";
  $("#solo-coincidencias").checked = false;
  $("#inicio").hidden = true;
  $("#cabecera").hidden = true;
  $("#editor").hidden = false;
  $("#reproductor").hidden = !estado.vista.audio;
  document.body.classList.toggle("con-reproductor", Boolean(estado.vista.audio));
  document.body.style.paddingBottom = estado.vista.audio ? "72px" : "";
  if (estado.vista.audio) audio.src = `/api/audio/${encodeURIComponent(id)}?t=${encodeURIComponent(TOKEN)}`;
  pintarEditor();
  window.scrollTo(0, 0);
  cargarPropuesta();
}

$("#volver").addEventListener("click", () => {
  audio.pause();
  audio.removeAttribute("src"); // suelta el archivo: Windows no deja borrar uno que se está leyendo
  audio.load();
  cerrarPanel();
  olvidarPreguntas();
  $("#editor").hidden = true;
  $("#reproductor").hidden = true;
  $("#cabecera").hidden = false;
  $("#inicio").hidden = false;
  document.body.style.paddingBottom = "";
  document.body.classList.remove("con-reproductor");
  estado.vista = null;
  refrescar();
});

function opcionesHablante(actual) {
  const lista = estado.vista.hablantes.map((h) =>
    `<option value="${h.n}"${h.n === actual ? " selected" : ""}>${escapar(h.nombre)}</option>`);
  if (actual == null) lista.unshift(`<option value="" selected disabled>Sin identificar</option>`);
  lista.push(`<option value="nuevo">Otra persona…</option>`);
  return lista.join("");
}

function pintarEditor() {
  pintarHablantes();
  pintarTexto();
}

// Si los botones de arriba ocupan dos líneas, el buscador se queda debajo y no tapado.
new ResizeObserver(([barra]) => {
  document.documentElement.style.setProperty("--alto-barra", `${barra.target.offsetHeight}px`);
}).observe($(".barra-herr"));

// --- Buscador y filtro por persona ---------------------------------------------------------

const normalizar = (t) => t.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");

function pintarChips() {
  const v = estado.vista;
  const turnos = {};
  v.intervenciones.forEach((it) => { turnos[it.h] = (turnos[it.h] || 0) + 1; });
  for (const n of [...estado.filtro]) if (!v.hablantes.some((h) => h.n === n)) estado.filtro.delete(n);
  $("#chips").innerHTML = v.hablantes.map((h) => `
    <button type="button" class="chip" data-filtro="${h.n}" style="--color:${color(h.n)}"
            aria-pressed="${estado.filtro.has(h.n)}" title="Mostrar solo lo que dice ${escapar(h.nombre)}">
      <span class="punto"></span>${escapar(h.nombre)} <small>${turnos[h.n] || 0}</small>
    </button>`).join("");
}

$("#chips").addEventListener("click", (e) => {
  const chip = e.target.closest("[data-filtro]");
  if (!chip) return;
  const n = Number(chip.dataset.filtro);
  if (estado.filtro.has(n)) estado.filtro.delete(n); else estado.filtro.add(n);
  chip.setAttribute("aria-pressed", String(estado.filtro.has(n)));
  aplicarFiltros();
  $("#word").textContent = estado.filtro.size ? "Descargar Word filtrado" : "Descargar Word";
});

function aplicarFiltros() {
  const v = estado.vista;
  // 1. Buscar (sin distinguir acentos ni mayúsculas; la última palabra vale como inicio de palabra).
  document.querySelectorAll(".coincide, .coincide-actual").forEach((x) => x.classList.remove("coincide", "coincide-actual"));
  const terminos = $("#buscar").value.split(/\s+/).map(normalizar).filter(Boolean);
  const porTurno = new Map();
  estado.coincidencias = [];
  if (terminos.length) {
    v.intervenciones.forEach((it, k) => {
      if (estado.filtro.size && !estado.filtro.has(it.h)) return;
      const palabras = it.palabras.map((p, j) => [normalizar(p[0]), it.desde + j]).filter(([t]) => t);
      for (let j = 0; j + terminos.length <= palabras.length; j++) {
        const encaja = terminos.every((t, x) =>
          x === terminos.length - 1 ? palabras[j + x][0].startsWith(t) : palabras[j + x][0] === t);
        if (encaja) {
          estado.coincidencias.push([palabras[j][1], palabras[j + terminos.length - 1][1]]);
          porTurno.set(k, true);
        }
      }
    });
  }
  // 2. Mostrar u ocultar párrafos.
  const solo = terminos.length && $("#solo-coincidencias").checked;
  let visibles = 0;
  document.querySelectorAll(".turno").forEach((art) => {
    const k = Number(art.dataset.k);
    const it = v.intervenciones[k];
    const ver = (!estado.filtro.size || estado.filtro.has(it.h)) && (!solo || porTurno.has(k));
    art.hidden = !ver;
    if (ver) visibles++;
  });
  for (const [a, b] of estado.coincidencias) {
    for (let i = a; i <= b; i++) document.querySelector(`span[data-i="${i}"]`)?.classList.add("coincide");
  }
  $("#campo-solo").hidden = !terminos.length;
  const n = estado.coincidencias.length;
  $("#contador").textContent = terminos.length ? (n ? `${n} resultado${n === 1 ? "" : "s"}` : "Sin resultados") : "";
  $("#anterior").disabled = $("#siguiente").disabled = !n;
  estado.coincidencia = -1;
  const aviso = $("#sin-resultados");
  aviso.hidden = visibles > 0;
  aviso.textContent = "Ningún párrafo cumple el filtro.";
}

function irACoincidencia(paso) {
  const n = estado.coincidencias.length;
  if (!n) return;
  document.querySelectorAll(".coincide-actual").forEach((x) => x.classList.remove("coincide-actual"));
  estado.coincidencia = (estado.coincidencia + paso + n) % n;
  const [a, b] = estado.coincidencias[estado.coincidencia];
  for (let i = a; i <= b; i++) document.querySelector(`span[data-i="${i}"]`)?.classList.add("coincide-actual");
  document.querySelector(`span[data-i="${a}"]`)?.scrollIntoView({ block: "center" });
  $("#contador").textContent = `${estado.coincidencia + 1} de ${n}`;
}

let esperaBusqueda;
$("#buscar").addEventListener("input", () => {
  clearTimeout(esperaBusqueda);
  esperaBusqueda = setTimeout(aplicarFiltros, 120);
});
$("#buscar").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); aplicarFiltros(); irACoincidencia(e.shiftKey ? -1 : 1); }
  if (e.key === "Escape") { $("#buscar").value = ""; aplicarFiltros(); }
});
$("#siguiente").addEventListener("click", () => irACoincidencia(1));
$("#anterior").addEventListener("click", () => irACoincidencia(-1));
$("#solo-coincidencias").addEventListener("change", aplicarFiltros);

function pintarHablantes() {
  const v = estado.vista;
  const primera = {};
  v.intervenciones.forEach((it) => { if (!(it.h in primera)) primera[it.h] = it.inicio; });
  $("#hablantes-lista").innerHTML = v.hablantes.map((h) => `
    <li style="--color:${color(h.n)}">
      <span class="punto"></span>
      <input type="text" value="${h.propio ? escapar(h.nombre) : ""}" placeholder="Hablante ${h.n}"
             data-nombre="${h.n}" aria-label="Nombre del hablante ${h.n}" maxlength="80">
      <button type="button" class="hora" data-desde="${primera[h.n] ?? 0}" title="Oír su primera intervención">▶</button>
      <small>${h.palabras} pal.</small>
    </li>`).join("");
}

const corregida = (p) => p.length > 3;           // la cuarta casilla es lo que había puesto el sistema
const original = (p) => (corregida(p) ? p[3] : p[0]);
const unirPalabras = (lista) => lista.filter(Boolean).join(" ");

// Las palabras de una intervención, con cada pasaje corregido marcado y lo que puso el sistema en su aviso.
function pintarPalabras(it) {
  const trozos = [];
  for (let j = 0; j < it.palabras.length; j++) {
    if (!corregida(it.palabras[j])) {
      const [texto, dudosa] = it.palabras[j];
      if (texto) trozos.push(`<span data-i="${it.desde + j}"${dudosa ? ' class="duda"' : ""}>${escapar(texto)}</span>`);
      continue;
    }
    const inicio = j;
    while (j + 1 < it.palabras.length && corregida(it.palabras[j + 1])) j++;
    const pasaje = it.palabras.slice(inicio, j + 1);
    const antes = unirPalabras(pasaje.map((p) => p[3]));
    if (!unirPalabras(pasaje.map((p) => p[0]))) {
      trozos.push(`<span data-i="${it.desde + inicio}" class="quitada" title="Quitado: «${escapar(antes)}»"></span>`);
      continue;
    }
    const aviso = antes ? `El sistema puso: «${escapar(antes)}»` : "Añadido a mano: el sistema no lo oyó";
    pasaje.forEach(([texto], x) => {
      if (texto) trozos.push(`<span data-i="${it.desde + inicio + x}" class="corregida" title="${aviso}">${escapar(texto)}</span>`);
    });
  }
  return trozos.join(" ");
}

function pintarTexto() {
  const v = estado.vista;
  $("#titulo").textContent = v.origen;
  const corregidos = v.correcciones ? ` · ${v.correcciones} ${v.correcciones === 1 ? "pasaje corregido" : "pasajes corregidos"}` : "";
  $("#ficha").textContent = `${reloj(v.duracion)} · ${v.hablantes.length} hablantes · ${v.modelo}${corregidos}`;
  $("#deshacer").disabled = !v.deshacer;
  estado.inicios = [];
  estado.iniciosTurno = v.intervenciones.map((it) => it.inicio);
  $("#texto").innerHTML = v.intervenciones.map((it, k) => {
    it.palabras.forEach((p, j) => { estado.inicios[it.desde + j] = p[2]; });
    return `<article class="turno" data-k="${k}" style="--color:${color(it.h)}">
      <div class="turno__cabecera">
        <button type="button" class="hora" data-desde="${it.inicio}" title="Escuchar desde aquí">▶ ${reloj(it.inicio)}</button>
        <span class="punto" aria-hidden="true"></span>
        <select data-k="${k}" aria-label="Quién habla">${opcionesHablante(it.h)}</select>
      </div>
      <p class="turno__texto">${pintarPalabras(it)}</p>
    </article>`;
  }).join("");
  estado.palabraActual = null;
  estado.turnoActual = -1;
  pintarChips();
  aplicarFiltros();
  marcarPropuestas();
  marcarCorreccion();
  sincronizar();
}

// Las correcciones se envían de una en una, para que la pantalla acabe siempre con la última.
let colaEdiciones = Promise.resolve();
function editar(orden) {
  const id = estado.vista.id;
  // Las posiciones son las de la pantalla de ahora: con su versión, el programa sabe a qué palabras se refieren.
  orden = { version: estado.vista.version, ...orden };
  const turno = colaEdiciones.then(() => enviarEdicion(id, orden));
  colaEdiciones = turno;
  return turno;
}

async function enviarEdicion(id, orden) {
  try {
    const nueva = await api("transcripcion/" + encodeURIComponent(id), { metodo: "POST", datos: orden });
    if (!sigueAbierta(id)) return true; // guardada, pero ya estás en otra pantalla
    if (nueva.version !== estado.vista.version && estado.propuesta) await recolocarPropuesta(id);
    if (!sigueAbierta(id)) return true;
    const desplazamiento = window.scrollY;
    const antes = estado.vista.hablantes.map((h) => h.n).join();
    estado.vista = nueva;
    // Al poner un nombre no se redibujan las casillas, para no quitarte el cursor de la siguiente.
    const mismos = estado.vista.hablantes.map((h) => h.n).join() === antes;
    if (orden.op === "nombre" && mismos) pintarTexto(); else pintarEditor();
    marcarPendiente();
    if (!panel.hidden && orden.op !== "revision" && !estado.revisando.has(id)) pintarPanel();
    if (consultas || !preguntas.hidden) pedirPreguntas().then(pintarPreguntas, () => {});
    window.scrollTo(0, desplazamiento);
    return true;
  } catch (error) {
    avisar(error.message, true);
    return false;
  }
}

$("#texto").addEventListener("change", (e) => {
  const selector = e.target.closest("select[data-k]");
  if (!selector) return;
  const it = estado.vista.intervenciones[Number(selector.dataset.k)];
  editar({ op: "asignar", desde: it.desde, hasta: it.desde + it.palabras.length - 1, hablante: selector.value });
});

$("#hablantes-lista").addEventListener("change", (e) => {
  const campo = e.target.closest("[data-nombre]");
  if (campo) editar({ op: "nombre", hablante: Number(campo.dataset.nombre), nombre: campo.value });
});
$("#hablantes-lista").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.matches("[data-nombre]")) e.target.blur();
});

$("#deshacer").addEventListener("click", async () => {
  // Al deshacer una revisión aplicada vuelven sus propuestas.
  if (await editar({ op: "deshacer" }) && estado.vista) cargarPropuesta();
});
$("#ajustar").addEventListener("click", async () => {
  const firma = () => JSON.stringify(estado.vista.intervenciones.map((it) => [it.h, it.palabras.length]));
  const antes = firma();
  if (await editar({ op: "ajustar" })) {
    avisar(firma() === antes ? "No había nada que ajustar." : "Ajuste aplicado. Si algo no te convence, pulsa «Deshacer».");
  }
});

$("#word").addEventListener("click", async () => {
  const id = estado.vista.id;
  try {
    const filtro = [...estado.filtro];
    await colaEdiciones; // que el Word lleve también la última corrección
    const { docx } = await api("documentos/" + encodeURIComponent(id), { metodo: "POST", datos: { hablantes: filtro } });
    window.location.href = `/api/archivo/${encodeURIComponent(id)}/${encodeURIComponent(docx)}?t=${encodeURIComponent(TOKEN)}`;
    avisar(filtro.length ? "Word con las intervenciones filtradas. También está en la carpeta de la transcripción."
                  : "Word generado. También está en la carpeta de la transcripción.");
  } catch (error) {
    avisar(error.message, true);
  }
});

$("#agentes").addEventListener("click", async () => {
  const id = estado.vista.id;
  try {
    await colaEdiciones;
    const { archivo } = await api("agentes/" + encodeURIComponent(id), { metodo: "POST" });
    window.location.href = `/api/archivo/${encodeURIComponent(id)}/${encodeURIComponent(archivo)}?t=${encodeURIComponent(TOKEN)}`;
    avisar("Archivo para agentes de IA descargado. También está en la carpeta, siempre al día con tus correcciones.");
  } catch (error) {
    avisar(error.message, true);
  }
});

$("#abrir").addEventListener("click", async () => {
  try { await api("abrir/" + encodeURIComponent(estado.vista.id), { metodo: "POST" }); }
  catch (error) { avisar(error.message, true); }
});

// --- Reproductor: la palabra que suena se resalta en el texto -----------------------------

const audio = $("#audio");

function escuchar(segundo, hasta = null) {
  finDeEscucha = hasta;
  audio.currentTime = Math.max(0, segundo - 0.3);
  audio.play().catch(() => avisar("No se puede reproducir el sonido en este navegador.", true));
}

function buscar(lista, t) {
  let bajo = 0, alto = lista.length - 1, hallado = -1;
  while (bajo <= alto) {
    const medio = (bajo + alto) >> 1;
    if (lista[medio] <= t) { hallado = medio; bajo = medio + 1; } else { alto = medio - 1; }
  }
  return hallado;
}

// Una palabra que has quitado no está en la pantalla: vale la anterior.
function spanDe(i) {
  for (let n = i; n >= 0 && n > i - 40; n--) {
    const span = document.querySelector(`span[data-i="${n}"]`);
    if (span) return span;
  }
  return null;
}

let finDeEscucha = null; // al corregir una frase se oye solo ese trozo
let enCorreccion = null; // la frase que se está corrigiendo: {desde, hasta, version, antes, inicio, fin}
function sincronizar() {
  if (finDeEscucha !== null && audio.currentTime >= finDeEscucha) { finDeEscucha = null; audio.pause(); }
  const v = estado.vista;
  if (!v) return;
  const t = audio.currentTime || 0;
  $("#tiempo").textContent = reloj(t);
  if (document.activeElement !== $("#barra")) $("#barra").value = t;

  const i = audio.paused && t === 0 ? -1 : buscar(estado.inicios, t + 0.05);
  const span = i >= 0 ? spanDe(i) : null;
  if (span !== estado.palabraActual) {
    estado.palabraActual?.classList.remove("actual");
    span?.classList.add("actual");
    estado.palabraActual = span;
    if (span && !audio.paused && $("#seguir").checked && !enCorreccion) mantenerVisible(span);
  }
  const k = audio.paused && t === 0 ? -1 : buscar(estado.iniciosTurno, t);
  if (k !== estado.turnoActual) {
    document.querySelector(`.turno[data-k="${estado.turnoActual}"]`)?.classList.remove("turno--sonando");
    document.querySelector(`.turno[data-k="${k}"]`)?.classList.add("turno--sonando");
    estado.turnoActual = k;
  }
}

function mantenerVisible(elemento) {
  const caja = elemento.getBoundingClientRect();
  const arriba = 72, abajo = window.innerHeight - 96;
  if (caja.top < arriba || caja.bottom > abajo) elemento.scrollIntoView({ block: "center" });
}

let bucle = null;
function cadaFotograma() {
  sincronizar();
  bucle = audio.paused ? null : requestAnimationFrame(cadaFotograma);
}
audio.addEventListener("play", () => {
  $("#play").textContent = "❚❚";
  $("#play").setAttribute("aria-label", "Pausar");
  if (!bucle) bucle = requestAnimationFrame(cadaFotograma);
});
audio.addEventListener("pause", () => {
  $("#play").textContent = "▶";
  $("#play").setAttribute("aria-label", "Reproducir");
  sincronizar();
});
audio.addEventListener("seeked", sincronizar);
audio.addEventListener("loadedmetadata", () => {
  $("#barra").max = audio.duration || 1;
  $("#duracion").textContent = reloj(audio.duration);
});

const alternar = () => { finDeEscucha = null; return (audio.paused ? audio.play().catch(() => {}) : audio.pause()); };
const saltar = (s) => { finDeEscucha = null; audio.currentTime = Math.min(Math.max(0, audio.currentTime + s), audio.duration || 0); };
$("#play").addEventListener("click", alternar);
$("#atras").addEventListener("click", () => saltar(-5));
$("#adelante").addEventListener("click", () => saltar(5));
$("#barra").addEventListener("input", (e) => { finDeEscucha = null; audio.currentTime = Number(e.target.value); });
$("#velocidades").addEventListener("click", (e) => {
  const boton = e.target.closest("[data-v]");
  if (!boton) return;
  audio.playbackRate = Number(boton.dataset.v);
  document.querySelectorAll("#velocidades button").forEach((b) => b.setAttribute("aria-pressed", String(b === boton)));
});

document.addEventListener("click", (e) => {
  const hora = e.target.closest(".hora[data-desde]");
  if (hora) escuchar(Number(hora.dataset.desde));
});

// Atajos: espacio reproduce o pausa; las flechas saltan 5 segundos.
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { menu.hidden = true; return; }
  if (!enEditor() || e.metaKey || e.ctrlKey || e.altKey || document.querySelector("dialog[open]")) return;
  if (e.target.closest("input:not([type=range]):not([type=checkbox]), textarea, select, [contenteditable], .menu, .panel")) return;
  // También con un botón enfocado (por ejemplo, tras pulsar ▶ en una intervención).
  if (e.key === " ") { e.preventDefault(); alternar(); }
  if (e.key === "ArrowLeft") { e.preventDefault(); saltar(-5); }
  if (e.key === "ArrowRight") { e.preventDefault(); saltar(5); }
});

// --- Menú de una palabra: de quién es esta frase, o desde / hasta esta palabra -----------

const menu = $("#menu");
const cierraFrase = (t) => /[.?!…]["'»)]*$/.test(t);
const abreFrase = (t) => /^[¿¡]/.test(t);
let alcance = "frase";

function tramoDe(it, i, tipo) {
  const primero = it.desde, ultimo = it.desde + it.palabras.length - 1;
  if (tipo === "desde") return [i, ultimo];
  if (tipo === "hasta") return [primero, i];
  const texto = (n) => it.palabras[n - it.desde][0];
  // ¿Acaba una frase en la palabra n? Las que has quitado se quedan con la frase de la que eran.
  const acaba = (n) => {
    let ultima = n, siguiente = n + 1;
    while (ultima >= primero && !texto(ultima)) ultima--;
    while (siguiente <= ultimo && !texto(siguiente)) siguiente++;
    if (ultima < primero) return false;
    if (!cierraFrase(texto(ultima)) && !(siguiente <= ultimo && abreFrase(texto(siguiente)))) return false;
    for (let m = ultima; m < siguiente - 1; m++) if (cierraFrase(original(it.palabras[m - it.desde]))) return m === n;
    return n === siguiente - 1;
  };
  let a = i, b = i;
  while (a > primero && !acaba(a - 1)) a--;
  while (b < ultimo && !acaba(b)) b++;
  return [a, b];
}

function pintarMenu() {
  const it = estado.vista.intervenciones[Number(menu.dataset.k)];
  const i = Number(menu.dataset.i);
  const [a, b] = tramoDe(it, i, alcance);
  menu.dataset.desde = a;
  menu.dataset.hasta = b;
  const fragmento = unirPalabras(it.palabras.slice(a - it.desde, b - it.desde + 1).map((p) => p[0]));
  const corto = fragmento.length > 90 ? fragmento.slice(0, 40) + " … " + fragmento.slice(-40) : fragmento;
  const palabra = it.palabras[i - it.desde][0];
  const otros = estado.vista.hablantes.filter((h) => h.n !== it.h);
  const opcion = (valor, texto) =>
    `<button type="button" data-alcance="${valor}" aria-pressed="${alcance === valor}">${texto}</button>`;
  menu.innerHTML = `
    <button type="button" data-oir="${it.palabras[i - it.desde][2]}">▶  Escuchar desde ${palabra ? `«${escapar(palabra)}»` : "aquí"}</button>
    <hr>
    <div class="segmentado" role="group" aria-label="Qué cambiar">
      ${opcion("frase", "Esta frase")}${opcion("desde", "Desde aquí")}${opcion("hasta", "Hasta aquí")}
    </div>
    <p class="fragmento">${corto ? `«${escapar(corto)}»` : "Has quitado esta frase."}</p>
    <button type="button" data-corregir>✎  Corregir el texto…</button>
    ${corto ? `<p>lo dice:</p>
    ${otros.map((h) => `<button type="button" data-asignar="${h.n}">
        <span class="punto" style="--color:${color(h.n)}"></span>${escapar(h.nombre)}</button>`).join("")}
    <button type="button" data-asignar="nuevo"><span class="punto" style="--color:#AEAEB2"></span>Otra persona</button>` : ""}`;
}

$("#texto").addEventListener("click", (e) => {
  const palabra = e.target.closest("span[data-i]");
  if (!palabra) return;
  menu.dataset.i = palabra.dataset.i;
  menu.dataset.k = palabra.closest(".turno").dataset.k;
  pintarMenu();
  const caja = palabra.getBoundingClientRect();
  menu.hidden = false;
  const ancho = menu.offsetWidth;
  menu.style.left = Math.min(window.scrollX + caja.left, window.scrollX + document.documentElement.clientWidth - ancho - 8) + "px";
  const cabeAbajo = caja.bottom + 4 + menu.offsetHeight <= window.innerHeight - 80;
  const arriba = caja.top - 4 - menu.offsetHeight;
  menu.style.top = window.scrollY + (cabeAbajo || arriba < 0 ? caja.bottom + 4 : arriba) + "px";
  menu.querySelector("[data-alcance][aria-pressed=true]").focus();
  e.stopPropagation();
});

menu.addEventListener("click", (e) => {
  const cambio = e.target.closest("[data-alcance]");
  if (cambio) {
    alcance = cambio.dataset.alcance;
    pintarMenu();
    menu.querySelector("[data-alcance][aria-pressed=true]").focus();
    e.stopPropagation();
    return;
  }
  const oir = e.target.closest("[data-oir]");
  const asignar = e.target.closest("[data-asignar]");
  if (oir) escuchar(Number(oir.dataset.oir));
  if (e.target.closest("[data-corregir]")) abrirCorreccion();
  if (asignar) {
    const valor = asignar.dataset.asignar;
    editar({ op: "asignar", desde: Number(menu.dataset.desde), hasta: Number(menu.dataset.hasta),
             hablante: valor === "nuevo" ? "nuevo" : Number(valor) });
  }
  menu.hidden = true;
  e.stopPropagation();
});
document.addEventListener("click", (e) => { if (!menu.contains(e.target)) menu.hidden = true; });

// --- Corregir lo que se dijo: escuchas el trozo, escribes y se guarda sin perder lo que puso el sistema ---

const correccion = $("#correccion");
const cajaCorreccion = $("#correccion-texto");

function abrirCorreccion() {
  const v = estado.vista;
  const it = v.intervenciones[Number(menu.dataset.k)];
  const desde = Number(menu.dataset.desde), hasta = Number(menu.dataset.hasta);
  const palabras = it.palabras.slice(desde - it.desde, hasta - it.desde + 1);
  const antes = unirPalabras(palabras.map((p) => p[0]));
  const sistema = unirPalabras(palabras.map(original));
  // Se oye hasta que empieza la palabra siguiente, sin alargarse si después hay un silencio.
  const fin = Math.min(estado.inicios[hasta + 1] ?? v.duracion, palabras.at(-1)[2] + 3);
  enCorreccion = { desde, hasta, version: v.version, antes, inicio: Math.max(0, palabras[0][2] - 0.3), fin: fin + 0.2 };
  cajaCorreccion.value = antes;
  $("#correccion-original").hidden = !palabras.some(corregida);
  $("#correccion-sistema").textContent = sistema ? `El sistema puso: «${sistema}»` : "El sistema no oyó nada aquí.";
  $("#correccion-oir").hidden = !v.audio;
  const caja = menu.getBoundingClientRect();
  menu.hidden = true;
  correccion.hidden = false;
  ajustarAltura();
  // Siempre debajo de la frase, y la página se mueve lo justo para que se vea todo por encima del reproductor.
  const frase = spanDe(hasta)?.getBoundingClientRect() || caja;
  const tope = document.documentElement.clientWidth - correccion.offsetWidth - 8;
  correccion.style.left = window.scrollX + Math.max(8, Math.min(caja.left, tope)) + "px";
  correccion.style.top = window.scrollY + frase.bottom + 8 + "px";
  marcarCorreccion();
  cajaCorreccion.focus({ preventScroll: true });
  cajaCorreccion.setSelectionRange(antes.length, antes.length);
  const suelo = $("#reproductor").hidden ? window.innerHeight : $("#reproductor").getBoundingClientRect().top;
  window.scrollBy(0, Math.max(0, correccion.getBoundingClientRect().bottom + 12 - suelo));
  if (v.audio) oirCorreccion();
}

const oirCorreccion = () => { if (enCorreccion && estado.vista.audio) escuchar(enCorreccion.inicio, enCorreccion.fin); };
const correccionSinGuardar = () => enCorreccion !== null && cajaCorreccion.value.trim() !== enCorreccion.antes;

function ajustarAltura() {
  cajaCorreccion.style.height = "auto";
  cajaCorreccion.style.height = Math.min(cajaCorreccion.scrollHeight + 2, 220) + "px";
}

// La frase que se corrige queda señalada en el texto mientras se escribe.
function marcarCorreccion() {
  document.querySelectorAll(".corrigiendo").forEach((s) => s.classList.remove("corrigiendo"));
  if (!enCorreccion || estado.vista?.version !== enCorreccion.version) return;
  for (let i = enCorreccion.desde; i <= enCorreccion.hasta; i++) {
    document.querySelector(`span[data-i="${i}"]`)?.classList.add("corrigiendo");
  }
}

function cerrarCorreccion() {
  if (!enCorreccion) return;
  if (finDeEscucha !== null) { finDeEscucha = null; audio.pause(); }
  enCorreccion = null;
  correccion.hidden = true;
  marcarCorreccion();
}

async function guardarCorreccion(datos) {
  const c = enCorreccion;
  if (!c || $("#correccion-guardar").disabled) return;
  $("#correccion-guardar").disabled = true;
  const hecho = await editar({ op: "texto", desde: c.desde, hasta: c.hasta, version: c.version, antes: c.antes, ...datos });
  $("#correccion-guardar").disabled = false;
  if (hecho && enCorreccion === c) cerrarCorreccion();
}

$("#correccion").addEventListener("submit", (e) => {
  e.preventDefault();
  guardarCorreccion({ texto: cajaCorreccion.value });
});
$("#correccion-original button").addEventListener("click", () => guardarCorreccion({ restaurar: true }));
$("#correccion-cancelar").addEventListener("click", cerrarCorreccion);
$("#correccion-oir").addEventListener("click", () => { oirCorreccion(); cajaCorreccion.focus({ preventScroll: true }); });
cajaCorreccion.addEventListener("input", ajustarAltura);
cajaCorreccion.addEventListener("keydown", (e) => {
  if (e.isComposing) return;
  if (e.key === "Enter") { e.preventDefault(); correccion.requestSubmit(); }
  if (e.key === " " && e.ctrlKey) { e.preventDefault(); oirCorreccion(); }
});
correccion.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); cerrarCorreccion(); } });

// Un clic fuera no se lleva por delante lo que estás escribiendo. El reproductor se puede usar.
document.addEventListener("click", (e) => {
  if (!enCorreccion || correccion.contains(e.target) || $("#reproductor").contains(e.target)) return;
  if (!correccionSinGuardar()) { cerrarCorreccion(); return; }
  e.preventDefault();
  e.stopPropagation();
  cajaCorreccion.focus();
  avisar("Guarda o cancela la corrección antes de seguir.");
}, true);
window.addEventListener("beforeunload", (e) => { if (correccionSinGuardar()) e.preventDefault(); });

// --- Revisión con IA -------------------------------------------------------------------------

const panel = $("#panel");

// Lo que marcas o desmarcas se recuerda por propuesta, aunque el panel se cierre o se redibuje.
const marcas = new WeakMap();
function marcado(tipo, id, porDefecto) {
  return marcas.get(estado.propuesta)?.get(`${tipo}${id}`) ?? porDefecto;
}
function recordarMarca(casilla) {
  if (!marcas.has(estado.propuesta)) marcas.set(estado.propuesta, new Map());
  const { cambio, nombreIa } = casilla.dataset;
  marcas.get(estado.propuesta).set(cambio ? `cambio${cambio}` : `nombre${nombreIa}`, casilla.checked);
}

// Propuestas que siguen teniendo sentido: si ya has cambiado esa frase, manda tu corrección.
// Si la revisión se aplicó sola, son los cambios que siguen puestos y falta comprobar.
function cambiosVigentes() {
  // Señalan las palabras por su posición: si no casan con el texto en pantalla, mejor ninguna que otra.
  if (!estado.propuesta || estado.propuesta.movimientos !== estado.vista.version) return [];
  const lado = estado.propuesta.aplicada ? "a" : "de";
  const de = [];
  for (const it of estado.vista.intervenciones) for (const p of it.palabras) de.push(p[0] ? it.h : null);
  return estado.propuesta.cambios.filter((c) => {
    for (let i = c.desde; i <= c.hasta; i++) if (de[i] !== null && de[i] !== c[lado]) return false;
    return true;
  });
}

function nombresPorDecidir() {
  if (estado.propuesta?.aplicada) return [];
  return (estado.propuesta?.nombres || []).filter((n) => {
    const h = estado.vista.hablantes.find((x) => x.n === n.hablante);
    return n.estado !== "nuevo" && h && h.nombre !== n.nombre;
  });
}

const hayPendientes = () => cambiosVigentes().length > 0 || nombresPorDecidir().length > 0;

function marcarPendiente() {
  const hay = hayPendientes();
  $("#revisar").classList.toggle("pendiente", hay);
  $("#revisar").title = !hay ? "" : estado.propuesta.aplicada ? "Hay cambios de la IA sin comprobar" : "Hay propuestas de la IA sin revisar";
}

// Al corregir el texto cambian de sitio las frases propuestas. Lo que hubieras marcado se conserva.
async function recolocarPropuesta(id) {
  const vieja = estado.propuesta;
  try {
    const nueva = await api("revision/" + encodeURIComponent(id));
    if (!sigueAbierta(id) || estado.propuesta !== vieja) return;
    if (marcas.has(vieja)) marcas.set(nueva, marcas.get(vieja));
    estado.propuesta = nueva;
  } catch (_) {
    estado.propuesta = null; // sin saber dónde están, mejor no señalar ninguna
  }
}

async function cargarPropuesta() {
  const id = estado.vista.id;
  let p = null;
  try { p = await api("revision/" + encodeURIComponent(id)); } catch (_) { /* sin propuestas */ }
  if (!sigueAbierta(id)) return;
  estado.propuesta = p;
  marcarPendiente();
  if (!panel.hidden && !estado.revisando.has(id)) pintarPanel();
}

$("#revisar").addEventListener("click", () => {
  if (estado.revisando.has(estado.vista.id)) { pintarEspera(); return; }
  if (hayPendientes()) { pintarPanel(); return; }
  if (!ultimoEstado.clave_ia) {
    abrirClaves("Para la revisión con IA hace falta la clave de Anthropic.");
    return;
  }
  $("#dialogo-envio").showModal();
});
$("#cancelar-envio").addEventListener("click", () => $("#dialogo-envio").close());
$("#dialogo-envio").addEventListener("close", () => {
  if ($("#dialogo-envio").returnValue === "si") pedirRevision();
  $("#dialogo-envio").returnValue = "";
});

function pintarEspera() {
  cerrarPreguntas();
  panel.hidden = false;
  $("#panel-pie").hidden = $("#panel-pie-aplicada").hidden = true;
  $("#panel-cuerpo").innerHTML = `<div class="cargando"><span class="girando"></span>
    <p>Claude está leyendo la transcripción.<br>Puede tardar unos minutos. Mientras tanto puedes seguir trabajando.</p></div>`;
}

async function pedirRevision() {
  const { id, origen } = estado.vista;
  estado.revisando.add(id);
  pintarEspera();
  let propuesta = null, fallo = "";
  try {
    await colaEdiciones;
    propuesta = await api("revision/" + encodeURIComponent(id), { metodo: "POST" });
  } catch (error) {
    fallo = error.message;
  }
  estado.revisando.delete(id);
  if (!sigueAbierta(id)) {
    avisar(fallo ? `Revisión de «${origen}»: ${fallo}` : `Claude ha terminado de revisar «${origen}». Ábrela para ver sus propuestas.`, Boolean(fallo));
    return;
  }
  if (fallo) {
    if (panel.hidden) avisar(fallo, true);
    $("#panel-cuerpo").innerHTML = `<p class="vacio">${escapar(fallo)}</p>`;
    return;
  }
  try {
    await colaEdiciones;
    const nueva = await api("transcripcion/" + encodeURIComponent(id));
    if (propuesta.movimientos !== nueva.version) propuesta = await api("revision/" + encodeURIComponent(id));
    if (!sigueAbierta(id)) return;
    const desplazamiento = window.scrollY;
    estado.vista = nueva;
    estado.propuesta = propuesta;
    pintarEditor();
    window.scrollTo(0, desplazamiento);
    marcarPendiente();
    if (preguntas.hidden) pintarPanel();
    else avisar("Claude ha terminado la revisión. Pulsa «Revisión con IA» para verla.");
  } catch (error) {
    avisar(error.message, true);
  }
}

function nombreDe(n) {
  const h = estado.vista.hablantes.find((x) => x.n === n);
  const propuesto = estado.propuesta?.nombres.find((x) => x.hablante === n);
  // Tus nombres mandan; el de la IA solo sirve para una persona que aún no está en la lista.
  return h?.nombre || propuesto?.nombre || `Hablante ${n}`;
}

function pintarPanel() {
  const p = estado.propuesta;
  cerrarPreguntas();
  panel.hidden = false;
  const vigentes = cambiosVigentes();
  const porDecidir = nombresPorDecidir();
  if (!vigentes.length && !porDecidir.length) {
    const puestos = p ? p.nombres.filter((n) => n.estado === "aplicado").length : 0;
    const inicio = puestos ? `Claude ha puesto el nombre de ${puestos} ${puestos === 1 ? "voz" : "voces"}. ` : "";
    $("#panel-cuerpo").innerHTML = `<p class="vacio">${inicio}No quedan ${p?.aplicada ? "cambios por comprobar" : "propuestas por revisar"}.</p>`;
    $("#panel-pie").hidden = $("#panel-pie-aplicada").hidden = true;
    marcarPropuestas();
    return;
  }
  const nombres = p.nombres.map((n) => {
    const actual = estado.vista.hablantes.find((h) => h.n === n.hablante)?.nombre || `Hablante ${n.hablante}`;
    if (porDecidir.includes(n)) {
      const nota = estado.vista.hablantes.find((h) => h.n === n.hablante).propio
        ? "Lo habías nombrado tú: se mantiene salvo que lo marques." : "";
      return `<label class="propuesta-fila">
        <input type="checkbox" data-nombre-ia="${n.hablante}" ${marcado("nombre", n.hablante, false) ? "checked" : ""}>
        <span class="cambio-hablante" style="--color:${color(n.hablante)}">Cambiar «${escapar(actual)}» por <span>«${escapar(n.nombre)}»</span></span>
        <span class="propuesta-fila__meta">${escapar(n.motivo)} ${nota}</span>
      </label>`;
    }
    const nota = n.estado === "nuevo" ? "Persona que el sistema no había separado: aparecerá al aceptar sus frases." : "Puesto.";
    return `<div class="propuesta-fila">
      <span class="marca-ok" aria-hidden="true">${n.estado === "nuevo" ? "＋" : "✓"}</span>
      <span class="cambio-hablante" style="--color:${color(n.hablante)}">${n.estado === "nuevo" ? `Hablante ${n.hablante}` : ""} <span>${escapar(n.nombre)}</span></span>
      <span class="propuesta-fila__meta">${escapar(n.motivo)} ${nota}</span>
    </div>`;
  }).join("");
  const cambios = vigentes.map((c) => ({ ...c, texto: unirPalabras(partesDeCita([c.desde, c.hasta]).map((x) => x.texto)) })).map((c) => `
    <div class="propuesta-fila" data-ir="${c.desde}">
      ${p.aplicada ? `<span class="marca-ok" aria-hidden="true">✓</span>`
        : `<input type="checkbox" data-cambio="${c.id}" ${marcado("cambio", c.id, true) ? "checked" : ""} aria-label="Aplicar este cambio">`}
      <span class="propuesta-fila__texto">«${escapar(c.texto.length > 140 ? c.texto.slice(0, 137) + "…" : c.texto)}»</span>
      <span class="propuesta-fila__meta">
        <button type="button" class="hora" data-desde="${c.inicio}">▶ ${reloj(c.inicio)}</button>
        <span class="cambio-hablante"><span style="--color:${color(c.de)}">${escapar(nombreDe(c.de))}</span> →
          <span style="--color:${color(c.a)}">${escapar(nombreDe(c.a))}</span></span>
        <span>${escapar(c.motivo)}</span>
        ${p.aplicada ? `<button type="button" class="boton-texto boton-texto--peque" data-devolver="${c.id}">Devolver a ${escapar(nombreDe(c.de))}</button>` : ""}
      </span>
    </div>`).join("");
  $("#panel-cuerpo").innerHTML = `
    <p class="secundario">${p.aplicada ? `Estos cambios los hizo ${escapar(p.modelo)} al terminar la transcripción y nadie los ha comprobado. Escucha cada uno con ▶ y devuelve los que no compartas.`
      : `Propuestas de ${escapar(p.modelo)}. Revisa cada una con ▶ y desmarca las que no compartas. Pulsa una frase para verla en el texto.`}</p>
    ${nombres ? `<h3>Quién es quién</h3><div class="grupo">${nombres}</div>` : ""}
    ${cambios ? `<h3>${p.aplicada ? "Frases que ha cambiado" : "Frases de otra persona"} (${vigentes.length})</h3><div class="grupo">${cambios}</div>` : ""}`;
  $("#panel-pie").hidden = Boolean(p.aplicada);
  $("#panel-pie-aplicada").hidden = !p.aplicada;
  contarMarcadas();
  marcarPropuestas();
}

function contarMarcadas() {
  const n = panel.querySelectorAll("input[type=checkbox]:checked").length;
  $("#panel-aplicar").textContent = `Aplicar ${n}`;
  $("#panel-aplicar").disabled = n === 0;
  $("#panel-todas").textContent = [...panel.querySelectorAll("input[type=checkbox]")].every((c) => c.checked)
    ? "Desmarcar todas" : "Marcar todas";
}

function marcarPropuestas() {
  document.querySelectorAll(".turno__texto .propuesta").forEach((s) => s.classList.remove("propuesta"));
  if (!estado.propuesta || panel.hidden) return;
  for (const c of cambiosVigentes()) {
    for (let i = c.desde; i <= c.hasta; i++) document.querySelector(`span[data-i="${i}"]`)?.classList.add("propuesta");
  }
}

function cerrarPanel() {
  panel.hidden = true;
  marcarPropuestas();
}

panel.addEventListener("change", (e) => {
  if (e.target.matches("input[type=checkbox]")) recordarMarca(e.target);
  contarMarcadas();
});
panel.addEventListener("click", (e) => {
  const devolver = e.target.closest("[data-devolver]");
  if (devolver) {
    const c = estado.propuesta.cambios.find((x) => x.id === Number(devolver.dataset.devolver));
    devolver.disabled = true;
    editar({ op: "asignar", desde: c.desde, hasta: c.hasta, hablante: c.de });
    return;
  }
  const fila = e.target.closest("[data-ir]");
  if (!fila || e.target.closest("input, button")) return;
  const span = document.querySelector(`span[data-i="${fila.dataset.ir}"]`);
  span?.scrollIntoView({ block: "center" });
});
$("#panel-cerrar").addEventListener("click", cerrarPanel);
$("#panel-todas").addEventListener("click", () => {
  const casillas = [...panel.querySelectorAll("input[type=checkbox]")];
  const marcar = casillas.some((c) => !c.checked);
  casillas.forEach((c) => { c.checked = marcar; recordarMarca(c); });
  contarMarcadas();
});
$("#panel-aplicar").addEventListener("click", async () => {
  const cambios = [...panel.querySelectorAll("[data-cambio]:checked")].map((c) => Number(c.dataset.cambio));
  const nombres = [...panel.querySelectorAll("[data-nombre-ia]:checked")].map((c) => Number(c.dataset.nombreIa));
  const id = estado.vista.id;
  $("#panel-aplicar").disabled = true;
  if (await editar({ op: "revision", cambios, nombres }) && sigueAbierta(id)) {
    estado.propuesta = null;
    marcarPendiente();
    cerrarPanel();
    avisar(`${cambios.length + nombres.length === 1 ? "Aplicada 1 propuesta" : `Aplicadas ${cambios.length + nombres.length} propuestas`}. Puedes deshacerlo.`);
  } else if (sigueAbierta(id)) {
    contarMarcadas();
  }
});
async function cerrarRevision(mensaje) {
  const id = estado.vista.id;
  try {
    await api("descartar/" + encodeURIComponent(id), { metodo: "POST" });
  } catch (error) {
    avisar(error.message, true);
    return;
  }
  if (!sigueAbierta(id)) return;
  estado.propuesta = null;
  marcarPendiente();
  cerrarPanel();
  avisar(mensaje);
}
$("#panel-descartar").addEventListener("click", () => cerrarRevision("Propuestas descartadas. No se ha cambiado nada."));
$("#panel-comprobado").addEventListener("click", () => cerrarRevision("Hecho. El aviso ya no saldrá en el Word ni en el archivo para IA."));

// --- Preguntas a la transcripción -------------------------------------------------------------

const preguntas = $("#preguntas");
const cuerpoPreguntas = $("#preguntas-cuerpo");
const BOTONES = [
  ["resumen", "Resumen de la vista", "Resumen de su declaración"],
  ["dice", "Qué se dice de…", "Qué dice de…"],
  ["preguntas", "Intención de las preguntas", "Intención de las preguntas"],
  ["contradicciones", "Contradicciones", "Sus contradicciones"],
  ["reconoce", "Qué reconoce cada uno", "Qué reconoce"],
  ["incidencias", "Protestas e incidencias", ""],
];
let consultas = null;       // lo último que ha dicho el programa: {pendiente, fallo, respuestas}
let sondeoPreguntas = null;
let esperaTema = false;     // se ha pulsado «Qué dice de…» y falta escribir el asunto

const personaElegida = () => ($("#consulta-persona").value ? Number($("#consulta-persona").value) : null);

function pintarConsulta() {
  const v = estado.vista;
  const antes = $("#consulta-persona").value;
  $("#consulta-persona").innerHTML = `<option value="">Toda la vista</option>` +
    v.hablantes.map((h) => `<option value="${h.n}">${escapar(h.nombre)}</option>`).join("");
  if (v.hablantes.some((h) => String(h.n) === antes)) $("#consulta-persona").value = antes;
  const deUno = personaElegida() !== null;
  const ocupado = Boolean(consultas?.pendiente);
  $("#consulta-botones").innerHTML = BOTONES.filter((b) => !deUno || b[2]).map(([id, todos, uno]) => `
    <button type="button" class="chip" data-boton="${id}" aria-pressed="${id === "dice" && esperaTema}" ${ocupado ? "disabled" : ""}>${deUno ? uno : todos}</button>`).join("");
  $("#consulta-texto").placeholder = esperaTema ? "¿Sobre qué asunto? Por ejemplo: los pagos"
    : "Escribe tu pregunta. Por ejemplo: ¿reconoció que había humedades?";
  $("#consulta-enviar").disabled = ocupado;
}

// Las palabras de una cita, separadas por quién las dice. Salen siempre de la transcripción abierta.
function partesDeCita([desde, hasta]) {
  const partes = [];
  for (const it of estado.vista.intervenciones) {
    const a = Math.max(desde, it.desde), b = Math.min(hasta, it.desde + it.palabras.length - 1);
    if (a > b) continue;
    const texto = unirPalabras(it.palabras.slice(a - it.desde, b - it.desde + 1).map((p) => p[0]));
    if (texto) partes.push({ h: it.h, desde: a, hasta: b, inicio: it.palabras[a - it.desde][2], texto });
  }
  return partes;
}

const nombreVoz = (n) => estado.vista.hablantes.find((h) => h.n === n)?.nombre || "Hablante sin identificar";

function pintarCita(cita) {
  const partes = partesDeCita(cita);
  if (partes.length > 4) { // un pasaje largo: se enseña dónde empieza y se lee en el texto
    const p = partes[0];
    return `<div class="cita"><button type="button" class="hora" data-desde="${p.inicio}">▶ ${reloj(p.inicio)}</button>
      <button type="button" class="cita__texto" data-cita="${cita[0]}-${cita[1]}">Pasaje de ${partes.length} intervenciones, hasta el ${reloj(partes.at(-1).inicio)}. Pulsa para verlo en el texto.</button></div>`;
  }
  return partes.map((p) => `<div class="cita" style="--color:${color(p.h)}">
      <button type="button" class="hora" data-desde="${p.inicio}" title="Escuchar">▶ ${reloj(p.inicio)}</button>
      <button type="button" class="cita__texto" data-cita="${p.desde}-${p.hasta}" title="Ver en el texto"><b>${escapar(nombreVoz(p.h))}</b> «${escapar(p.texto)}»</button></div>`).join("");
}

function pintarFilas(filas) {
  return filas.map((f) => {
    const texto = f.trozos.map(([t, negrita]) => (negrita ? `<strong>${escapar(t)}</strong>` : escapar(t))).join("");
    const citas = f.citas.map(pintarCita).join("");
    if (f.tipo === "titulo") return `<h4>${texto}</h4>${citas}`;
    return `<div class="respuesta__fila respuesta__fila--${f.tipo}"><p>${texto}</p>${citas}</div>`;
  }).join("");
}

function pintarRespuesta(r) {
  const notas = [];
  if (!r.filas.some((f) => f.citas.length)) notas.push("Esta respuesta no lleva ninguna cita: no la des por comprobada.");
  if (r.cortada) notas.push("La respuesta está incompleta.");
  if (r.desfasada) notas.push("Es anterior a tus últimas correcciones. Vuelve a preguntarlo si afectan.");
  return `<article class="respuesta" data-respuesta="${r.id}">
    <h3>${escapar(r.titulo)}</h3>
    ${pintarFilas(r.filas)}
    ${notas.map((n) => `<p class="respuesta__nota respuesta__nota--ojo">${n}</p>`).join("")}
    <div class="respuesta__pie">
      <button type="button" class="boton-texto boton-texto--peque" data-accion="word">Descargar en Word</button>
      <button type="button" class="boton-texto boton-texto--peque" data-accion="copiar">Copiar</button>
      <button type="button" class="boton-texto boton-texto--peque boton-texto--peligro" data-accion="borrar">Borrar</button>
    </div>
  </article>`;
}

function pintarPreguntas() {
  if (preguntas.hidden || !estado.vista) return;
  const c = consultas || {};
  const abajo = cuerpoPreguntas.scrollHeight - cuerpoPreguntas.scrollTop - cuerpoPreguntas.clientHeight < 60;
  const previas = c.respuestas || [];
  let html = previas.map(pintarRespuesta).join("");
  if (c.pendiente) {
    const p = c.pendiente;
    html += `<article class="respuesta" id="respuesta-pendiente"><h3>${escapar(p.titulo)}</h3>${pintarFilas(p.filas)}
      <div class="respuesta__pie"><span class="respuesta__nota" style="flex:1;padding-left:8px"><span class="girando"></span>
        ${p.filas.length ? "Escribiendo…" : `Claude está leyendo la transcripción… ${minutos(p.segundos)}`}</span>
        <button type="button" class="boton-texto boton-texto--peque" data-accion="parar">Parar</button></div></article>`;
  } else if (c.fallo) {
    html += `<article class="respuesta"><h3>${escapar(c.fallo.titulo)}</h3>
      <p class="respuesta__nota respuesta__nota--ojo">${escapar(c.fallo.mensaje)}</p>
      <div class="respuesta__pie"><button type="button" class="boton-texto boton-texto--peque" data-accion="repetir">Volver a intentarlo</button></div></article>`;
  }
  if (previas.length && !c.pendiente) {
    html += `<p class="secundario">Las frases citadas son literales de la transcripción. Lo demás es interpretación de la IA: compruébalo con ▶.</p>`;
  }
  cuerpoPreguntas.innerHTML = html || `<p class="vacio">Elige sobre quién quieres preguntar y pulsa un botón, o escribe tu pregunta. Cada afirmación llevará la frase en que se apoya y el minuto para escucharla.</p>`;
  if (abajo && c.pendiente) cuerpoPreguntas.scrollTop = cuerpoPreguntas.scrollHeight;
  pintarConsulta();
}

// Las citas señalan las palabras por su posición, así que solo valen para la versión del texto con que llegan.
const citasAlDia = () => consultas?.version === estado.vista?.version;

async function pedirPreguntas(datos) {
  const id = estado.vista.id;
  const ruta = "preguntas/" + encodeURIComponent(id);
  let nuevas = await api(ruta, datos ? { metodo: "POST", datos } : {});
  if (sigueAbierta(id) && nuevas.version !== estado.vista.version) await colaEdiciones; // se está guardando una corrección
  if (!sigueAbierta(id)) return null;
  // Mientras contesta solo llega cómo va. Lo anterior ya está en pantalla, si el texto es el mismo.
  if (nuevas.version === estado.vista.version && consultas?.version === nuevas.version) {
    nuevas = { respuestas: consultas.respuestas, ...nuevas };
  } else if (!nuevas.respuestas || nuevas.version !== estado.vista.version) {
    nuevas = await api(ruta + "?todas=1");
    if (!sigueAbierta(id)) return null;
  }
  if (nuevas.version !== estado.vista.version) { // corregida desde otra ventana
    estado.vista = await api("transcripcion/" + encodeURIComponent(id));
    if (!sigueAbierta(id)) return null;
    pintarEditor();
  }
  consultas = nuevas;
  vigilarPreguntas();
  return consultas;
}

function vigilarPreguntas() {
  clearTimeout(sondeoPreguntas);
  sondeoPreguntas = null;
  if (!consultas?.pendiente) return;
  const id = estado.vista.id;
  sondeoPreguntas = setTimeout(async () => {
    if (!sigueAbierta(id)) return;
    try {
      await pedirPreguntas();
      if (!sigueAbierta(id)) return;
      pintarPreguntas();
      if (!consultas.pendiente && preguntas.hidden) avisar(consultas.fallo ? consultas.fallo.mensaje : "Claude ha contestado. Pulsa «Preguntar» para verlo.", Boolean(consultas.fallo));
      else if (!consultas.pendiente) mostrarUltima();
    } catch (error) {
      avisar(error.message, true);
      vigilarPreguntas();
    }
  }, 700);
}

// Al terminar se empieza a leer por el principio, no por el final.
function mostrarUltima() {
  const fichas = cuerpoPreguntas.querySelectorAll(".respuesta");
  const ultima = fichas[fichas.length - 1];
  if (ultima) cuerpoPreguntas.scrollTop = ultima.offsetTop - cuerpoPreguntas.offsetTop - 12;
}

async function abrirPreguntas() {
  const id = estado.vista.id;
  cerrarPanel();
  preguntas.hidden = false;
  // Si estás viendo solo a una persona, lo normal es preguntar por ella.
  pintarConsulta();
  if (estado.filtro.size === 1) $("#consulta-persona").value = String([...estado.filtro][0]);
  pintarPreguntas();
  try {
    if (await pedirPreguntas() && sigueAbierta(id)) { pintarPreguntas(); if (consultas.respuestas.length) mostrarUltima(); }
  } catch (error) {
    avisar(error.message, true);
  }
}

function cerrarPreguntas() {
  preguntas.hidden = true;
  document.querySelectorAll(".citada").forEach((s) => s.classList.remove("citada"));
}

function olvidarPreguntas() { // al cambiar de transcripción
  clearTimeout(sondeoPreguntas);
  consultas = null;
  esperaTema = false;
  $("#consulta-texto").value = "";
  $("#consulta-persona").value = "";
  cerrarPreguntas();
}

async function preguntar(orden) {
  if (!ultimoEstado.clave_ia) {
    abrirClaves("Para preguntar hace falta la clave de Anthropic.");
    return false;
  }
  try {
    await colaEdiciones; // que Claude lea también la última corrección
    if (!await pedirPreguntas({ op: "preguntar", ...orden })) return false;
    pintarPreguntas();
    cuerpoPreguntas.scrollTop = cuerpoPreguntas.scrollHeight;
    return true;
  } catch (error) {
    avisar(error.message, true);
    return false;
  }
}

$("#preguntar").addEventListener("click", () => (preguntas.hidden ? abrirPreguntas() : cerrarPreguntas()));
$("#preguntas-cerrar").addEventListener("click", cerrarPreguntas);
$("#consulta-persona").addEventListener("change", pintarConsulta);
$("#consulta-botones").addEventListener("click", (e) => {
  const boton = e.target.closest("[data-boton]")?.dataset.boton;
  if (!boton) return;
  const asunto = $("#consulta-texto").value.trim();
  if (boton === "dice" && (esperaTema || !asunto)) { // falta el asunto: se escribe en la casilla
    esperaTema = !esperaTema;
    pintarConsulta();
    $("#consulta-texto").focus();
    return;
  }
  esperaTema = false;
  preguntar({ boton, persona: personaElegida(), texto: boton === "dice" ? asunto : "" })
    .then((hecho) => { if (hecho && boton === "dice") $("#consulta-texto").value = ""; pintarConsulta(); });
});
$("#consulta").addEventListener("submit", async (e) => {
  e.preventDefault();
  const texto = $("#consulta-texto").value.trim();
  if (!texto || consultas?.pendiente) return;
  if (await preguntar({ boton: esperaTema ? "dice" : "", persona: personaElegida(), texto })) {
    $("#consulta-texto").value = "";
    esperaTema = false;
    pintarConsulta();
  }
});
$("#consulta-texto").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("#consulta").requestSubmit(); }
});

function verCita(desde, hasta) {
  let primera = document.querySelector(`span[data-i="${desde}"]`);
  if (primera?.closest(".turno").hidden) { // el filtro o la búsqueda la ocultan
    estado.filtro.clear();
    $("#buscar").value = "";
    $("#word").textContent = "Descargar Word";
    pintarChips();
    aplicarFiltros();
  }
  document.querySelectorAll(".citada").forEach((s) => s.classList.remove("citada"));
  for (let i = desde; i <= hasta; i++) document.querySelector(`span[data-i="${i}"]`)?.classList.add("citada");
  primera?.scrollIntoView({ block: "center" });
}

function textoDeRespuesta(r) {
  const lineas = [r.titulo, ""];
  for (const f of r.filas) {
    const texto = f.trozos.map(([t]) => t).join("");
    lineas.push(f.tipo === "titulo" ? `\n${texto}` : f.tipo === "punto" ? `- ${texto}` : texto);
    for (const c of f.citas) for (const p of partesDeCita(c)) lineas.push(`    [${reloj(p.inicio)}] ${nombreVoz(p.h)}: «${p.texto}»`);
  }
  return lineas.join("\n") + "\n\nRespuesta de una IA sobre una transcripción automática. Coteja las citas con la grabación.";
}

preguntas.addEventListener("click", async (e) => {
  const cita = e.target.closest("[data-cita]");
  if (cita && !citasAlDia()) return;
  if (cita) { verCita(...cita.dataset.cita.split("-").map(Number)); return; }
  const accion = e.target.closest("[data-accion]")?.dataset.accion;
  if (!accion) return;
  const numero = Number(e.target.closest("[data-respuesta]")?.dataset.respuesta);
  const id = estado.vista.id;
  try {
    if (accion === "parar") { await pedirPreguntas({ op: "parar" }); pintarPreguntas(); mostrarUltima(); }
    if (accion === "borrar") { await pedirPreguntas({ op: "borrar", id: numero }); pintarPreguntas(); }
    if (accion === "repetir") await preguntar(consultas.fallo.orden);
    if (accion === "copiar" && !citasAlDia()) await pedirPreguntas();
    if (accion === "copiar") {
      await navigator.clipboard.writeText(textoDeRespuesta(consultas.respuestas.find((r) => r.id === numero)));
      avisar("Respuesta copiada, con sus citas.");
    }
    if (accion === "word") {
      const { docx } = await api("preguntas/" + encodeURIComponent(id), { metodo: "POST", datos: { op: "word", id: numero } });
      window.location.href = `/api/archivo/${encodeURIComponent(id)}/${encodeURIComponent(docx)}?t=${encodeURIComponent(TOKEN)}`;
      avisar("Word generado. También está en la carpeta de la transcripción.");
    }
  } catch (error) {
    avisar(error.message, true);
  }
});

// --- Versión nueva --------------------------------------------------------------------------

async function comprobarVersion(ahora = false) {
  let v;
  try {
    v = await api("version" + (ahora ? "?ahora=1" : ""));
  } catch (error) {
    if (ahora) avisar(error.message, true); // sin haberlo pedido, no se molesta
    return;
  }
  $("#version").textContent = `Transcriptor ${v.version}`;
  $("#crear-acceso").hidden = !v.acceso;
  $("#aviso-version").hidden = !v.nueva;
  if (v.aviso) avisar(v.aviso.texto, v.aviso.error);
  if (ahora && !v.nueva) avisar("Ya tienes la última versión.");
  if (!v.nueva) return;
  $("#version-titulo").textContent = `Hay una versión nueva: la ${v.nueva.numero}`;
  $("#version-cambios").innerHTML = v.nueva.cambios.map((c) => `<li>${escapar(c)}</li>`).join("");
  const boton = $("#version-instalar");
  boton.dataset.web = v.nueva.instalable ? "" : v.web;
  boton.textContent = v.nueva.instalable ? "Actualizar" : "Ir a la descarga";
  if (ahora) $("#aviso-version").scrollIntoView({ block: "center" });
}
$("#version-buscar").addEventListener("click", async (e) => {
  const boton = e.currentTarget;
  boton.disabled = true;
  await comprobarVersion(true);
  boton.disabled = false;
});
$("#version-despues").addEventListener("click", async () => {
  $("#aviso-version").hidden = true;
  try { await api("version", { metodo: "POST", datos: { op: "despues" } }); } catch (_) { /* volverá a avisar */ }
});
$("#crear-acceso").addEventListener("click", async (e) => {
  const boton = e.currentTarget;
  boton.disabled = true;
  try {
    await api("version", { metodo: "POST", datos: { op: "acceso" } });
    avisar("Hecho. Tienes «Transcriptor» en el escritorio.");
  } catch (error) {
    avisar(error.message, true);
  }
  boton.disabled = false;
});
$("#version-instalar").addEventListener("click", async (e) => {
  const boton = e.currentTarget;
  if (boton.dataset.web) { window.open(boton.dataset.web, "_blank", "noopener"); return; }
  if (estado.subidas.some((s) => !s.error)) { avisar("Espera a que terminen de subir los vídeos.", true); return; }
  boton.disabled = $("#version-despues").disabled = true;
  boton.innerHTML = `<span class="girando">Actualizando…</span>`;
  try {
    const { reinicia } = await api("version", { metodo: "POST", datos: { op: "instalar" } });
    if (reinicia) await esperarReinicio();
  } catch (error) {
    avisar(error.message, true);
  }
  boton.disabled = $("#version-despues").disabled = false;
  boton.textContent = "Actualizar";
});

// El programa se cierra y se abre solo en la misma dirección. Se nota en que su código es otro.
async function esperarReinicio() {
  for (let i = 0; i < 120; i++) {
    await new Promise((seguir) => setTimeout(seguir, 500));
    try {
      const pagina = await (await fetch("/", { cache: "no-store" })).text();
      const codigo = pagina.match(/name="token" content="([^"]+)"/)?.[1];
      if (codigo && codigo !== TOKEN) {
        sessionStorage.setItem("terminos", $("#terminos").value); // lo escrito no se pierde al recargar
        window.location.reload();
        return new Promise(() => {}); // la página ya se está yendo
      }
    } catch (_) { /* aún está cerrado */ }
  }
  throw new Error("El programa no ha vuelto a abrirse. Cierra la ventana negra y ábrelo otra vez.");
}
if (sessionStorage.getItem("terminos")) {
  $("#terminos").value = sessionStorage.getItem("terminos");
  sessionStorage.removeItem("terminos");
}

refrescar();
comprobarVersion();
setInterval(comprobarVersion, 6 * 3600 * 1000); // por si se deja abierto varios días
