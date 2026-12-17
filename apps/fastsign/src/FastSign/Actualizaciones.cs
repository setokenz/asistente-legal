using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Reflection;
using System.Text.Json;

namespace FastSign;

/// <summary>Paquete instalable de una versión publicada y la huella SHA-256 que GitHub da de él.</summary>
public sealed record PaqueteActualizacion(string Url, string Sha256);

/// <summary>Versión publicada más reciente que la instalada.</summary>
public sealed record VersionNueva(string Numero, string Enlace, PaqueteActualizacion? Paquete);

/// <summary>Paquete descargado, comprobado y descomprimido, listo para instalar.</summary>
public sealed record InstalacionPreparada(string Carpeta, string Instalador, string Origen);

/// <summary>
/// Comprueba si hay una versión nueva de FastSign publicada en GitHub y, si el usuario lo pide,
/// la descarga y la instala. Consulta como mucho una vez al día y no envía ningún dato: solo
/// pide cuál es la última versión.
/// </summary>
public static class Actualizaciones
{
    private const string UrlConsulta = "https://api.github.com/repos/setokenz/asistente-legal/releases/latest";
    public const string UrlDescarga = "https://asistentelegal.si/fastsign/";
    /// <summary>Nombre del paquete que se sabe instalar, adjunto a cada versión publicada.</summary>
    public const string NombrePaquete = "FastSign-windows-x64.zip";
    /// <summary>Solo se descarga de las versiones publicadas en este repositorio.</summary>
    private const string PrefijoDescargas = "https://github.com/setokenz/asistente-legal/releases/download/";
    private static readonly TimeSpan Intervalo = TimeSpan.FromDays(1);

    /// <summary>Versión de este programa (la del proyecto, por ejemplo 1.2).</summary>
    public static Version VersionInstalada =>
        Assembly.GetExecutingAssembly().GetName().Version ?? new Version(0, 0);

    /// <summary>
    /// Devuelve la versión nueva si la hay, o null. Nunca lanza excepciones: sin conexión
    /// o con cualquier error, simplemente no hay aviso.
    /// </summary>
    public static async Task<VersionNueva?> ComprobarAsync(AppConfig cfg)
    {
        if (!cfg.AvisarVersionNueva || DateTime.UtcNow < cfg.AvisoPospuestoHasta) return null;
        try
        {
            if (DateTime.UtcNow - cfg.UltimaComprobacion >= Intervalo)
            {
                if (await ConsultarUltimaAsync() is { } publicada)
                {
                    cfg.UltimaVersionPublicada = publicada.Etiqueta ?? cfg.UltimaVersionPublicada;
                    cfg.PaquetePublicado = publicada.Paquete?.Url ?? "";
                    cfg.HuellaPaquetePublicado = publicada.Paquete?.Sha256 ?? "";
                }
                cfg.UltimaComprobacion = DateTime.UtcNow;
                cfg.Guardar();
            }
            if (!EsMasNueva(cfg.UltimaVersionPublicada, VersionInstalada)) return null;
            var v = Normalizar(cfg.UltimaVersionPublicada)!;
            var paquete = string.IsNullOrEmpty(cfg.PaquetePublicado) || string.IsNullOrEmpty(cfg.HuellaPaquetePublicado)
                ? null
                : new PaqueteActualizacion(cfg.PaquetePublicado, cfg.HuellaPaquetePublicado);
            return new VersionNueva(v.Build > 0 ? v.ToString(3) : v.ToString(2), UrlDescarga, paquete);
        }
        catch (Exception)
        {
            return null;
        }
    }

    /// <summary>«Más tarde»: no volver a avisar hasta dentro de un día.</summary>
    public static void Posponer(AppConfig cfg)
    {
        cfg.AvisoPospuestoHasta = DateTime.UtcNow.Add(Intervalo);
        cfg.Guardar();
    }

    private static HttpClient NuevoCliente(TimeSpan espera)
    {
        var cliente = new HttpClient { Timeout = espera };
        // GitHub exige un User-Agent; se envía solo el nombre del programa.
        cliente.DefaultRequestHeaders.UserAgent.ParseAdd("FastSign");
        return cliente;
    }

