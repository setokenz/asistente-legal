<a href="https://asistentelegal.si"><img src="img/banner.png" alt="Asistente Legal: aplicaciones hechas por abogados para el trabajo de cada día" width="100%"></a>

## FirmaWord

**Firma rápida de documentos y escritos.** Es un botón que se añade a Word (un complemento): convierte el Word a PDF conservando sus fuentes y abre el panel de firma con tu certificado digital. Solo para Windows.

<a href="https://github.com/setokenz/asistente-legal/releases/latest/download/FirmaWord-windows-x64.zip"><img src="img/boton-descarga.png" alt="Descargar FirmaWord" width="270"></a>

### Instalación

1. Descomprime el ZIP en cualquier carpeta.
2. Cierra Word y haz doble clic en **Instalar.cmd**.
3. Abre Word: el botón **Firmar PDF** está en la pestaña Inicio.

> [!NOTE]
> Si Windows muestra «Windows protegió su PC», pulsa «Más información» y «Ejecutar de todas formas»: el programa no está firmado con un certificado de editor.

Cómo funciona, paso a paso: [asistentelegal.si/firmaword](https://asistentelegal.si/firmaword/)

### Para desarrolladores

Requiere el SDK de .NET 10. Con Word cerrado:

```powershell
dotnet publish src\FirmaWord\FirmaWord.csproj -c Release -r win-x64 --self-contained true -o paquete
dotnet build src\FirmaWord.Boton\FirmaWord.Boton.csproj -c Release
Copy-Item src\FirmaWord.Boton\bin\Release\net48\FirmaWordBoton.dll paquete\
.\scripts\instalar.ps1 -Origen .\paquete
```

Licencia [AGPL-3.0](../LICENSE). La firma usa [iText](https://itextpdf.com), también AGPL.

## Transcriptor de vistas

**Del vídeo de la vista a un Word con quién dice qué y en qué minuto.** Acepta MP4 y MKV, identifica a cada hablante y resalta las palabras dudosas para cotejarlas con la grabación. Funciona con Deepgram o, sin que la grabación salga del ordenador, con un motor de código abierto. En desarrollo.

Instrucciones: [src/transcriptor](../src/transcriptor/README.md)

<a href="https://tacticalegal.pro"><img src="img/pie.png" alt="Una iniciativa de Táctica Legal, abogados · tacticalegal.pro · asistentelegal.si" width="100%"></a>
