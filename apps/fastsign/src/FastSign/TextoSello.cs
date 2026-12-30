using System.Globalization;
using System.Security.Cryptography.X509Certificates;
using System.Text.RegularExpressions;

namespace FastSign;

/// <summary>Compone el texto visible de la firma a partir de la plantilla y del certificado.</summary>
public static partial class TextoSello
{
    private const string OidNombre = "2.5.4.42";      // givenName
    private const string OidApellidos = "2.5.4.4";    // surname
    private const string OidOrganizacion = "2.5.4.10";
    private const string OidNifEmpresa = "2.5.4.97";  // organizationIdentifier: solo en los de representante

    [GeneratedRegex(@"\b\d{8}[A-Za-z]\b")]
    private static partial Regex PatronNif();

    [GeneratedRegex(@"\s*-\s*(NIF\s*:?\s*)?\S+\s*$", RegexOptions.IgnoreCase)]
    private static partial Regex ColaConNif();

    /// <summary>Sustituye {nombre}, {nif}, {emisor} y {fecha} en la plantilla.</summary>
    public static string Componer(string plantilla, X509Certificate2 cert) => plantilla
        .Replace("{nombre}", NombreSinNif(cert))
        .Replace("{nif}", Nif(cert))
        .Replace("{emisor}", cert.GetNameInfo(X509NameType.SimpleName, true))
        .Replace("{fecha}", DateTime.Now.ToString("dd/MM/yyyy HH:mm"));

    /// <summary>
    /// Texto de la rúbrica del margen: el de la firma en una sola línea, más el número de página.
    /// </summary>
    public static string Rubrica(string plantilla, X509Certificate2? cert, int pagina, int total)
    {
        string texto = cert is null ? plantilla : Componer(plantilla, cert);
        var lineas = texto.Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        string unaLinea = string.Join(" ", lineas);
        return (unaLinea.Length == 0 ? "" : unaLinea + " · ") + $"Página {pagina} de {total}";
    }

    /// <summary>Nombre y apellidos del titular, sin el NIF que los certificados añaden al nombre.</summary>
    public static string NombreSinNif(X509Certificate2 cert)
    {
        string? nombre = null, apellidos = null;
        foreach (var rdn in cert.SubjectName.EnumerateRelativeDistinguishedNames())
        {
            if (!rdn.HasMultipleElements)
            {
                string? oid = rdn.GetSingleElementType().Value;
                if (oid == OidNombre) nombre = rdn.GetSingleElementValue();
                else if (oid == OidApellidos) apellidos = rdn.GetSingleElementValue();
            }
        }

        string resultado = !string.IsNullOrWhiteSpace(nombre) && !string.IsNullOrWhiteSpace(apellidos)
            ? $"{nombre} {apellidos}"
            : LimpiarNombreComun(cert.GetNameInfo(X509NameType.SimpleName, false));

        var cultura = CultureInfo.GetCultureInfo("es-ES");
        return cultura.TextInfo.ToTitleCase(resultado.Trim().ToLower(cultura));
    }

    /// <summary>Empresa o entidad representada, o vacío si el certificado es de una persona.</summary>
    public static string Empresa(X509Certificate2 cert)
    {
        string organizacion = "";
        bool representante = false;
        foreach (var rdn in cert.SubjectName.EnumerateRelativeDistinguishedNames())
        {
            if (rdn.HasMultipleElements) continue;
            string? oid = rdn.GetSingleElementType().Value;
            if (oid == OidOrganizacion) organizacion = rdn.GetSingleElementValue() ?? "";
            else if (oid == OidNifEmpresa) representante = true;
        }
        return representante ? organizacion.Trim() : "";
    }

    public static string Nif(X509Certificate2 cert)
    {
        var m = PatronNif().Match(cert.Subject);
        return m.Success ? m.Value.ToUpperInvariant() : "";
    }

    private static string LimpiarNombreComun(string cn)
    {
        cn = ColaConNif().Replace(cn, "");
        cn = PatronNif().Replace(cn, "");
        if (cn.StartsWith("NOMBRE ", StringComparison.OrdinalIgnoreCase)) cn = cn[7..];
        return cn;
    }
}
