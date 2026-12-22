<a href="https://asistentelegal.si/fastsign/"><img src="docs/img/banner-fastsign.png" alt="FastSign: the fastest way to e-sign a Word document" width="100%"></a>

## FastSign

**The fastest way to e-sign a Word document.** FastSign is a Word add-in that turns your document into a PDF in one click, with its fonts and layout preserved, and signs it with your digital certificate. Windows only.

Three clicks, from Word to a signed PDF:

1. Click **Firmar PDF** on Word's Home tab. The document opens as a PDF, already on its last page.
2. Click where the signature goes.
3. Click **Firmar y guardar**. The signed PDF is saved to your Downloads folder.

<a href="https://github.com/setokenz/asistente-legal/releases/latest/download/FastSign-Instalar.exe"><img src="docs/img/download-fastsign.png" alt="Download FastSign" width="270"></a>

### Features

- **Faithful PDF.** Word itself does the conversion, so fonts are embedded and the layout does not move.
- **Your own certificate.** FastSign signs with any certificate in the Windows certificate store, smart cards included. The private key never leaves the store.
- **Standard signatures.** PAdES signatures that Adobe Reader and other validators can verify.
- **Sign every page.** One electronic signature, shown in full where you click, plus a mark in the left margin of every other page. The signature covers the whole document, marks included.
- **Jump to the end.** A toolbar button (or the End key) takes you to the last page, where signatures usually go.
- **One-click updates.** When a new version is out, FastSign offers to install it. The download is checked against the fingerprint GitHub publishes before anything is installed.
- **Signature profiles.** Keep several profiles, each with its own certificate, stamp text, image (or none) and pages setting. Handy when you sign in your own name and also on behalf of a company.
- **Your signature, your way.** Optional signature image and editable text, with `{nombre}`, `{fecha}`, `{nif}` and `{emisor}` placeholders.

The app's interface is in Spanish.

FastSign was previously called FirmaWord. If FirmaWord is installed, the installer removes it first and FastSign picks up its settings (certificate, signature image and text) the first time it opens.

### Install

1. Open the download, **FastSign-Instalar.exe**.
2. Click **Instalar**. If Word is open, the installer asks you to close it and then carries on by itself.
3. Open Word: the **Firmar PDF** button is on the Home tab.

No administrator rights needed. To remove it, use Windows Settings > Apps.

> [!NOTE]
> If Windows shows "Windows protected your PC", choose "More info" and then "Run anyway". The program is not signed with a publisher certificate.

A step-by-step walkthrough (in Spanish): [asistentelegal.si/fastsign](https://asistentelegal.si/fastsign/)

### For developers

You need the .NET 10 SDK. From `apps\fastsign`, with Word closed:

```powershell
.\scripts\empaquetar.ps1
.\paquete\FastSign-Instalar.exe
```

`empaquetar.ps1` builds the two files attached to each release: the installer, and the ZIP that one-click updates download. `probar-instalador.ps1` installs, uninstalls and updates for real on your machine.

The end-to-end tests need Windows and Word:

```powershell
dotnet run --project tests\FastSign.Pruebas
```

### License

[AGPL-3.0](../../LICENSE). Signing uses [iText](https://itextpdf.com), which is also AGPL.

FastSign is a courtesy tool from [Táctica Legal](https://tacticalegal.pro), a Spanish law firm, and part of [Asistente Legal](https://asistentelegal.si): apps made by lawyers for everyday legal work.
