using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace FastSign.Instalador;

/// <summary>Ventana única del instalador y del desinstalador: inicio, espera, progreso y final.</summary>
public partial class MainWindow : Window
{
    private readonly string? _carpetaADesinstalar;
    private readonly DispatcherTimer _espera = new() { Interval = TimeSpan.FromSeconds(1) };
    private Action _alPulsar = () => { };
    private bool _trabajando;

    private bool Desinstala => _carpetaADesinstalar is not null;

    public MainWindow(string? carpetaADesinstalar)
    {
        _carpetaADesinstalar = carpetaADesinstalar;
        InitializeComponent();
        var icono = BitmapDecoder.Create(new Uri("pack://application:,,,/FastSign.ico"),
            BitmapCreateOptions.None, BitmapCacheOption.OnLoad);
        Icono.Source = icono.Frames.OrderByDescending(f => f.PixelWidth).First();
        _espera.Tick += (_, _) => ComprobarProgramas();

        if (Desinstala)
        {
            Title = "Desinstalar FastSign";
            Mostrar("¿Desinstalar FastSign?",
                "Se quitan el programa y el botón «Firmar PDF» de Word. Tus perfiles y tu imagen de firma se conservan por si vuelves a instalarlo.",
                "Desinstalar", Empezar, "Cancelar");
        }
        else
        {
            Mostrar("Instalar FastSign",
                "Añade a Word el botón «Firmar PDF»: convierte el documento a PDF y lo firma con tu certificado digital.",
                "Instalar", Empezar, "Cancelar");
        }
    }

    private void Mostrar(string titulo, string detalle, string? principal, Action? alPulsar, string? secundario)
    {
        Titulo.Text = titulo;
        Detalle.Text = detalle;
        _alPulsar = alPulsar ?? (() => { });
        Principal.Content = principal;
        Principal.Visibility = principal is null ? Visibility.Hidden : Visibility.Visible;
        Secundario.Content = secundario;
        Secundario.Visibility = secundario is null ? Visibility.Collapsed : Visibility.Visible;
        Botones.Visibility = Visibility.Visible;
        Progreso.Visibility = Visibility.Collapsed;
    }

    private void Empezar()
    {
        if (Instalacion.ProgramaAbierto() is null)
        {
            _ = TrabajarAsync();
            return;
        }
        ComprobarProgramas();
        _espera.Start();
    }

    /// <summary>Mientras Word o FastSign estén abiertos, espera; al cerrarse, sigue sola.</summary>
    private void ComprobarProgramas()
    {
        if (Instalacion.ProgramaAbierto() is { } abierto)
        {
            string ayuda = abierto == "Word"
                ? "Guarda tus documentos y cierra todas las ventanas de Word."
                : $"Cierra la ventana de {abierto}.";
            Mostrar($"Cierra {abierto} para continuar",
                $"{ayuda} La {(Desinstala ? "desinstalación" : "instalación")} seguirá sola en cuanto lo cierres.",
                null, null, "Cancelar");
            return;
        }
        _espera.Stop();
        _ = TrabajarAsync();
    }

    private async Task TrabajarAsync()
    {
        _trabajando = true;
        Mostrar(Desinstala ? "Desinstalando FastSign…" : "Instalando FastSign…", "Tarda menos de un minuto.",
            null, null, null);
        Botones.Visibility = Visibility.Collapsed;
        Progreso.Value = 0;
        Progreso.Visibility = Desinstala ? Visibility.Collapsed : Visibility.Visible;
        var progreso = new Progress<int>(p => Progreso.Value = p);
        try
        {
            await Task.Run(() =>
            {
                if (Desinstala) Instalacion.Desinstalar(_carpetaADesinstalar!);
                else Instalacion.InstalarIncluido(Instalacion.CarpetaPredeterminada, progreso);
            });
            _trabajando = false;
            if (Desinstala)
                Mostrar("FastSign está desinstalado", "Puedes volver a instalarlo cuando quieras desde asistentelegal.si/fastsign.",
                    "Cerrar", Close, null);
            else
                Mostrar("FastSign está instalado", "Abre un documento en Word y busca el botón «Firmar PDF» en la pestaña Inicio.",
                    "Abrir Word", AbrirWord, "Cerrar");
        }
        catch (Exception ex)
        {
            _trabajando = false;
            Mostrar(Desinstala ? "No se ha podido desinstalar" : "No se ha podido instalar", ex.Message,
                "Reintentar", Empezar, "Cerrar");
        }
        Activate();
    }

    private void AbrirWord()
    {
        try
        {
            Process.Start(new ProcessStartInfo("winword.exe") { UseShellExecute = true });
            Close();
        }
        catch (Win32Exception)
        {
            Mostrar("FastSign está instalado", "No se ha podido abrir Word desde aquí. Ábrelo tú desde el menú Inicio.",
                "Cerrar", Close, null);
        }
    }

    private void AlPulsarPrincipal(object sender, RoutedEventArgs e) => _alPulsar();

    private void AlPulsarSecundario(object sender, RoutedEventArgs e) => Close();

    private void AlCerrar(object sender, CancelEventArgs e)
    {
        // A mitad de la copia no se puede cerrar: acaba en unos segundos.
        if (_trabajando) e.Cancel = true;
        else _espera.Stop();
    }
}
