// Transcriptor de vistas: interfaz en el navegador. Habla solo con el programa local.
"use strict";

const TOKEN = document.querySelector('meta[name="token"]').content;
const COLORES = ["#1E5A66", "#A0522D", "#5B6B2F", "#7A3E6B", "#2F5D8A", "#8A6D1E", "#3F7F6E", "#8C3B3B",
                 "#4E4E8A", "#6B6B6B"];
const $ = (selector) => document.querySelector(selector);

const estado = {
  subidas: [],        // subidas en curso: {clave, nombre, porcentaje, error}
  vista: null,        // transcripción abierta
  sonando: -1,
  sondeo: null,
};

// --- Utilidades -------------------------------------------------------------------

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
  const total = Math.floor(segundos);
  const h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60), s = total % 60;
  return [h, m, s].map((n) => String(n).padStart(2, "0")).join(":");
}

function minutos(segundos) {
  const m = Math.floor(segundos / 60), s = segundos % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function color(n) {
  return n == null ? "#9AA0A2" : COLORES[(n - 1) % COLORES.length];
}

let temporizadorMensaje;
function avisar(texto, esError = false) {
  const caja = $("#mensaje");
  caja.textContent = texto;
  caja.classList.toggle("mensaje--error", esError);
  caja.hidden = false;
  clearTimeout(temporizadorMensaje);
  temporizadorMensaje = setTimeout(() => { caja.hidden = true; }, esError ? 9000 : 4000);
}

// --- Clave --------------------------------------------------------------------------

function abrirClave() {
  $("#error-clave").textContent = "";
  $("#clave").value = "";
  $("#dialogo-clave").showModal();
}

$("#boton-clave").addEventListener("click", abrirClave);
$("#poner-clave").addEventListener("click", abrirClave);
$("#cancelar-clave").addEventListener("click", () => $("#dialogo-clave").close());
$("#form-clave").addEventListener("submit", async (evento) => {
  evento.preventDefault();
  try {
    await api("clave", { metodo: "POST", datos: { clave: $("#clave").value } });
    $("#dialogo-clave").close();
    avisar("Clave guardada en este ordenador.");
    refrescar();
  } catch (error) {
    $("#error-clave").textContent = error.message;
  }
});

// --- Opciones -------------------------------------------------------------------------

function opciones() {
  const motor = $("#motor").value;
  return {
    terminos: $("#terminos").value,
    motor: motor === "local" ? "local" : "deepgram",
    servidor: motor === "deepgram-us" ? "us" : "eu",
    permitir_mejora: !$("#excluir").checked,
    realzar: $("#realzar").checked,
    hablantes: $("#hablantes").value,
  };
}

$("#motor").addEventListener("change", () => {
  const local = $("#motor").value === "local";
  $("#campo-hablantes").hidden = !local;
  $("#casilla-mejora").hidden = local;
});

// --- Subida -------------------------------------------------------------------------

const zona = $("#zona");
["dragenter", "dragover"].forEach((tipo) => zona.addEventListener(tipo, (e) => {
  e.preventDefault();
  zona.classList.add("zona--encima");
}));
["dragleave", "drop"].forEach((tipo) => zona.addEventListener(tipo, () => zona.classList.remove("zona--encima")));
zona.addEventListener("drop", (e) => {
  e.preventDefault();
  subirVarios(e.dataTransfer.files);
});
// Soltar fuera de la zona no debe abrir el vídeo en el navegador.
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => e.preventDefault());
$("#archivos").addEventListener("change", (e) => {
  subirVarios(e.target.files);
  e.target.value = "";
});
zona.addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("#archivos").click(); }
});

