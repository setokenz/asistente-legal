using System.Net.Http;
using System.Reflection;
using System.Text.Json;

namespace FastSign;

/// <summary>Versión publicada más reciente que la instalada.</summary>
public sealed record VersionNueva(string Numero, string Enlace);

/// <summary>
/// Comprueba si hay una versión nueva de FastSign publicada en GitHub.
/// Consulta como mucho una vez al día y no envía ningún dato: solo pide cuál es la última versión.
/// </summary>
public static class Actualizaciones
{
    private const string UrlConsulta = "https://api.github.com/repos/setokenz/asistente-legal/releases/latest";
    public const string UrlDescarga = "https://asistentelegal.si/fastsign/";
    private static readonly TimeSpan Intervalo = TimeSpan.FromDays(1);

    /// <summary>Versión de este programa (la del proyecto, por ejemplo 1.1).</summary>
    public static Version VersionInstalada =>
        Assembly.GetExecutingAssembly().GetName().Version ?? new Version(0, 0);

    /// <summary>
    /// Devuelve la versión nueva si la hay, o null. Nunca lanza excepciones: sin conexión
    /// o con cualquier error, simplemente no hay aviso.
    /// </summary>
    public static async Task<VersionNueva?> ComprobarAsync(AppConfig cfg)
    {
        if (!cfg.AvisarVersionNueva) return null;
        try
        {
            if (DateTime.UtcNow - cfg.UltimaComprobacion >= Intervalo)
            {
                cfg.UltimaVersionPublicada = await ConsultarUltimaAsync() ?? cfg.UltimaVersionPublicada;
                cfg.UltimaComprobacion = DateTime.UtcNow;
                cfg.Guardar();
            }
            if (!EsMasNueva(cfg.UltimaVersionPublicada, VersionInstalada)) return null;
            var v = Normalizar(cfg.UltimaVersionPublicada)!;
            return new VersionNueva(v.Build > 0 ? v.ToString(3) : v.ToString(2), UrlDescarga);
        }
        catch (Exception)
        {
            return null;
        }
    }

    private static async Task<string?> ConsultarUltimaAsync()
    {
        using var cliente = new HttpClient { Timeout = TimeSpan.FromSeconds(8) };
        // GitHub exige un User-Agent; se envía solo el nombre del programa.
        cliente.DefaultRequestHeaders.UserAgent.ParseAdd("FastSign");
        cliente.DefaultRequestHeaders.Accept.ParseAdd("application/vnd.github+json");
        using var respuesta = await cliente.GetAsync(UrlConsulta);
        if (!respuesta.IsSuccessStatusCode) return null;
        using var json = JsonDocument.Parse(await respuesta.Content.ReadAsStringAsync());
        return json.RootElement.TryGetProperty("tag_name", out var etiqueta) ? etiqueta.GetString() : null;
    }

    /// <summary>True si la etiqueta publicada (p. ej. «v1.1») es posterior a la versión instalada.</summary>
    public static bool EsMasNueva(string? etiqueta, Version instalada)
    {
        var publicada = Normalizar(etiqueta);
        return publicada is not null && publicada > Normalizar(instalada.ToString())!;
    }

    /// <summary>Convierte «v1.1», «fastsign-v1.2», «1.1.0» o «1.1.0.0» en una versión comparable de tres números.</summary>
    private static Version? Normalizar(string? texto)
    {
        if (string.IsNullOrWhiteSpace(texto)) return null;
        // Admite un prefijo delante del número, como «fastsign-v1.2».
        texto = texto.Trim();
        int primerDigito = texto.IndexOfAny("0123456789".ToCharArray());
        if (primerDigito < 0) return null;
        texto = texto[primerDigito..];
        if (!Version.TryParse(texto.Contains('.') ? texto : texto + ".0", out var v)) return null;
        return new Version(v.Major, v.Minor, Math.Max(0, v.Build));
    }
}
