using System.Security.Cryptography.X509Certificates;

namespace FastSign;

/// <summary>Un certificado candidato, con el texto que se muestra en el desplegable.</summary>
public sealed record Candidato(X509Certificate2 Certificado, string Emisor)
{
    public string Nombre => TextoSello.NombreSinNif(Certificado);

    /// <summary>Empresa a la que representa el titular, o vacío si firma en nombre propio.</summary>
    public string Empresa => TextoSello.Empresa(Certificado);

    public override string ToString() =>
        (Empresa.Length > 0 ? $"{Empresa} ({Nombre})" : Nombre) + $" — {Emisor}";
}

/// <summary>Busca en el almacén de Windows los certificados con los que se puede firmar.</summary>
public static class CertificateSelector
{
    private const string OidServidorWeb = "1.3.6.1.5.5.7.3.1";

    public static List<Candidato> Buscar(AppConfig cfg)
    {
        using var almacen = new X509Store(StoreName.My, StoreLocation.CurrentUser);
        almacen.Open(OpenFlags.ReadOnly | OpenFlags.OpenExistingOnly);
        return Elegir(almacen.Certificates, cfg);
    }

    /// <summary>
    /// Deja los certificados de firma vigentes, sean de quien sean. El titular y los emisores de la
    /// configuración solo deciden cuáles salen primero: nunca ocultan los demás.
    /// </summary>
    public static List<Candidato> Elegir(IEnumerable<X509Certificate2> certificados, AppConfig cfg)
    {
        var ahora = DateTime.Now;
        return certificados
            .Where(c => c.HasPrivateKey && c.NotBefore <= ahora && c.NotAfter >= ahora && SirveParaFirmar(c))
            .Select(c => new Candidato(c, c.GetNameInfo(X509NameType.SimpleName, true)))
            .OrderByDescending(c => Contiene(c.Emisor, cfg.EmisorPredeterminado))
            .ThenByDescending(c => Contiene(c.Certificado.Subject, cfg.TitularContiene))
            .ThenByDescending(c => cfg.EmisoresAdmitidos.Any(e => Contiene(c.Emisor, e)))
            .ThenByDescending(c => Contiene(c.Emisor, cfg.UltimoEmisor))
            .ThenByDescending(c => c.Certificado.NotAfter)
            .ToList();
    }

    /// <summary>Las configuraciones antiguas guardan el emisor abreviado («FNMT»): basta con que lo contenga.</summary>
    public static bool Contiene(string texto, string buscado) =>
        buscado.Length > 0 && texto.Contains(buscado, StringComparison.OrdinalIgnoreCase);

    /// <summary>
    /// Descarta los certificados que Windows y otros programas guardan en el mismo almacén para
    /// identificar el equipo o cifrar conexiones, que no son de ninguna persona ni empresa.
    /// </summary>
    private static bool SirveParaFirmar(X509Certificate2 cert)
    {
        var uso = cert.Extensions.OfType<X509KeyUsageExtension>().FirstOrDefault()?.KeyUsages;
        if (uso is { } u)
        {
            if ((u & X509KeyUsageFlags.NonRepudiation) != 0) return true; // Expresamente de firma.
            if ((u & X509KeyUsageFlags.DigitalSignature) == 0) return false;
        }

        bool deServidor = cert.Extensions.OfType<X509EnhancedKeyUsageExtension>()
            .Any(e => e.EnhancedKeyUsages[OidServidorWeb] is not null);
        bool autofirmado = cert.Subject == cert.Issuer;
        bool deEquipo = Guid.TryParse(cert.GetNameInfo(X509NameType.SimpleName, false), out _);
        return !deServidor && !autofirmado && !deEquipo;
    }
}
