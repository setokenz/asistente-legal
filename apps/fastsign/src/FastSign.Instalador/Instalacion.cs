using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Threading;
using Microsoft.Win32;

namespace FastSign.Instalador;

/// <summary>
/// Instala y desinstala FastSign para el usuario actual: copia el programa a una carpeta fija y
/// registra el botón en Word. No necesita permisos de administrador.
/// </summary>
public static class Instalacion
{
    private const string Clases = @"Software\Classes";
    private const string Complementos = @"Software\Microsoft\Office\Word\Addins";
    private const string Desinstalacion = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\FastSign";

    private const string ProgId = "FastSign.Boton";
    private const string Clsid = "{C26E6D75-9572-4B06-945A-8DFAB06737B5}";

    // FirmaWord, el nombre anterior del programa.
    private const string ProgIdAnterior = "FirmaWord.Boton";
    private const string ClsidAnterior = "{7E2C4B1A-9D3F-4C58-A6E1-5B0F8D2C7A94}";

    private static readonly string Usuario = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
    public static readonly string CarpetaPredeterminada = Path.Combine(Usuario, "FastSign");

    /// <summary>True en FastSign-Instalar.exe, que lleva el programa dentro.</summary>
    public static bool LlevaPrograma =>
        Assembly.GetExecutingAssembly().GetManifestResourceNames().Contains("carga.zip");

    /// <summary>Programa abierto que impide instalar, o null si no hay ninguno.</summary>
    public static string? ProgramaAbierto()
    {
        if (Abierto("WINWORD")) return "Word";
        if (Abierto("FastSign")) return "FastSign";
        return Abierto("FirmaWord") ? "FirmaWord" : null;
    }

    private static bool Abierto(string nombre)
    {
        var procesos = Process.GetProcessesByName(nombre);
        foreach (var p in procesos) p.Dispose();
        return procesos.Length > 0;
    }

    /// <summary>Instala el programa que va dentro de este ejecutable.</summary>
    public static void InstalarIncluido(string destino, IProgress<int>? progreso)
    {
        Instalar(destino, nueva =>
        {
            using var carga = Assembly.GetExecutingAssembly().GetManifestResourceStream("carga.zip")!;
            using var zip = new ZipArchive(carga, ZipArchiveMode.Read);
            int hechos = 0;
            foreach (var entrada in zip.Entries)
            {
                string ruta = Path.GetFullPath(Path.Combine(nueva, entrada.FullName));
                if (!ruta.StartsWith(nueva + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("El instalador está dañado. Vuelve a descargarlo.");
                if (entrada.Name.Length > 0)
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(ruta)!);
                    entrada.ExtractToFile(ruta, overwrite: true);
                }
                progreso?.Report(++hechos * 95 / zip.Entries.Count);
            }
        });
        progreso?.Report(100);
    }

    /// <summary>Instala desde una carpeta ya descomprimida (la vía de «Actualizar ahora»).</summary>
    public static void InstalarDesdeCarpeta(string origen, string destino)
    {
        origen = Path.GetFullPath(origen).TrimEnd('\\');
        Instalar(destino, nueva => CopiarCarpeta(origen, nueva));
    }

    /// <summary>
    /// Prepara la versión nueva en una carpeta aparte y solo entonces la cambia por la instalada.
    /// Si algo falla antes del cambio, lo que hubiera instalado queda como estaba.
    /// </summary>
    private static void Instalar(string destino, Action<string> preparar)
    {
        if (ProgramaAbierto() is { } abierto)
            throw new InvalidOperationException($"Cierra {abierto} antes de instalar.");

        destino = Path.GetFullPath(destino).TrimEnd('\\');
        string nueva = destino + ".nueva", anterior = destino + ".anterior";
        // Una instalación interrumpida a mitad del cambio deja la versión buena en «.anterior».
        if (Directory.Exists(anterior) && !Directory.Exists(destino)) Directory.Move(anterior, destino);
        Borrar(nueva);
        Borrar(anterior);

        try
        {
            Directory.CreateDirectory(nueva);
            preparar(nueva);
            foreach (string f in new[] { "FastSign.exe", "FastSignBoton.dll", "Desinstalar.exe" })
                if (!File.Exists(Path.Combine(nueva, f)))
                    throw new FileNotFoundException($"Falta {f} en el paquete de instalación.");

            // La imagen de firma que el usuario tuviera junto al programa se conserva.
            string firmaWord = Path.Combine(Usuario, "FirmaWord");
            RescatarRecursos(destino, nueva);
            RescatarRecursos(firmaWord, nueva);

            bool habia = Directory.Exists(destino);
            if (habia) Mover(destino, anterior);
            try
            {
                Mover(nueva, destino);
            }
            catch
            {
                if (habia) Mover(anterior, destino);
                throw;
            }

            QuitarRegistro(ProgIdAnterior, ClsidAnterior);
            Registrar(destino);

            if (File.Exists(Path.Combine(firmaWord, "FirmaWord.exe")) &&
                !string.Equals(firmaWord, destino, StringComparison.OrdinalIgnoreCase))
                IntentarBorrar(firmaWord);
            IntentarBorrar(anterior);
        }
        finally
        {
            IntentarBorrar(nueva);
        }
    }

