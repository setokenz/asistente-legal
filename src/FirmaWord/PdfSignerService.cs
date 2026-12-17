using System.IO;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using iText.Bouncycastle.X509;
using iText.Commons.Bouncycastle.Cert;
using iText.Forms.Form.Element;
using iText.IO.Font.Constants;
using iText.IO.Image;
using iText.Kernel.Colors;
using iText.Kernel.Font;
using iText.Kernel.Geom;
using iText.Kernel.Pdf;
using iText.Kernel.Pdf.Canvas;
using iText.Signatures;
using Org.BouncyCastle.X509;

namespace FirmaWord;

/// <summary>Posición de la firma visible, en puntos PDF con origen abajo a la izquierda.</summary>
public sealed record PosicionFirma(int Pagina, float X, float Y, float Ancho, float Alto);

/// <summary>Firma un PDF en formato PAdES con un certificado del almacén de Windows.</summary>
public static class PdfSignerService
{
    // Medidas de la rúbrica del margen, en puntos PDF. La ventana usa las mismas para la vista previa.
    /// <summary>Distancia del borde izquierdo de la página al eje de la rúbrica.</summary>
    public const float MargenRubrica = 20f;
    public const float LetraRubrica = 7f;
    public const float AltoImagenRubrica = 16f;
    public const float AnchoMaximoImagenRubrica = 48f;
    public const float SeparacionRubrica = 5f;

    /// <param name="todasLasPaginas">
    /// Además de la firma visible en su página, pone una rúbrica en el margen de las demás.
    /// Sigue habiendo una única firma electrónica, que cubre el documento entero con sus rúbricas.
    /// </param>
    public static void Firmar(string origen, string destino, X509Certificate2 cert,
        PosicionFirma posicion, AppConfig cfg, bool incluirImagen, bool todasLasPaginas = false)
    {
        string texto = TextoSello.Componer(cfg.TextoFirma, cert);

        var apariencia = new SignatureFieldAppearance(SignerProperties.IGNORED_ID);
        string? imagen = incluirImagen ? cfg.RutaImagen() : null;
        if (imagen is not null)
            apariencia.SetContent(texto, ImageDataFactory.Create(imagen));
        else
            apariencia.SetContent(texto);
        apariencia.SetFontSize(cfg.TamanoLetra);

        var propiedades = new SignerProperties()
            .SetFieldName("Firma_" + DateTime.Now.ToString("yyyyMMddHHmmss"))
            .SetPageNumber(posicion.Pagina)
            .SetPageRect(new Rectangle(posicion.X, posicion.Y, posicion.Ancho, posicion.Alto))
            .SetSignatureAppearance(apariencia);
        if (!string.IsNullOrWhiteSpace(cfg.Motivo)) propiedades.SetReason(cfg.Motivo);
        if (!string.IsNullOrWhiteSpace(cfg.Lugar)) propiedades.SetLocation(cfg.Lugar);

        ITSAClient? selloTiempo = string.IsNullOrWhiteSpace(cfg.UrlSelloTiempo)
            ? null
            : new TSAClientBouncyCastle(cfg.UrlSelloTiempo);

        try
        {
            using var lector = todasLasPaginas
                ? new PdfReader(new MemoryStream(Rubricar(origen, cert, posicion.Pagina, cfg, imagen)))
                : new PdfReader(origen);
            using var salida = new FileStream(destino, FileMode.Create, FileAccess.ReadWrite);
            var firmador = new PdfSigner(lector, salida, new StampingProperties().UseAppendMode());
            firmador.SetSignerProperties(propiedades);
            firmador.SignDetached(new FirmaAlmacenWindows(cert), ConstruirCadena(cert),
                null, null, selloTiempo, 0, PdfSigner.CryptoStandard.CADES);
        }
        catch
        {
            // No dejar un PDF a medio firmar en Descargas.
            try { File.Delete(destino); } catch (IOException) { }
            throw;
        }
    }

