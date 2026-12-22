using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows;

namespace FastSign.Instalador;

/// <summary>
/// Sin argumentos: FastSign-Instalar.exe instala y Desinstalar.exe desinstala, con ventana.
/// /desinstalar carpeta: ventana de desinstalación, ya desde una copia temporal.
/// /aplicar origen destino aviso: instala sin ventana desde una carpeta y, si falla, escribe el
/// motivo en el archivo «aviso». Lo usa instalar.ps1, y con él «Actualizar ahora».
/// </summary>
public partial class App : Application
{
    private Mutex? _unico;

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        string[] args = e.Args;

        if (args.Length == 4 && args[0] == "/aplicar")
        {
            Shutdown(Aplicar(args[1], args[2], args[3]));
            return;
        }

        bool desinstalar = args.Length == 2 && args[0] == "/desinstalar";
        if (!desinstalar && !Instalacion.LlevaPrograma)
        {
            RelanzarDesdeTemporal();
            Shutdown();
            return;
        }

        // Un doble clic de más no debe abrir dos instaladores.
        _unico = new Mutex(true, @"Local\FastSign.Instalador", out bool primero);
        if (!primero)
        {
            Shutdown();
            return;
        }
        new MainWindow(desinstalar ? args[1] : null).Show();
    }

    private static int Aplicar(string origen, string destino, string aviso)
    {
        try
        {
            Instalacion.InstalarDesdeCarpeta(origen, destino);
            return 0;
        }
        catch (Exception ex)
        {
            File.WriteAllText(aviso, ex.Message, Encoding.UTF8);
            return 1;
        }
    }

    /// <summary>Un programa en marcha no puede borrarse a sí mismo: se desinstala desde una copia.</summary>
    private static void RelanzarDesdeTemporal()
    {
        string propio = Assembly.GetExecutingAssembly().Location;
        string carpeta = Path.Combine(Path.GetTempPath(), "FastSign-desinstalar");
        Directory.CreateDirectory(carpeta);
        string copia = Path.Combine(carpeta, "Desinstalar.exe");
        try { File.Copy(propio, copia, overwrite: true); }
        catch (IOException) { return; } // ya hay una desinstalación abierta
        Process.Start(new ProcessStartInfo(copia, $"/desinstalar \"{Path.GetDirectoryName(propio)}\"")
        {
            UseShellExecute = false,
            WorkingDirectory = carpeta // para no dejar ocupada la carpeta que se va a borrar
        });
    }
}
