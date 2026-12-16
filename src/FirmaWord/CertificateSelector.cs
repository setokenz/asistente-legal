using System.Security.Cryptography.X509Certificates;

namespace FirmaWord;

/// <summary>Un certificado candidato, con el texto que se muestra en el desplegable.</summary>
public sealed record Candidato(X509Certificate2 Certificado, string Emisor)
{
    public string Nombre => TextoSello.NombreSinNif(Certificado);

    public override string ToString() =>
        $"{Emisor} — {Nombre}";
}

/// <summary>Busca en el almacén de Windows los certificados del titular configurado.</summary>
public static class CertificateSelector
{
    public static List<Candidato> Buscar(AppConfig cfg)
    {
        using var almacen = new X509Store(StoreName.My, StoreLocation.CurrentUser);
        almacen.Open(OpenFlags.ReadOnly | OpenFlags.OpenExistingOnly);

        var ahora = DateTime.Now;
        var resultado = new List<Candidato>();

        foreach (var cert in almacen.Certificates)
        {
            if (!cert.HasPrivateKey) continue;
            if (cert.NotBefore > ahora || cert.NotAfter < ahora) continue;
            if (!cert.Subject.Contains(cfg.TitularContiene, StringComparison.OrdinalIgnoreCase)) continue;
            if (!PermiteFirmar(cert)) continue;

            // Sin lista de emisores se admite cualquiera y se muestra su nombre tal cual.
            string emisorCn = cert.GetNameInfo(X509NameType.SimpleName, true);
            string? emisor = cfg.EmisoresAdmitidos.Count == 0
                ? emisorCn
                : cfg.EmisoresAdmitidos.FirstOrDefault(
                    e => emisorCn.Contains(e, StringComparison.OrdinalIgnoreCase));
            if (emisor is null) continue;

            resultado.Add(new Candidato(cert, emisor));
        }

        // Primero el predeterminado; si no hay, el usado la última vez; después, el que caduque más tarde.
        return resultado
            .OrderByDescending(c => c.Emisor.Equals(cfg.EmisorPredeterminado, StringComparison.OrdinalIgnoreCase))
            .ThenByDescending(c => c.Emisor.Equals(cfg.UltimoEmisor, StringComparison.OrdinalIgnoreCase))
            .ThenByDescending(c => c.Certificado.NotAfter)
            .ToList();
    }

    private static bool PermiteFirmar(X509Certificate2 cert)
    {
        foreach (var ext in cert.Extensions)
        {
            if (ext is X509KeyUsageExtension uso)
                return (uso.KeyUsages & (X509KeyUsageFlags.DigitalSignature | X509KeyUsageFlags.NonRepudiation)) != 0;
        }
        return true; // Sin extensión de uso de clave no hay restricción.
    }
}