    /// <summary>
    /// Devuelve una copia del PDF con la rúbrica dibujada en el margen izquierdo de todas las
    /// páginas menos la de la firma. Se hace antes de firmar: así la firma también las protege.
    /// </summary>
    private static byte[] Rubricar(string origen, X509Certificate2 cert, int paginaFirma,
        AppConfig cfg, string? imagen)
    {
        var memoria = new MemoryStream();
        using (var documento = new PdfDocument(new PdfReader(origen), new PdfWriter(memoria)))
        {
            // Dibujar sobre un PDF ya firmado invalidaría las firmas que tuviera.
            if (new SignatureUtil(documento).GetSignatureNames().Count > 0)
                throw new InvalidOperationException(
                    "Este PDF ya está firmado y no se puede rubricar sin invalidar esa firma. " +
                    "Elige «Solo una página» para añadir la tuya.");

            PdfFont letra = PdfFontFactory.CreateFont(StandardFonts.HELVETICA);
            ImageData? datosImagen = imagen is null ? null : ImageDataFactory.Create(imagen);
            float anchoImagen = datosImagen is null ? 0
                : Math.Min(AnchoMaximoImagenRubrica, AltoImagenRubrica * datosImagen.GetWidth() / datosImagen.GetHeight());
            float altoImagen = datosImagen is null ? 0
                : anchoImagen * datosImagen.GetHeight() / datosImagen.GetWidth();
            float hueco = datosImagen is null ? 0 : anchoImagen + SeparacionRubrica;

            int total = documento.GetNumberOfPages();
            for (int n = 1; n <= total; n++)
            {
                if (n == paginaFirma) continue;
                PdfPage pagina = documento.GetPage(n);
                Rectangle caja = pagina.GetCropBox();
                string texto = TextoSello.Rubrica(cfg.TextoFirma, cert, n, total);
                float largo = hueco + letra.GetWidth(texto, LetraRubrica);

                // Se lee de abajo arriba: el eje X del dibujo apunta hacia lo alto de la página.
                float ejeX = caja.GetLeft() + MargenRubrica;
                float inicioY = caja.GetBottom() + Math.Max(0, (caja.GetHeight() - largo) / 2);
                var lienzo = new PdfCanvas(pagina.NewContentStreamAfter(), pagina.GetResources(), documento);
                lienzo.SaveState().ConcatMatrix(0, 1, -1, 0, ejeX, inicioY);
                if (datosImagen is not null)
                    lienzo.AddImageFittedIntoRectangle(datosImagen,
                        new Rectangle(0, -altoImagen / 2, anchoImagen, altoImagen), false);
                lienzo.BeginText()
                    .SetFontAndSize(letra, LetraRubrica)
                    .SetFillColor(new DeviceGray(0.25f))
                    .MoveText(hueco, -LetraRubrica * 0.35f)
                    .ShowText(texto)
                    .EndText()
                    .RestoreState();
            }
        }
        return memoria.ToArray();
    }

    private static IX509Certificate[] ConstruirCadena(X509Certificate2 cert)
    {
        using var cadena = new X509Chain();
        cadena.ChainPolicy.RevocationMode = X509RevocationMode.NoCheck;
        cadena.Build(cert);

        var analizador = new X509CertificateParser();
        var lista = new List<IX509Certificate>();
        foreach (var elemento in cadena.ChainElements)
            lista.Add(new X509CertificateBC(analizador.ReadCertificate(elemento.Certificate.RawData)));

        if (lista.Count == 0)
            lista.Add(new X509CertificateBC(analizador.ReadCertificate(cert.RawData)));
        return lista.ToArray();
    }

    /// <summary>
    /// Firma con la clave privada tal como la guarda Windows (o la tarjeta).
    /// La clave no sale del almacén; el PIN, si lo hay, lo pide Windows.
    /// </summary>
    private sealed class FirmaAlmacenWindows(X509Certificate2 cert) : IExternalSignature
    {
        public string GetDigestAlgorithmName() => "SHA256";
        public string GetSignatureAlgorithmName() => "RSA";
        public ISignatureMechanismParams? GetSignatureMechanismParameters() => null;

        public byte[] Sign(byte[] mensaje)
        {
            using RSA clave = cert.GetRSAPrivateKey()
                ?? throw new InvalidOperationException("El certificado no tiene una clave RSA utilizable.");
            return clave.SignData(mensaje, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
        }
    }
}