let colaSubidas = Promise.resolve();
function subirVarios(archivos) {
  const elegidas = opciones();
  for (const archivo of archivos) {
    const subida = { clave: Math.random().toString(36).slice(2), nombre: archivo.name, porcentaje: 0, error: "" };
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

// --- Lista ----------------------------------------------------------------------------

let ultimoEstado = { trabajos: [] };

async function refrescar() {
  try {
    ultimoEstado = await api("estado");
  } catch (error) {
    avisar("No hay conexión con el programa. ¿Has cerrado su ventana?", true);
    return;
  }
  $("#aviso-clave").hidden = ultimoEstado.clave || $("#motor").value === "local";
  $("#boton-clave").textContent = ultimoEstado.clave ? "Clave de Deepgram ✓" : "Clave de Deepgram";
  $("#carpeta").textContent = "Las transcripciones y sus documentos se guardan en " + ultimoEstado.carpeta;
  pintarLista();
  const activos = estado.subidas.length || ultimoEstado.trabajos.some((t) => !["lista", "error"].includes(t.estado));
  clearTimeout(estado.sondeo);
  if (activos && !$("#inicio").hidden) estado.sondeo = setTimeout(refrescar, 1500);
}

function textoEstado(t) {
  const tiempo = ` <small>(${minutos(t.segundos)})</small>`;
  switch (t.estado) {
    case "subiendo": return `<span class="girando">Recibiendo el archivo…</span>`;
    case "en cola": return "En espera";
    case "extrayendo": return `<span class="girando">Extrayendo el sonido…</span>${tiempo}`;
    case "transcribiendo": return `<span class="girando">${escapar(t.mensaje || "Transcribiendo…")}</span>${tiempo}`;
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
    if (t.estado === "lista") {
      derecha = `<button type="button" class="boton boton--peque" data-abrir="${escapar(t.id)}">Abrir</button>`;
    } else if (t.estado === "error") {
      derecha = `<span class="lista__estado lista__estado--error">${escapar(t.mensaje)}</span>
                 <button type="button" class="boton boton--texto boton--peque" data-reintentar="${escapar(t.id)}">Reintentar</button>`;
    } else {
      derecha = `<span class="lista__estado">${textoEstado(t)}</span>`;
    }
    filas.push(`<li><span class="lista__nombre">${escapar(t.nombre)}</span>${derecha}</li>`);
  }
  $("#lista").innerHTML = filas.join("") ||
    `<li class="lista__vacia">Aún no hay ninguna. Arrastra un vídeo a la zona de arriba.</li>`;
}

$("#lista").addEventListener("click", async (e) => {
  const abrir = e.target.closest("[data-abrir]");
  const reintentar = e.target.closest("[data-reintentar]");
  if (abrir) abrirEditor(abrir.dataset.abrir);
  if (reintentar) {
    try { await api("reintentar/" + encodeURIComponent(reintentar.dataset.reintentar), { metodo: "POST" }); }
    catch (error) { avisar(error.message, true); }
    refrescar();
  }
});

// --- Editor ---------------------------------------------------------------------------

async function abrirEditor(id) {
  try {
    estado.vista = await api("transcripcion/" + encodeURIComponent(id));
  } catch (error) {
    avisar(error.message, true);
    return;
  }
  $("#inicio").hidden = true;
  $("#editor").hidden = false;
  const audio = $("#audio");
  audio.src = `/api/audio/${encodeURIComponent(id)}?t=${encodeURIComponent(TOKEN)}`;
  audio.hidden = !estado.vista.audio;
  pintarEditor();
  window.scrollTo(0, 0);
}

$("#volver").addEventListener("click", () => {
  $("#audio").pause();
  $("#editor").hidden = true;
  $("#inicio").hidden = false;
  estado.vista = null;
  refrescar();
});

function opcionesHablante(actual) {
  const v = estado.vista;
  const lista = v.hablantes.map((h) =>
    `<option value="${h.n}"${h.n === actual ? " selected" : ""}>${escapar(h.nombre)}</option>`);
  if (actual == null) lista.unshift(`<option value="" selected disabled>Sin identificar</option>`);
  lista.push(`<option value="nuevo">Otra persona…</option>`);
  return lista.join("");
}

function pintarEditor() {
  pintarHablantes();
  pintarTexto();
}

function pintarHablantes() {
  const v = estado.vista;
  const primera = {};
  v.intervenciones.forEach((it) => { if (!(it.h in primera)) primera[it.h] = it.inicio; });
  $("#hablantes-lista").innerHTML = v.hablantes.map((h) => `
    <li style="--color:${color(h.n)}">
      <span class="chip"></span>
      <input type="text" value="${h.propio ? escapar(h.nombre) : ""}" placeholder="Hablante ${h.n}"
             data-nombre="${h.n}" aria-label="Nombre del hablante ${h.n}" maxlength="80">
      <button type="button" class="hora" data-desde="${primera[h.n] ?? 0}" title="Oír su primera intervención">▶</button>
      <small>${h.palabras} pal.</small>
    </li>`).join("");
}

function pintarTexto() {
  const v = estado.vista;
  $("#titulo").textContent = v.origen;
  $("#ficha").textContent = `Duración ${reloj(v.duracion)} · ${v.hablantes.length} hablantes · ${v.modelo}`;
  $("#deshacer").disabled = !v.deshacer;
  $("#texto").innerHTML = v.intervenciones.map((it, k) => {
    const palabras = it.palabras.map(([texto, dudosa], j) =>
      `<span data-i="${it.desde + j}"${dudosa ? ' class="duda"' : ""}>${escapar(texto)}</span>`).join(" ");
    return `<article class="turno" data-k="${k}" style="--color:${color(it.h)};--color-texto:${color(it.h)}">
      <div class="turno__cabecera">
        <button type="button" class="hora" data-desde="${it.inicio}" title="Escuchar desde aquí">▶ ${reloj(it.inicio)}</button>
        <select data-k="${k}" aria-label="Quién habla">${opcionesHablante(it.h)}</select>
      </div>
      <p class="turno__texto">${palabras}</p>
    </article>`;
  }).join("");
  estado.sonando = -1;
}

async function editar(orden) {
  const desplazamiento = window.scrollY;
  try {
    const antes = estado.vista.hablantes.map((h) => h.n).join();
    estado.vista = await api("transcripcion/" + encodeURIComponent(estado.vista.id), { metodo: "POST", datos: orden });
    // Al poner un nombre no se redibujan las casillas, para no quitarte el cursor de la siguiente.
    const mismos = estado.vista.hablantes.map((h) => h.n).join() === antes;
    if (orden.op === "nombre" && mismos) pintarTexto(); else pintarEditor();
    window.scrollTo(0, desplazamiento);
  } catch (error) {
    avisar(error.message, true);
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

$("#deshacer").addEventListener("click", () => editar({ op: "deshacer" }));
$("#ajustar").addEventListener("click", async () => {
  const antes = JSON.stringify(estado.vista.intervenciones.map((it) => [it.h, it.palabras.length]));
  await editar({ op: "ajustar" });
  const igual = JSON.stringify(estado.vista.intervenciones.map((it) => [it.h, it.palabras.length])) === antes;
  avisar(igual ? "No había nada que ajustar." : "Ajuste aplicado. Si algo no te convence, pulsa «Deshacer».");
});

document.addEventListener("click", (e) => {
  const hora = e.target.closest(".hora[data-desde]");
  if (hora) escuchar(Number(hora.dataset.desde));
});

function escuchar(segundo) {
  const audio = $("#audio");
  audio.currentTime = Math.max(0, segundo - 0.3);
  audio.play().catch(() => avisar("No se puede reproducir el sonido en este navegador.", true));
}

// Menú de palabra: de quién es esta frase, o desde / hasta esta palabra.
const menu = $("#menu");
const cierraFrase = (t) => /[.?!…]["'»)]*$/.test(t);
const abreFrase = (t) => /^[¿¡]/.test(t);
let alcance = "frase";

function tramoDe(it, i, tipo) {
  const primero = it.desde, ultimo = it.desde + it.palabras.length - 1;
  const texto = (n) => it.palabras[n - it.desde][0];
  if (tipo === "desde") return [i, ultimo];
  if (tipo === "hasta") return [primero, i];
  let a = i, b = i;
  while (a > primero && !cierraFrase(texto(a - 1)) && !abreFrase(texto(a))) a--;
  while (b < ultimo && !cierraFrase(texto(b)) && !abreFrase(texto(b + 1))) b++;
  return [a, b];
}

function pintarMenu() {
  const it = estado.vista.intervenciones[Number(menu.dataset.k)];
  const i = Number(menu.dataset.i);
  const [a, b] = tramoDe(it, i, alcance);
  menu.dataset.desde = a;
  menu.dataset.hasta = b;
  const fragmento = it.palabras.slice(a - it.desde, b - it.desde + 1).map((p) => p[0]).join(" ");
  const corto = fragmento.length > 90 ? fragmento.slice(0, 40) + " … " + fragmento.slice(-40) : fragmento;
  const palabra = it.palabras[i - it.desde][0];
  const otros = estado.vista.hablantes.filter((h) => h.n !== it.h);
  const opcion = (valor, texto) =>
    `<button type="button" class="alcance${alcance === valor ? " alcance--activo" : ""}" data-alcance="${valor}"
       aria-pressed="${alcance === valor}">${texto}</button>`;
  menu.innerHTML = `
    <button type="button" data-oir="${it.palabras[i - it.desde][2]}">▶ Escuchar desde «${escapar(palabra)}»</button>
    <hr>
    <div class="alcances" role="group" aria-label="Qué cambiar">
      ${opcion("frase", "Esta frase")}${opcion("desde", "Desde aquí")}${opcion("hasta", "Hasta aquí")}
    </div>
    <p class="fragmento">«${escapar(corto)}»</p>
    <p>lo dice:</p>
    ${otros.map((h) => `<button type="button" data-asignar="${h.n}">
        <span class="chip" style="--color:${color(h.n)}"></span>${escapar(h.nombre)}</button>`).join("")}
    <button type="button" data-asignar="nuevo"><span class="chip" style="--color:#9AA0A2"></span>Otra persona</button>`;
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
  const cabeAbajo = caja.bottom + 4 + menu.offsetHeight <= window.innerHeight;
  const arriba = caja.top - 4 - menu.offsetHeight;
  menu.style.top = window.scrollY + (cabeAbajo || arriba < 0 ? caja.bottom + 4 : arriba) + "px";
  menu.querySelector(".alcance--activo").focus();
  e.stopPropagation();
});

menu.addEventListener("click", (e) => {
  const cambio = e.target.closest("[data-alcance]");
  if (cambio) {
    alcance = cambio.dataset.alcance;
    pintarMenu();
    menu.querySelector(".alcance--activo").focus();
    e.stopPropagation();
    return;
  }
  const oir = e.target.closest("[data-oir]");
  const asignar = e.target.closest("[data-asignar]");
  if (oir) escuchar(Number(oir.dataset.oir));
  if (asignar) {
    const valor = asignar.dataset.asignar;
    editar({ op: "asignar", desde: Number(menu.dataset.desde), hasta: Number(menu.dataset.hasta),
             hablante: valor === "nuevo" ? "nuevo" : Number(valor) });
  }
  menu.hidden = true;
  e.stopPropagation();
});
document.addEventListener("click", (e) => { if (!menu.contains(e.target)) menu.hidden = true; });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") menu.hidden = true; });

// Resalta la intervención que se está oyendo.
$("#audio").addEventListener("timeupdate", () => {
  const v = estado.vista;
  if (!v) return;
  const t = $("#audio").currentTime;
  let bajo = 0, alto = v.intervenciones.length - 1, encontrado = -1;
  while (bajo <= alto) {
    const medio = (bajo + alto) >> 1;
    if (v.intervenciones[medio].inicio <= t) { encontrado = medio; bajo = medio + 1; } else { alto = medio - 1; }
  }
  if (encontrado === estado.sonando) return;
  document.querySelector(`.turno[data-k="${estado.sonando}"]`)?.classList.remove("turno--sonando");
  document.querySelector(`.turno[data-k="${encontrado}"]`)?.classList.add("turno--sonando");
  estado.sonando = encontrado;
});

$("#word").addEventListener("click", async () => {
  const id = estado.vista.id;
  try {
    await api("documentos/" + encodeURIComponent(id), { metodo: "POST" });
    window.location.href = `/api/archivo/${encodeURIComponent(id)}/docx?t=${encodeURIComponent(TOKEN)}`;
    avisar("Word generado. También está en la carpeta de la transcripción.");
  } catch (error) {
    avisar(error.message, true);
  }
});

$("#abrir").addEventListener("click", async () => {
  try { await api("abrir/" + encodeURIComponent(estado.vista.id), { metodo: "POST" }); }
  catch (error) { avisar(error.message, true); }
});

refrescar();
