using System.IO;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using iText.Bouncycastle.X509;
using iText.Commons.Bouncycastle.Cert;
using iText.Forms.Form.Element;
using iText.IO.Image;
using iText.Kernel.Geom;
using iText.Kernel.Pdf;
using iText.Signatures;
using Org.BouncyCastle.X509;

namespace FirmaWord;

/// <summary>Posición de la firma visible, en puntos PDF con origen abajo a la izquierda.</summary>
public sealed record PosicionFirma(int Pagina, float X, float Y, float Ancho, float Alto);

/// <summary>Firma un PDF en formato PAdES con un certificado del almacén de Windows.</summary>
public static class PdfSignerService
{
    public static void Firmar(string origen, string destino, X509Certificate2 cert,
        PosicionFirma posicion, AppConfig cfg, bool incluirImagen)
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
            using var lector = new PdfReader(origen);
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
