# Servidor MCP de plazos, servido por HTTP en el puerto 8765.
FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
# Copia local de los festivos descargados; se regenera sola si se pierde.
ENV PLAZOS_DATOS=/datos
RUN useradd --create-home plazos && mkdir /datos && chown plazos /datos
USER plazos
EXPOSE 8765
CMD ["plazos-mcp", "--http", "--host", "0.0.0.0", "--port", "8765"]
