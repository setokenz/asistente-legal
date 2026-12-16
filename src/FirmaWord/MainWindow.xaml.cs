using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace FirmaWord;

public partial class MainWindow : Window
{
    /// <summary>Píxeles de pantalla por punto PDF en el visor.</summary>
    private const double Escala = 1.35;

    private static readonly Guid CarpetaDescargas = new("374DE290-123F-4565-9164-39C4925E467B");
    // Paleta corporativa (la misma que App.xaml).
    private static readonly Color Acento = Color.FromRgb(0x1E, 0x5A, 0x66);
    private static readonly Color Linea = Color.FromRgb(0xD9, 0xDE, 0xDF);
    private static readonly Color Grafito = Color.FromRgb(0x55, 0x52, 0x4B);

    [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
    private static extern string SHGetKnownFolderPath(
        [MarshalAs(UnmanagedType.LPStruct)] Guid id, uint flags, IntPtr token);

    private readonly AppConfig _cfg = AppConfig.Cargar();
    private readonly List<Canvas> _lienzos = new();
    private List<PaginaPdf> _paginas = new();

    // Recuadro que se mueve sobre la página y enseña cómo quedará la firma.
    private readonly Border _recuadro;
    private readonly Image _vistaImagen = new() { Stretch = Stretch.Uniform, Margin = new Thickness(2) };
    private readonly TextBlock _vistaTexto = new()
    {
        FontFamily = new FontFamily("Arial"),
        Foreground = Brushes.Black,
        TextWrapping = TextWrapping.Wrap,
        VerticalAlignment = VerticalAlignment.Center,
        Margin = new Thickness(3, 0, 2, 0)
    };
    private readonly ColumnDefinition _columnaImagen = new();

    private string _rutaPdf = "";
    private string _nombre = "documento";
    private int _paginaFirma = -1;
    private bool _colocada;
    private bool _firmado;

    public MainWindow()
    {
        InitializeComponent();

        var rejilla = new Grid();
        rejilla.ColumnDefinitions.Add(_columnaImagen);
        rejilla.ColumnDefinitions.Add(new ColumnDefinition());
        Grid.SetColumn(_vistaTexto, 1);
        rejilla.Children.Add(_vistaImagen);
        rejilla.Children.Add(_vistaTexto);

        _recuadro = new Border
        {
            Background = new SolidColorBrush(Color.FromArgb(0x1A, Acento.R, Acento.G, Acento.B)),
            BorderBrush = new SolidColorBrush(Acento),
            BorderThickness = new Thickness(1.5),
            IsHitTestVisible = false,
            Child = rejilla
        };
        _vistaTexto.FontSize = _cfg.TamanoLetra * Escala;
        CargarImagen();
    }

    /// <summary>Carga la imagen predeterminada en la vista previa y en la miniatura del panel.</summary>
    private void CargarImagen()
    {
        BitmapImage? imagen = null;
        if (_cfg.RutaImagen() is { } ruta)
        {
            try
            {
                // Se lee entera a memoria para no dejar el archivo bloqueado.
                imagen = new BitmapImage();
                imagen.BeginInit();
                imagen.CacheOption = BitmapCacheOption.OnLoad;
                imagen.CreateOptions = BitmapCreateOptions.IgnoreImageCache;
                imagen.UriSource = new Uri(ruta);
                imagen.EndInit();
                imagen.Freeze();
            }
            catch (Exception)
            {
                imagen = null; // Un archivo que no es una imagen válida equivale a no tener imagen.
            }
        }

        _vistaImagen.Source = imagen;
        Miniatura.Source = imagen;
        SinImagen.Visibility = imagen is null ? Visibility.Visible : Visibility.Collapsed;
        CasillaImagen.IsEnabled = imagen is not null;
        if (imagen is null) CasillaImagen.IsChecked = false;
    }

    /// <summary>Elige otra imagen para la firma; queda como predeterminada.</summary>
    private void AlElegirImagen(object sender, RoutedEventArgs e)
    {
        var dialogo = new Microsoft.Win32.OpenFileDialog
        {
            Title = "Elegir la imagen de la firma",
            Filter = "Imágenes (*.png;*.jpg;*.jpeg)|*.png;*.jpg;*.jpeg"
        };
        if (dialogo.ShowDialog(this) != true) return;

        try
        {
            _cfg.EstablecerImagen(dialogo.FileName);
        }
        catch (Exception ex)
        {
            MessageBox.Show(this, ex.Message, "No se pudo usar esa imagen",
                MessageBoxButton.OK, MessageBoxImage.Warning);
            return;
        }

        CargarImagen();
        CasillaImagen.IsChecked = _vistaImagen.Source is not null;
        ActualizarVistaPrevia();
    }

    private async void AlCargar(object sender, RoutedEventArgs e)
    {
        try
        {
            // Con un PDF como argumento se firma ese; sin argumentos, el documento activo de Word.
            string[] args = Environment.GetCommandLineArgs();
            if (args.Length > 1 && File.Exists(args[1]))
            {
                _rutaPdf = Path.GetFullPath(args[1]);
                _nombre = Path.GetFileNameWithoutExtension(_rutaPdf);
            }
            else
            {
                AvisoTexto.Text = "Convirtiendo el documento de Word a PDF…";
                (_rutaPdf, _nombre) = await Task.Run(() => WordExporter.ExportarDocumentoActivo(_cfg.PdfA));
            }

            NombreDocumento.Text = _nombre;
            NombreDocumento.ToolTip = _nombre;
            _paginas = await PdfPageRenderer.RenderizarAsync(_rutaPdf, Escala * 1.6);
            MostrarPaginas();

            // La casilla sale marcada según la configuración; desmarcarla solo afecta a esta firma.
            CasillaImagen.IsChecked = _vistaImagen.Source is not null && _cfg.IncluirImagen;
            CajaTexto.Text = _cfg.TextoFirma;

            CargarCertificados();
            ActualizarVistaPrevia();
            MostrarAviso(false, "Haz clic en el punto del documento donde quieras insertar la firma");
            _ = ComprobarVersionNuevaAsync();
        }
        catch (Exception ex)
        {
            MessageBox.Show(this, ex.Message, "No se pudo abrir el documento",
                MessageBoxButton.OK, MessageBoxImage.Warning);
            Close();
        }
    }

    /// <summary>Muestra el aviso discreto si hay una versión nueva publicada. No bloquea ni falla.</summary>
    private async Task ComprobarVersionNuevaAsync()
    {
        if (await Actualizaciones.ComprobarAsync(_cfg) is not { } nueva) return;
        AvisoVersionTexto.Text = $"Hay una versión nueva de FirmaWord ({nueva.Numero}). ";
        EnlaceVersion.NavigateUri = new Uri(nueva.Enlace);
        AvisoVersion.Visibility = Visibility.Visible;
    }

    private void MostrarPaginas()
    {
        for (int i = 0; i < _paginas.Count; i++)
        {
            var pagina = _paginas[i];
            var lienzo = new Canvas
            {
                Width = pagina.AnchoPt * Escala,
                Height = pagina.AltoPt * Escala,
                Background = Brushes.White,
                Cursor = Cursors.Cross,
                ClipToBounds = true,
                Tag = i
            };
            lienzo.Children.Add(new Image { Source = pagina.Imagen, Width = lienzo.Width, Height = lienzo.Height });
            lienzo.MouseMove += AlMoverSobrePagina;
            lienzo.MouseLeave += AlSalirDePagina;
            lienzo.MouseLeftButtonDown += AlPulsarPagina;
            _lienzos.Add(lienzo);

            // Página con un borde fino, sin sombras.
            Paginas.Children.Add(new Border
            {
                BorderBrush = new SolidColorBrush(Linea),
                BorderThickness = new Thickness(1),
                Margin = new Thickness(0, 0, 0, 8),
                Child = lienzo
            });
            Paginas.Children.Add(new TextBlock
            {
                Text = $"Página {i + 1} de {_paginas.Count}",
                FontSize = 12,
                Foreground = new SolidColorBrush(Grafito),
                HorizontalAlignment = HorizontalAlignment.Center,
                Margin = new Thickness(0, 0, 0, 20)
            });
        }
    }

    // --- Colocación de la firma -------------------------------------------------------

    /// <summary>Hasta que se hace clic, el recuadro acompaña al ratón como vista previa.</summary>
    private void AlMoverSobrePagina(object sender, MouseEventArgs e)
    {
        if (_colocada) return;
        var lienzo = (Canvas)sender;
        var punto = e.GetPosition(lienzo);
        _recuadro.Opacity = 0.65;
        MoverRecuadro((int)lienzo.Tag, punto.X, punto.Y);
    }

    private void AlSalirDePagina(object sender, MouseEventArgs e)
    {
        if (_colocada || _paginaFirma < 0) return;
        _lienzos[_paginaFirma].Children.Remove(_recuadro);
        _paginaFirma = -1;
    }

    private void AlPulsarPagina(object sender, MouseButtonEventArgs e)
    {
        var lienzo = (Canvas)sender;
        var punto = e.GetPosition(lienzo);
        _recuadro.Opacity = 1;
        MoverRecuadro((int)lienzo.Tag, punto.X, punto.Y);
        _colocada = true;
        MostrarAviso(true, $"Firma colocada en la página {_paginaFirma + 1}. Haz clic en otro punto para moverla.");
        ActualizarBoton();
    }

    /// <summary>Centra el recuadro en el punto indicado, sin salirse de la página.</summary>
    private void MoverRecuadro(int indice, double centroX, double centroY)
    {
        var lienzo = _lienzos[indice];
        double ancho = _cfg.AnchoFirma * Escala, alto = _cfg.AltoFirma * Escala;
        double izquierda = Math.Clamp(centroX - ancho / 2, 0, Math.Max(0, lienzo.Width - ancho));
        double arriba = Math.Clamp(centroY - alto / 2, 0, Math.Max(0, lienzo.Height - alto));

        if (_paginaFirma != indice)
        {
            if (_paginaFirma >= 0) _lienzos[_paginaFirma].Children.Remove(_recuadro);
            lienzo.Children.Add(_recuadro);
            _paginaFirma = indice;
        }
        _recuadro.Width = ancho;
        _recuadro.Height = alto;
        Canvas.SetLeft(_recuadro, izquierda);
        Canvas.SetTop(_recuadro, arriba);
    }

    private void MostrarAviso(bool hecho, string texto)
    {
        AvisoIcono.Text = hecho ? "" : "";
        AvisoTexto.Text = texto;
    }

    /// <summary>Abre en el navegador el enlace del pie de cortesía.</summary>
    private void AlAbrirEnlace(object sender, System.Windows.Navigation.RequestNavigateEventArgs e)
    {
        Process.Start(new ProcessStartInfo(e.Uri.AbsoluteUri) { UseShellExecute = true });
        e.Handled = true;
    }

    // --- Certificado y aspecto --------------------------------------------------------

    private void CargarCertificados()
    {
        var candidatos = CertificateSelector.Buscar(_cfg);
        ListaCertificados.ItemsSource = candidatos;
        if (candidatos.Count == 0)
        {
            DetalleCertificado.Text = "No hay ningún certificado de firma vigente en el almacén de Windows" +
                (string.IsNullOrEmpty(_cfg.TitularContiene) ? "" : $" a nombre de «{_cfg.TitularContiene}»") +
                (_cfg.EmisoresAdmitidos.Count == 0 ? "." : $" emitido por {string.Join(" o ", _cfg.EmisoresAdmitidos)}.");
            DetalleCertificado.TextWrapping = TextWrapping.Wrap;
            CasillaPredeterminado.IsEnabled = false;
            return;
        }
        ListaCertificados.SelectedIndex = 0;
    }

    private void AlCambiarCertificado(object sender, SelectionChangedEventArgs e)
    {
        var candidato = ListaCertificados.SelectedItem as Candidato;
        CasillaPredeterminado.IsChecked = candidato is not null &&
            candidato.Emisor.Equals(_cfg.EmisorPredeterminado, StringComparison.OrdinalIgnoreCase);
        DetalleCertificado.Text = candidato is null
            ? ""
            : $"Válido hasta el {candidato.Certificado.NotAfter:dd/MM/yyyy}";
        ActualizarVistaPrevia();
        ActualizarBoton();
    }

    /// <summary>Marca (o desmarca) el certificado elegido como predeterminado y lo guarda.</summary>
    private void AlMarcarPredeterminado(object sender, RoutedEventArgs e)
    {
        if (ListaCertificados.SelectedItem is not Candidato candidato) return;
        _cfg.EmisorPredeterminado = CasillaPredeterminado.IsChecked == true ? candidato.Emisor : "";
        _cfg.Guardar();
    }

    private void AlCambiarAspecto(object sender, RoutedEventArgs e) => ActualizarVistaPrevia();
    private void AlCambiarTexto(object sender, TextChangedEventArgs e) => ActualizarVistaPrevia();

    /// <summary>Refleja en el recuadro el texto y la imagen con que se va a firmar.</summary>
    private void ActualizarVistaPrevia()
    {
        if (!IsLoaded) return;
        bool conImagen = CasillaImagen.IsChecked == true;
        _vistaImagen.Visibility = conImagen ? Visibility.Visible : Visibility.Collapsed;
        _columnaImagen.Width = conImagen ? new GridLength(1, GridUnitType.Star) : new GridLength(0);

        _vistaTexto.Text = ListaCertificados.SelectedItem is Candidato candidato
            ? TextoSello.Componer(CajaTexto.Text, candidato.Certificado)
            : CajaTexto.Text;
    }

    private void ActualizarBoton()
    {
        bool hayCertificado = ListaCertificados.SelectedItem is Candidato;
        BotonFirmar.IsEnabled = _colocada && hayCertificado;
        Estado.Text = !hayCertificado ? ""
            : _colocada ? "El PDF firmado se guardará en Descargas."
            : "Falta marcar en el documento dónde va la firma.";
    }

    // --- Firma ------------------------------------------------------------------------

    private async void AlFirmar(object sender, RoutedEventArgs e)
    {
        if (ListaCertificados.SelectedItem is not Candidato candidato || !_colocada) return;

        _cfg.TextoFirma = CajaTexto.Text;
        var posicion = CalcularPosicion();
        bool incluirImagen = CasillaImagen.IsChecked == true;
        string destino = RutaLibre(Path.Combine(
            SHGetKnownFolderPath(CarpetaDescargas, 0, IntPtr.Zero),
            WordExporter.LimpiarNombre(_nombre) + "_firmado.pdf"));

        BotonFirmar.IsEnabled = false;
        Estado.Text = "Firmando…";
        try
        {
            await Task.Run(() => PdfSignerService.Firmar(
                _rutaPdf, destino, candidato.Certificado, posicion, _cfg, incluirImagen));
        }
        catch (Exception ex)
        {
            Estado.Text = "No se ha firmado.";
            BotonFirmar.IsEnabled = true;
            MessageBox.Show(this, ex.Message, "No se pudo firmar", MessageBoxButton.OK, MessageBoxImage.Error);
            return;
        }

        _cfg.UltimoEmisor = candidato.Emisor;
        _cfg.Guardar();
        _firmado = true;

        // Abre Descargas con el PDF firmado seleccionado, listo para subirlo.
        Process.Start("explorer.exe", $"/select,\"{destino}\"");
        Close();
    }

    /// <summary>Si se cierra sin firmar, conserva igualmente el texto que se haya editado.</summary>
    private void AlCerrar(object? sender, CancelEventArgs e)
    {
        if (_firmado || !IsLoaded || string.IsNullOrWhiteSpace(CajaTexto.Text)) return;
        if (CajaTexto.Text == _cfg.TextoFirma) return;
        _cfg.TextoFirma = CajaTexto.Text;
        _cfg.Guardar();
    }

    /// <summary>
    /// Termina el proceso en cuanto se cierra la ventana. Sin esto el proceso podía quedarse
    /// colgado en segundo plano, sin ventana, esperando a Word durante el apagado normal.
    /// Para entonces la configuración y el PDF ya están guardados.
    /// </summary>
    protected override void OnClosed(EventArgs e)
    {
        base.OnClosed(e);
        Process.GetCurrentProcess().Kill();
    }

    /// <summary>Convierte el recuadro de pantalla a puntos PDF (origen abajo a la izquierda).</summary>
    private PosicionFirma CalcularPosicion()
    {
        var pagina = _paginas[_paginaFirma];
        double izquierda = Canvas.GetLeft(_recuadro), arriba = Canvas.GetTop(_recuadro);
        float x = (float)(izquierda / Escala);
        float y = (float)(pagina.AltoPt - (arriba + _recuadro.Height) / Escala);
        return new PosicionFirma(_paginaFirma + 1, x, y, _cfg.AnchoFirma, _cfg.AltoFirma);
    }

    /// <summary>Evita sobrescribir un PDF firmado anterior: añade (2), (3)…</summary>
    private static string RutaLibre(string ruta)
    {
        if (!File.Exists(ruta)) return ruta;
        string carpeta = Path.GetDirectoryName(ruta)!;
        string nombre = Path.GetFileNameWithoutExtension(ruta);
        for (int n = 2; ; n++)
        {
            string candidata = Path.Combine(carpeta, $"{nombre} ({n}).pdf");
            if (!File.Exists(candidata)) return candidata;
        }
    }
}
