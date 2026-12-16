# FirmaWord

Firma en PDF, con certificado digital, el documento que tienes abierto en Word. Un botón en la cinta de Word convierte el documento a PDF conservando sus fuentes y su aspecto, lo muestra para revisarlo y lo firma con el certificado que elijas, con una firma visible que tú diseñas.

Una herramienta de cortesía de **Táctica Legal**, abogados.
[tacticalegal.pro](https://tacticalegal.pro) · [asistentelegal.si](https://asistentelegal.si)

## Qué hace

1. Pulsas **Firmar PDF** en la pestaña Inicio de Word.
2. Word exporta el documento a PDF, con las fuentes incrustadas.
3. Se abre un visor con todas las páginas para comprobar que el escrito ha quedado bien.
4. Haces clic en el punto del documento donde quieres la firma. Una vista previa te enseña cómo quedará.
5. Eliges el certificado y pulsas **Firmar y guardar**.
6. El PDF firmado se guarda en Descargas y se abre la carpeta con el archivo seleccionado.

Funciona con cualquier documento abierto en Word, también con los que abre un gestor documental en una carpeta temporal.

## Características

- **Firma PAdES** con los certificados del almacén de Windows, incluidos los de tarjeta. La clave privada no sale del almacén: el PIN, si lo hay, lo pide Windows o la tarjeta.
- **Firma visible a tu gusto**: imagen propia (PNG o JPG), texto editable y posición elegida con un clic.
- **Texto con marcadores**: `{nombre}`, `{fecha}`, `{nif}` y `{emisor}`. El nombre sale sin el NIF salvo que pongas `{nif}`.
- **Certificado predeterminado**: marca «Usar siempre este certificado» y se preseleccionará en adelante.
- **Sello de tiempo** opcional, indicando la URL de una autoridad de sellado.
- **PDF/A** opcional al exportar desde Word.

## Requisitos

- Windows 10 o Windows 11 de 64 bits.
- Microsoft Word de escritorio.
- Un certificado de firma instalado en el almacén de Windows.
- Para compilar: SDK de .NET 10.

## Compilar e instalar

Con Word cerrado, desde la raíz del proyecto:

```powershell
dotnet publish src\FirmaWord\FirmaWord.csproj -c Release -r win-x64 --self-contained true -o paquete
dotnet build src\FirmaWord.Boton\FirmaWord.Boton.csproj -c Release
Copy-Item src\FirmaWord.Boton\bin\Release\net48\FirmaWordBoton.dll paquete\
.\scripts\instalar.ps1 -Origen .\paquete
```

El script copia el programa a `%USERPROFILE%\FirmaWord` y registra el botón de Word solo para el usuario actual, sin permisos de administrador.

Para comprobar que Word carga el botón:

```powershell
.\scripts\comprobar.ps1
```

## Configuración

Lo habitual se ajusta desde la propia ventana de firma. El resto está en `%APPDATA%\FirmaWord\config.json`:

| Ajuste | Para qué sirve |
|---|---|
| `TitularContiene` | Muestra solo los certificados cuyo titular contenga ese texto. Vacío: todos. |
| `EmisoresAdmitidos` | Muestra solo los certificados de esos emisores. Vacío: todos. |
| `AnchoFirma`, `AltoFirma` | Tamaño del recuadro de firma, en puntos PDF. |
| `TamanoLetra` | Tamaño del texto de la firma. |
| `Motivo`, `Lugar` | Datos opcionales que se guardan dentro de la firma. |
| `UrlSelloTiempo` | URL de la autoridad de sellado de tiempo. Vacío: sin sello. |
| `PdfA` | `true` para exportar desde Word en PDF/A. |

## Estructura

| Carpeta | Contenido |
|---|---|
| `src/FirmaWord` | El firmador: visor, selección de certificado y firma (.NET 10, WPF). |
| `src/FirmaWord.Boton` | El complemento que pone el botón en la cinta de Word (.NET Framework 4.8). |
| `tests/FirmaWord.Pruebas` | Prueba de extremo a extremo con un certificado ficticio creado en memoria. |
| `scripts` | Instalación y comprobaciones. |

## Pruebas

Con Word cerrado:

```powershell
dotnet run --project tests\FirmaWord.Pruebas -c Release
```

La prueba abre Word, exporta un documento de ejemplo, comprueba que las fuentes quedan incrustadas, firma con y sin imagen y valida las firmas. No usa ningún certificado real.

## Dependencias y licencia

Este proyecto se publica bajo la licencia [AGPL-3.0](../LICENSE).

La firma se hace con [iText](https://itextpdf.com), que también se distribuye bajo AGPL. Tenlo en cuenta si redistribuyes o modificas este proyecto.