    /// <summary>
    /// Quita el botón de Word y el programa. Conserva los perfiles (%APPDATA%\FastSign) y la imagen
    /// de firma que hubiera en Recursos.
    /// </summary>
    public static void Desinstalar(string carpeta)
    {
        if (ProgramaAbierto() is { } abierto)
            throw new InvalidOperationException($"Cierra {abierto} antes de desinstalar.");
        carpeta = Path.GetFullPath(carpeta).TrimEnd('\\');
        if (!File.Exists(Path.Combine(carpeta, "FastSignBoton.dll")))
            throw new InvalidOperationException($"FastSign no está instalado en {carpeta}.");

        QuitarRegistro(ProgId, Clsid);

        foreach (string archivo in Directory.GetFiles(carpeta)) File.Delete(archivo);
        foreach (string sub in Directory.GetDirectories(carpeta))
            if (!string.Equals(Path.GetFileName(sub), "Recursos", StringComparison.OrdinalIgnoreCase))
                Directory.Delete(sub, recursive: true);
        if (!Directory.EnumerateFileSystemEntries(carpeta).Any()) Directory.Delete(carpeta);

        Registry.CurrentUser.DeleteSubKeyTree(Desinstalacion, throwOnMissingSubKey: false);
    }

    // --- Registro ---------------------------------------------------------------------------

    private static void Registrar(string destino)
    {
        string dll = Path.Combine(destino, "FastSignBoton.dll");
        string exe = Path.Combine(destino, "FastSign.exe");

        // Clase COM del complemento, cargada por el .NET Framework que trae Windows.
        Escribir($@"{Clases}\{ProgId}", new() { [""] = "Botón Firmar PDF" });
        Escribir($@"{Clases}\{ProgId}\CLSID", new() { [""] = Clsid });
        Escribir($@"{Clases}\CLSID\{Clsid}", new() { [""] = "Botón Firmar PDF" });
        Escribir($@"{Clases}\CLSID\{Clsid}\ProgId", new() { [""] = ProgId });
        Escribir($@"{Clases}\CLSID\{Clsid}\InprocServer32", new()
        {
            [""] = "mscoree.dll",
            ["ThreadingModel"] = "Both",
            ["Class"] = "FastSign.Boton.Connect",
            ["Assembly"] = AssemblyName.GetAssemblyName(dll).FullName,
            ["RuntimeVersion"] = "v4.0.30319",
            ["CodeBase"] = new Uri(dll).AbsoluteUri
        });

        // Alta del complemento en Word: 3 = cargar al iniciar.
        Escribir($@"{Complementos}\{ProgId}", new()
        {
            ["FriendlyName"] = "FastSign",
            ["Description"] = "Convierte el documento a PDF, lo muestra y lo firma con certificado digital.",
            ["LoadBehavior"] = 3
        });

        // Ficha en Configuración > Aplicaciones, para poder desinstalarlo como cualquier programa.
        var version = FileVersionInfo.GetVersionInfo(exe);
        long bytes = new DirectoryInfo(destino).EnumerateFiles("*", SearchOption.AllDirectories).Sum(f => f.Length);
        Escribir(Desinstalacion, new()
        {
            ["DisplayName"] = "FastSign",
            ["DisplayVersion"] = $"{version.FileMajorPart}.{version.FileMinorPart}.{version.FileBuildPart}",
            ["DisplayIcon"] = exe,
            ["Publisher"] = "Táctica Legal",
            ["URLInfoAbout"] = "https://asistentelegal.si/fastsign/",
            ["InstallLocation"] = destino,
            ["UninstallString"] = $"\"{Path.Combine(destino, "Desinstalar.exe")}\"",
            ["EstimatedSize"] = (int)(bytes / 1024),
            ["NoModify"] = 1,
            ["NoRepair"] = 1
        });
    }

    private static void Escribir(string ruta, Dictionary<string, object> valores)
    {
        using var clave = Registry.CurrentUser.CreateSubKey(ruta)
            ?? throw new InvalidOperationException("Windows no ha permitido registrar el botón de Word.");
        foreach (var v in valores) clave.SetValue(v.Key, v.Value);
    }

    private static void QuitarRegistro(string progId, string clsid)
    {
        foreach (string clave in new[]
                 { $@"{Complementos}\{progId}", $@"{Clases}\{progId}", $@"{Clases}\CLSID\{clsid}" })
            Registry.CurrentUser.DeleteSubKeyTree(clave, throwOnMissingSubKey: false);
    }

    // --- Carpetas ---------------------------------------------------------------------------

    private static void RescatarRecursos(string desde, string nueva)
    {
        string recursos = Path.Combine(desde, "Recursos");
        if (!Directory.Exists(recursos)) return;
        string copia = Path.Combine(nueva, "Recursos");
        Directory.CreateDirectory(copia);
        foreach (string f in Directory.GetFiles(recursos))
        {
            string ruta = Path.Combine(copia, Path.GetFileName(f));
            if (!File.Exists(ruta)) File.Copy(f, ruta);
        }
    }

    private static void CopiarCarpeta(string origen, string destino)
    {
        Directory.CreateDirectory(destino);
        foreach (string f in Directory.GetFiles(origen))
            File.Copy(f, Path.Combine(destino, Path.GetFileName(f)), overwrite: true);
        foreach (string d in Directory.GetDirectories(origen))
            CopiarCarpeta(d, Path.Combine(destino, Path.GetFileName(d)));
    }

    /// <summary>Mueve una carpeta; reintenta, porque el antivirus puede tenerla ocupada un momento.</summary>
    private static void Mover(string desde, string hasta)
    {
        for (int intento = 1; ; intento++)
        {
            try
            {
                Directory.Move(desde, hasta);
                return;
            }
            catch (Exception e) when (intento < 20 && (e is IOException or UnauthorizedAccessException))
            {
                Thread.Sleep(500);
            }
        }
    }

    private static void Borrar(string carpeta)
    {
        if (Directory.Exists(carpeta)) Directory.Delete(carpeta, recursive: true);
    }

    private static void IntentarBorrar(string carpeta)
    {
        try { Borrar(carpeta); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
    }
}
