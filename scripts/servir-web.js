// Servidor local mínimo para revisar la web (src/web/public) en http://127.0.0.1:4173
const http = require('http');
const fs = require('fs');
const path = require('path');

const raiz = path.resolve(__dirname, '..', 'src', 'web', 'public');
const tipos = { '.html': 'text/html; charset=utf-8', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png', '.js': 'text/javascript' };

http.createServer((peticion, respuesta) => {
  const ruta = decodeURIComponent(peticion.url.split('?')[0]);
  const archivo = path.resolve(raiz, '.' + (ruta.endsWith('/') ? ruta + 'index.html' : ruta));
  if (!archivo.startsWith(raiz + path.sep)) { respuesta.writeHead(403).end(); return; }
  fs.readFile(archivo, (error, datos) => {
    if (error) { respuesta.writeHead(404).end('No encontrado'); return; }
    respuesta.writeHead(200, { 'Content-Type': tipos[path.extname(archivo)] || 'application/octet-stream' });
    respuesta.end(datos);
  });
}).listen(4173, '127.0.0.1');