    private static async Task<(string? Etiqueta, PaqueteActualizacion? Paquete)?> ConsultarUltimaAsync()
    {
        using var cliente = NuevoCliente(TimeSpan.FromSeconds(8));
        cliente.DefaultRequestHeaders.Accept.ParseAdd("application/vnd.github+json");
        using var respuesta = await cliente.GetAsync(UrlConsulta);
        if (!respuesta.IsSuccessStatusCode) return null;
        return LeerPublicacion(await respuesta.Content.ReadAsStringAsync());
    }

    /// <summary>
    /// Saca de la respuesta de GitHub la etiqueta y el paquete instalable. El paquete solo se acepta
    /// si viene de este repositorio y trae su huella SHA-256; si no, se ofrecerá la web.
    /// </summary>
    public static (string? Etiqueta, PaqueteActualizacion? Paquete) LeerPublicacion(string json)
    {
        using var doc = JsonDocument.Parse(json);
        var raiz = doc.RootElement;
        string? etiqueta = raiz.TryGetProperty("tag_name", out var t) ? t.GetString() : null;
        if (!raiz.TryGetProperty("assets", out var adjuntos) || adjuntos.ValueKind != JsonValueKind.Array)
            return (etiqueta, null);

        foreach (var adjunto in adjuntos.EnumerateArray())
        {
            if (!adjunto.TryGetProperty("name", out var nombre) || nombre.GetString() != NombrePaquete) continue;
            string? url = adjunto.TryGetProperty("browser_download_url", out var u) ? u.GetString() : null;
            string? huella = adjunto.TryGetProperty("digest", out var d) && d.ValueKind == JsonValueKind.String
                ? d.GetString() : null;
            if (url is null || !url.StartsWith(PrefijoDescargas, StringComparison.Ordinal)) return (etiqueta, null);
            if (huella is null || !huella.StartsWith("sha256:", StringComparison.Ordinal)) return (etiqueta, null);
            huella = huella["sha256:".Length..].ToLowerInvariant();
            if (huella.Length != 64 || !huella.All(Uri.IsHexDigit)) return (etiqueta, null);
            return (etiqueta, new PaqueteActualizacion(url, huella));
        }
        return (etiqueta, null);
    }

    /// <summary>
    /// Descarga el paquete, comprueba que su huella es la publicada y lo descomprime en una carpeta
    /// temporal. Si algo no cuadra, lanza una excepción y no se instala nada.
    /// </summary>
    public static async Task<InstalacionPreparada> PrepararAsync(PaqueteActualizacion paquete, IProgress<int>? progreso)
    {
        if (!paquete.Url.StartsWith(PrefijoDescargas, StringComparison.Ordinal))
            throw new InvalidOperationException("La dirección de descarga no es la de FastSign.");

        string carpeta = Path.Combine(Path.GetTempPath(), "FastSign-actualizacion");
        if (Directory.Exists(carpeta)) Directory.Delete(carpeta, recursive: true);
        Directory.CreateDirectory(carpeta);
        string zip = Path.Combine(carpeta, NombrePaquete);

        using (var cliente = NuevoCliente(TimeSpan.FromMinutes(15)))
        using (var respuesta = await cliente.GetAsync(paquete.Url, HttpCompletionOption.ResponseHeadersRead))
        {
            respuesta.EnsureSuccessStatusCode();
            long? total = respuesta.Content.Headers.ContentLength;
            await using var origen = await respuesta.Content.ReadAsStreamAsync();
            await using var destino = File.Create(zip);
            var bufer = new byte[81920];
            long leidos = 0;
            int ultimo = -1, n;
            while ((n = await origen.ReadAsync(bufer)) > 0)
            {
                await destino.WriteAsync(bufer.AsMemory(0, n));
                leidos += n;
                if (total > 0 && (int)(leidos * 100 / total.Value) is var pct && pct != ultimo)
                    progreso?.Report(ultimo = pct);
            }
        }

        return VerificarYExtraer(zip, paquete.Sha256, Path.Combine(carpeta, "paquete"));
    }

