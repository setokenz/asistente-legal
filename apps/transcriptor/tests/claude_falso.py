"""Un Anthropic de mentira que contesta con su mismo protocolo (respuesta por partes y con citas)."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class ClaudeFalso(BaseHTTPRequestHandler):
    peticiones: list = []
    codigo = 200
    motivo = "end_turn"
    espera = 0.0
    corte = False  # corta la conexión a mitad de respuesta
    seguir = threading.Event()  # si se borra, la respuesta se queda a medias hasta que se active

    seguir.set()

    # La respuesta: (texto, [comienzo de los pasajes que cita]).
    respuesta: list = []

    def do_POST(self):
        cuerpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).peticiones.append({"cabeceras": dict(self.headers), **cuerpo})
        if self.codigo != 200:
            datos = json.dumps({"type": "error", "error": {"type": "error", "message": "Your credit balance is too low"
                                if self.codigo == 400 else "no"}}).encode()
            self.send_response(self.codigo)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(datos)))
            self.end_headers()
            self.wfile.write(datos)
            return
        pasajes = [b["text"] for b in cuerpo["messages"][0]["content"][0]["source"]["content"]]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.enviar("message_start", message={"id": "m", "type": "message", "role": "assistant", "model": cuerpo["model"],
                    "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})
        self.enviar("content_block_start", index=0, content_block={"type": "thinking", "thinking": "", "signature": ""})
        self.enviar("content_block_delta", index=0, delta={"type": "signature_delta", "signature": "x"})
        self.enviar("content_block_stop", index=0)
        time.sleep(self.espera)
        for n, (texto, citados) in enumerate(self.respuesta, 1):
            self.enviar("content_block_start", index=n, content_block={"type": "text", "text": "", "citations": []})
            for comienzo in citados:
                a = comienzo if isinstance(comienzo, int) else next(k for k, p in enumerate(pasajes) if comienzo in p)
                self.enviar("content_block_delta", index=n, delta={"type": "citations_delta", "citation": {
                    "type": "content_block_location", "cited_text": "x", "document_index": 0,
                    "document_title": "Transcripción de la vista", "start_block_index": a, "end_block_index": a + 1}})
            for trozo in (texto[:len(texto) // 2], texto[len(texto) // 2:]):
                self.enviar("content_block_delta", index=n, delta={"type": "text_delta", "text": trozo})
                time.sleep(self.espera / 20)
            self.enviar("content_block_stop", index=n)
            if n == 1:
                self.seguir.wait(10)
                if self.corte:
                    return
        self.enviar("message_delta", delta={"stop_reason": self.motivo, "stop_sequence": None}, usage={"output_tokens": 9})
        self.enviar("message_stop")

    def enviar(self, tipo, **datos):
        try:
            self.wfile.write(f"event: {tipo}\ndata: {json.dumps({'type': tipo, **datos})}\n\n".encode())
            self.wfile.flush()
        except ConnectionError:
            pass

    def log_message(self, *_):
        pass


def arrancar(puerto=0):
    servidor = ThreadingHTTPServer(("127.0.0.1", puerto), ClaudeFalso)
    servidor.daemon_threads = True
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    return servidor
