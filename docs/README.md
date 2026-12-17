<a href="https://asistentelegal.si/fastsign/"><img src="img/banner-fastsign.png" alt="FastSign: the fastest way to e-sign a Word document" width="100%"></a>

## FastSign

**The fastest way to e-sign a Word document.** FastSign is a Word add-in that turns your document into a PDF in one click, with its fonts and layout preserved, and signs it with your digital certificate. Windows only.

Three clicks, from Word to a signed PDF:

1. Click **Firmar PDF** on Word's Home tab. The document opens as a PDF, already on its last page.
2. Click where the signature goes.
3. Click **Firmar y guardar**. The signed PDF is saved to your Downloads folder.

<a href="https://github.com/setokenz/asistente-legal/releases/latest/download/FirmaWord-windows-x64.zip"><img src="img/download-fastsign.png" alt="Download FastSign" width="270"></a>

### Features

- **Faithful PDF.** Word itself does the conversion, so fonts are embedded and the layout does not move.
- **Your own certificate.** FastSign signs with any certificate in the Windows certificate store, smart cards included. The private key never leaves the store.
- **Standard signatures.** PAdES signatures that Adobe Reader and other validators can verify.
- **Sign every page.** One electronic signature, shown in full where you click, plus a mark in the left margin of every other page. The signature covers the whole document, marks included.
- **Jump to the end.** A toolbar button (or the End key) takes you to the last page, where signatures usually go.
- **Your signature, your way.** Optional signature image and editable text, with `{nombre}`, `{fecha}`, `{nif}` and `{emisor}` placeholders.

The app's interface is in Spanish. FastSign was previously called FirmaWord, and some file and folder names still use that name so that existing installations keep working.

### Install

1. Unzip the download into any folder.
2. Close Word and double-click **Instalar.cmd**.
3. Open Word: the **Firmar PDF** button is on the Home tab.

> [!NOTE]
> If Windows shows "Windows protected your PC", choose "More info" and then "Run anyway". The program is not signed with a publisher certificate.

A step-by-step walkthrough (in Spanish): [asistentelegal.si/fastsign](https://asistentelegal.si/fastsign/)

### For developers

You need the .NET 10 SDK. With Word closed:

```powershell
dotnet publish src\FirmaWord\FirmaWord.csproj -c Release -r win-x64 --self-contained true -o paquete
dotnet build src\FirmaWord.Boton\FirmaWord.Boton.csproj -c Release
Copy-Item src\FirmaWord.Boton\bin\Release\net48\FirmaWordBoton.dll paquete\
.\scripts\instalar.ps1 -Origen .\paquete
```

### License

[AGPL-3.0](../LICENSE). Signing uses [iText](https://itextpdf.com), which is also AGPL.

FastSign is a courtesy tool from [Táctica Legal](https://tacticalegal.pro), a Spanish law firm, and part of [Asistente Legal](https://asistentelegal.si): apps made by lawyers for everyday legal work.