    /// <summary>Comprueba la huella del ZIP y que dentro está lo que hace falta para instalar.</summary>
    public static InstalacionPreparada VerificarYExtraer(string zip, string sha256, string destino)
    {
        string huella;
        using (var archivo = File.OpenRead(zip))
            huella = Convert.ToHexString(SHA256.HashData(archivo)).ToLowerInvariant();
        if (huella != sha256.ToLowerInvariant())
        {
            File.Delete(zip);
            throw new InvalidOperationException(
                "El archivo descargado no coincide con el publicado, así que no se ha instalado. " +
                "Puede deberse a una descarga incompleta; vuelve a intentarlo más tarde.");
        }

        if (Directory.Exists(destino)) Directory.Delete(destino, recursive: true);
        ZipFile.ExtractToDirectory(zip, destino); // rechaza rutas que se salgan de la carpeta

        string instalador = Path.Combine(destino, "instalar.ps1");
        string origen = Path.Combine(destino, "FastSign");
        if (!File.Exists(instalador) || !File.Exists(Path.Combine(origen, "FastSign.exe")) ||
            !File.Exists(Path.Combine(origen, "FastSignBoton.dll")))
            throw new InvalidOperationException("El paquete descargado no tiene la forma esperada; no se ha instalado.");
        return new InstalacionPreparada(Path.GetDirectoryName(destino)!, instalador, origen);
    }

    /// <summary>
    /// Deja en marcha la instalación en segundo plano y vuelve enseguida: el que llama debe cerrar
    /// la ventana. El programa de Word y FastSign están en uso mientras Word esté abierto, así que
    /// la instalación espera a que se cierren, pidiéndolo si hace falta.
    /// </summary>
    public static void LanzarInstalacion(InstalacionPreparada preparada, string version)
    {
        string script = Path.Combine(preparada.Carpeta, "actualizar.ps1");
        // Con BOM: Windows PowerShell 5.1 lee sin él los acentos como si fueran de otra codificación.
        File.WriteAllText(script, ScriptActualizar, new UTF8Encoding(encoderShouldEmitUTF8Identifier: true));

        var inicio = new ProcessStartInfo("powershell.exe")
        {
            UseShellExecute = false,
            CreateNoWindow = true
        };
        foreach (string arg in new[]
        {
            "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", script,
            "-Proceso", Environment.ProcessId.ToString(),
            "-Instalador", preparada.Instalador,
            "-Origen", preparada.Origen,
            "-Destino", AppContext.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar),
            "-Version", version
        })
            inicio.ArgumentList.Add(arg);
        Process.Start(inicio);
    }

    private const string ScriptActualizar = """
        # Termina de actualizar FastSign: espera a que se cierren el firmador y Word, e instala.
        param([int] $Proceso, [string] $Instalador, [string] $Origen, [string] $Destino, [string] $Version)
        Add-Type -AssemblyName System.Windows.Forms
        $titulo = 'Actualizar FastSign'
        # Ventana invisible por encima de todo, para que los avisos no queden detrás de Word.
        $dueno = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true; ShowInTaskbar = $false }

        Wait-Process -Id $Proceso -Timeout 30 -ErrorAction SilentlyContinue

        while (Get-Process WINWORD -ErrorAction SilentlyContinue) {
            $r = [System.Windows.Forms.MessageBox]::Show($dueno,
                "Para terminar de instalar FastSign $Version, guarda tus documentos y cierra Word.`n`nCuando lo hayas cerrado, pulsa Aceptar.",
                $titulo, 'OKCancel', 'Information')
            if ($r -ne 'OK') {
                [System.Windows.Forms.MessageBox]::Show($dueno,
                    'Actualización cancelada. No se ha cambiado nada; puedes volver a pulsar «Actualizar ahora» cuando quieras.',
                    $titulo, 'OK', 'Information') | Out-Null
                exit 1
            }
        }

        try {
            & $Instalador -Origen $Origen -Destino $Destino | Out-Null
            [System.Windows.Forms.MessageBox]::Show($dueno,
                "FastSign se ha actualizado a la versión $Version. Ya puedes abrir Word.",
                $titulo, 'OK', 'Information') | Out-Null
        }
        catch {
            [System.Windows.Forms.MessageBox]::Show($dueno,
                "No se ha podido actualizar: $($_.Exception.Message)`n`nPuedes instalarla a mano desde asistentelegal.si/fastsign.",
                $titulo, 'OK', 'Error') | Out-Null
            exit 1
        }
        """;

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
