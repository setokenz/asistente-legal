using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace FastSign;

public partial class MainWindow : Window
{
    /// <summary>Píxeles de pantalla por punto PDF en el visor.</summary>
    private const double Escala = 1.35;

    private static readonly Guid CarpetaDescargas = new("374DE290-123F-4565-9164-39C4925E467B");
    // Paleta corporativa (la misma que App.xaml).
    private static readonly Color Acento = Color.FromRgb(0x1E, 0x5A, 0x66);
    private static readonly Color Tenue = Color.FromRgb(0x6E, 0x6E, 0x73);
    private static readonly Color Verde = Color.FromRgb(0x2E, 0x9E, 0x5B);
    private static readonly double[] NivelesZoom = { 0.5, 0.67, 0.8, 1.0, 1.25, 1.5 };

    [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
    private static extern string SHGetKnownFolderPath(
        [MarshalAs(UnmanagedType.LPStruct)] Guid id, uint flags, IntPtr token);

    private readonly AppConfig _cfg = AppConfig.Cargar();
    private readonly List<Canvas> _lienzos = new();
    // Vista previa de la rúbrica del margen, una por página (solo con «Todas las páginas»).
    private readonly List<StackPanel> _rubricas = new();
    private int _zoom = Array.IndexOf(NivelesZoom, 1.0);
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
    private VersionNueva? _versionNueva;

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
            CornerRadius = new CornerRadius(5),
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

            _paginas = await PdfPageRenderer.RenderizarAsync(_rutaPdf, Escala * 1.6);
            NombreDocumento.Text = _paginas.Count == 1 ? $"{_nombre} · 1 página" : $"{_nombre} · {_paginas.Count} páginas";
            NombreDocumento.ToolTip = _nombre;
            MostrarPaginas();
            Barra.Visibility = Visibility.Visible;

            // Con una sola página no hay nada que rubricar.
            OpcionTodas.IsEnabled = _paginas.Count > 1;

            CargarCertificados();
            CargarPerfiles();
            MostrarPerfil();
            MostrarAviso(false, "Haz clic en el punto del documento donde quieras insertar la firma");

            // La firma suele ir al final: el documento se abre ya en la última página.
            if (_cfg.AbrirAlFinal && _paginas.Count > 1)
                _ = Dispatcher.BeginInvoke(new Action(Visor.ScrollToEnd), System.Windows.Threading.DispatcherPriority.Loaded);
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
        _versionNueva = nueva;
        AvisoVersionTitulo.Text = $"Hay una versión nueva de FastSign ({nueva.Numero})";
        if (nueva.Paquete is null)
        {
            // Publicada sin el paquete que sabemos instalar: se ofrece la página de descarga.
            AvisoVersionDetalle.Text = "Descárgala desde la web e instálala como la primera vez.";
            BotonActualizar.Content = "Descargar";
        }
        AvisoVersion.Visibility = Visibility.Visible;
    }

    /// <summary>«Más tarde»: el aviso no vuelve a salir hasta mañana.</summary>
    private void AlPosponer(object sender, RoutedEventArgs e)
    {
        Actualizaciones.Posponer(_cfg);
        AvisoVersion.Visibility = Visibility.Collapsed;
    }

    /// <summary>
    /// Descarga la versión nueva, comprueba que es la publicada y deja lanzada su instalación,
    /// que esperará a que se cierren esta ventana y Word.
    /// </summary>
    private async void AlActualizar(object sender, RoutedEventArgs e)
    {
        if (_versionNueva is not { } nueva) return;
        if (nueva.Paquete is null)
        {
            AbrirWeb(nueva.Enlace);
            return;
        }
        if (_colocada && MessageBox.Show(this,
                "Para actualizar se cerrará esta ventana y el documento quedará sin firmar. ¿Continuar?",
                "Actualizar FastSign", MessageBoxButton.OKCancel, MessageBoxImage.Question) != MessageBoxResult.OK)
            return;

        BotonActualizar.IsEnabled = BotonMasTarde.IsEnabled = false;
        var progreso = new Progress<int>(p => AvisoVersionDetalle.Text = $"Descargando… {p} %");
        try
        {
            AvisoVersionDetalle.Text = "Descargando…";
            var preparada = await Actualizaciones.PrepararAsync(nueva.Paquete, progreso);
            Actualizaciones.LanzarInstalacion(preparada, nueva.Numero);
        }
        catch (Exception ex)
        {
            BotonActualizar.IsEnabled = BotonMasTarde.IsEnabled = true;
            AvisoVersionDetalle.Text = "No se ha podido actualizar. No se ha cambiado nada.";
            if (MessageBox.Show(this, ex.Message + "\n\n¿Quieres abrir la página de descarga para instalarla a mano?",
                    "No se pudo actualizar", MessageBoxButton.YesNo, MessageBoxImage.Warning) == MessageBoxResult.Yes)
                AbrirWeb(nueva.Enlace);
            return;
        }
        Close();
    }

    private static void AbrirWeb(string enlace) =>
        Process.Start(new ProcessStartInfo(enlace) { UseShellExecute = true });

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

            var rubrica = CrearRubrica();
            lienzo.Children.Add(rubrica);
            _rubricas.Add(rubrica);

            // La sombra va en un rectángulo aparte, detrás, para no difuminar la página.
            var hoja = new Grid { Margin = new Thickness(0, 0, 0, 10) };
            hoja.Children.Add(new Border
            {
                Background = Brushes.White,
                Effect = new System.Windows.Media.Effects.DropShadowEffect
                    { BlurRadius = 28, ShadowDepth = 6, Direction = 270, Opacity = 0.14 }
            });
            hoja.Children.Add(lienzo);
            Paginas.Children.Add(hoja);
            Paginas.Children.Add(new TextBlock
            {
                Text = $"Página {i + 1} de {_paginas.Count}",
                FontSize = 12,
                Foreground = new SolidColorBrush(Tenue),
                HorizontalAlignment = HorizontalAlignment.Center,
                Margin = new Thickness(0, 0, 0, 22)
            });
        }
    }

    /// <summary>Rúbrica del margen izquierdo, girada para leerse de abajo arriba, como en el PDF.</summary>
    private StackPanel CrearRubrica()
    {
        var panel = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            LayoutTransform = new RotateTransform(-90),
            IsHitTestVisible = false,
            Visibility = Visibility.Collapsed
        };
        panel.Children.Add(new Image
        {
            Height = PdfSignerService.AltoImagenRubrica * Escala,
            MaxWidth = PdfSignerService.AnchoMaximoImagenRubrica * Escala,
            Stretch = Stretch.Uniform,
            Margin = new Thickness(0, 0, PdfSignerService.SeparacionRubrica * Escala, 0)
        });
        panel.Children.Add(new TextBlock
        {
            FontFamily = new FontFamily("Arial"),
            FontSize = PdfSignerService.LetraRubrica * Escala,
            Foreground = new SolidColorBrush(Color.FromRgb(0x40, 0x40, 0x40)),
            VerticalAlignment = VerticalAlignment.Center
        });
        return panel;
    }

    // --- Navegación por el documento --------------------------------------------------

    private void AlIrAlInicio(object sender, RoutedEventArgs e) => Visor.ScrollToHome();
    private void AlIrAlFinal(object sender, RoutedEventArgs e) => Visor.ScrollToEnd();

    /// <summary>Inicio y Fin llevan al principio y al final, salvo mientras se escribe el texto.</summary>
    private void AlPulsarTecla(object sender, KeyEventArgs e)
    {
        if (Keyboard.FocusedElement is TextBox or ComboBox or ComboBoxItem) return;
        if (e.Key == Key.End) { Visor.ScrollToEnd(); e.Handled = true; }
        else if (e.Key == Key.Home) { Visor.ScrollToHome(); e.Handled = true; }
    }

    /// <summary>Actualiza «Página X de N» con la página que ocupa el centro de la vista.</summary>
    private void AlDesplazar(object sender, ScrollChangedEventArgs e)
    {
        if (_lienzos.Count == 0) return;
        double centro = Visor.ViewportHeight / 2;
        int actual = _lienzos.Count - 1;
        for (int i = 0; i < _lienzos.Count; i++)
        {
            // Borde inferior de la página, en coordenadas de la vista.
            double fin = _lienzos[i].TranslatePoint(new Point(0, _lienzos[i].Height), Visor).Y;
            if (fin >= centro) { actual = i; break; }
        }
        IndicadorPagina.Text = $"Página {actual + 1} de {_lienzos.Count}";
    }

    private void AlAlejar(object sender, RoutedEventArgs e) => CambiarZoom(_zoom - 1);
    private void AlAcercar(object sender, RoutedEventArgs e) => CambiarZoom(_zoom + 1);

    /// <summary>Amplía o reduce las páginas. La firma se sigue midiendo sobre la página, no sobre la pantalla.</summary>
    private void CambiarZoom(int nivel)
    {
        _zoom = Math.Clamp(nivel, 0, NivelesZoom.Length - 1);
        double factor = NivelesZoom[_zoom];
        Paginas.LayoutTransform = factor == 1.0 ? Transform.Identity : new ScaleTransform(factor, factor);
        IndicadorZoom.Text = $"{factor * 100:0} %";
        BotonAlejar.IsEnabled = _zoom > 0;
        BotonAcercar.IsEnabled = _zoom < NivelesZoom.Length - 1;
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
        ActualizarRubricas();
    }

    private void AlPulsarPagina(object sender, MouseButtonEventArgs e)
    {
        var lienzo = (Canvas)sender;
        var punto = e.GetPosition(lienzo);
        _recuadro.Opacity = 1;
        MoverRecuadro((int)lienzo.Tag, punto.X, punto.Y);
        _colocada = true;
        ActualizarAlcance();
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
            ActualizarRubricas();
        }
        _recuadro.Width = ancho;
        _recuadro.Height = alto;
        Canvas.SetLeft(_recuadro, izquierda);
        Canvas.SetTop(_recuadro, arriba);
    }

    private void MostrarAviso(bool hecho, string texto)
    {
        AvisoPunto.Fill = new SolidColorBrush(hecho ? Verde : Acento);
        AvisoTexto.Text = texto;
    }

    // --- Una página o todas -----------------------------------------------------------

    private bool TodasLasPaginas => OpcionTodas.IsChecked == true;

    /// <summary>La elección se recuerda para las siguientes firmas.</summary>
    private void AlCambiarAlcance(object sender, RoutedEventArgs e)
    {
        _cfg.FirmarTodasLasPaginas = TodasLasPaginas;
        _cfg.Guardar();
        ActualizarAlcance();
    }

    private void ActualizarAlcance()
    {
        DetalleAlcance.Text = TodasLasPaginas
            ? "Firma completa donde hagas clic y rúbrica en el margen izquierdo de las demás páginas."
            : "La firma aparece solo en la página donde hagas clic.";
        ActualizarRubricas();
        if (!_colocada) return;
        int otras = _paginas.Count - 1;
        MostrarAviso(true, TodasLasPaginas
            ? $"Firma en la página {_paginaFirma + 1} y rúbrica en {(otras == 1 ? "la otra página" : $"las otras {otras}")} · haz clic en otro punto para moverla"
            : $"Firma colocada en la página {_paginaFirma + 1} · haz clic en otro punto para moverla");
    }

    /// <summary>Enseña la rúbrica en todas las páginas menos en la que lleva la firma completa.</summary>
    private void ActualizarRubricas()
    {
        if (!IsLoaded) return;
        bool conImagen = CasillaImagen.IsChecked == true && _vistaImagen.Source is not null;
        var certificado = (ListaCertificados.SelectedItem as Candidato)?.Certificado;
        for (int i = 0; i < _rubricas.Count; i++)
        {
            var rubrica = _rubricas[i];
            bool visible = TodasLasPaginas && _paginaFirma >= 0 && i != _paginaFirma;
            rubrica.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
            if (!visible) continue;

            var imagen = (Image)rubrica.Children[0];
            imagen.Source = _vistaImagen.Source;
            imagen.Visibility = conImagen ? Visibility.Visible : Visibility.Collapsed;
            ((TextBlock)rubrica.Children[1]).Text =
                TextoSello.Rubrica(CajaTexto.Text, certificado, i + 1, _rubricas.Count);

            // Centrada en vertical dentro del margen izquierdo, igual que en el PDF.
            rubrica.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
            Canvas.SetLeft(rubrica, PdfSignerService.MargenRubrica * Escala - rubrica.DesiredSize.Width / 2);
            Canvas.SetTop(rubrica, Math.Max(0, (_lienzos[i].Height - rubrica.DesiredSize.Height) / 2));
        }
    }

    /// <summary>Abre en el navegador el enlace del pie de cortesía.</summary>
    private void AlAbrirEnlace(object sender, System.Windows.Navigation.RequestNavigateEventArgs e)
    {
        Process.Start(new ProcessStartInfo(e.Uri.AbsoluteUri) { UseShellExecute = true });
        e.Handled = true;
    }

    // --- Perfiles de firma -------------------------------------------------------------

    private bool _cargandoPerfiles;

    private void CargarPerfiles()
    {
        _cargandoPerfiles = true;
        ListaPerfiles.ItemsSource = null;
        ListaPerfiles.ItemsSource = _cfg.Perfiles;
        ListaPerfiles.SelectedItem = _cfg.Activo;
        BotonEliminarPerfil.IsEnabled = _cfg.Perfiles.Count > 1;
        _cargandoPerfiles = false;
    }

    /// <summary>Pone en la ventana los ajustes del perfil activo.</summary>
    private void MostrarPerfil()
    {
        CargarImagen();
        CasillaImagen.IsChecked = _vistaImagen.Source is not null && _cfg.IncluirImagen;
        CajaTexto.Text = _cfg.TextoFirma;
        OpcionTodas.IsChecked = OpcionTodas.IsEnabled && _cfg.FirmarTodasLasPaginas;
        OpcionUnaPagina.IsChecked = OpcionTodas.IsChecked != true;
        _vistaTexto.FontSize = _cfg.TamanoLetra * Escala;
        ElegirCertificadoDelPerfil();
        AjustarRecuadro();
        ActualizarVistaPrevia();
        ActualizarAlcance();
    }

    /// <summary>Antes de cambiar de perfil, el texto que se esté editando se queda en el actual.</summary>
    private void RecogerCambios() => _cfg.TextoFirma = CajaTexto.Text;

    private void AlCambiarPerfil(object sender, SelectionChangedEventArgs e)
    {
        if (_cargandoPerfiles || ListaPerfiles.SelectedItem is not PerfilFirma perfil || perfil.Id == _cfg.PerfilActivo)
            return;
        RecogerCambios();
        _cfg.CambiarPerfil(perfil.Id);
        _cfg.Guardar();
        AvisoPerfilNuevo.Visibility = Visibility.Collapsed;
        CargarPerfiles();
        MostrarPerfil();
    }

    private void AlNuevoPerfil(object sender, RoutedEventArgs e)
    {
        if (PedirNombre("Nuevo perfil",
                "Nombre del perfil, por ejemplo «Como administrador de X SL». Empieza con los mismos " +
                "ajustes que el actual: luego cambia el certificado, el texto o la imagen.", "") is not { } nombre)
            return;
        RecogerCambios();
        string origen = _cfg.Activo.Nombre;
        if (!Intentar(() => _cfg.CrearPerfil(nombre))) return;
        _cfg.Guardar();
        CargarPerfiles();
        MostrarPerfil();
        // El perfil nuevo es una copia: sin este aviso parecería que no ha pasado nada.
        AvisoPerfilNuevoTexto.Text = $"Perfil «{_cfg.Activo.Nombre}» creado como copia de «{origen}», por eso " +
            "todo se ve igual. Ahora cambia abajo lo que quieras que sea distinto: el certificado, la imagen " +
            "o el texto. Se guarda solo.";
        AvisoPerfilNuevo.Visibility = Visibility.Visible;
    }

    private void AlRenombrarPerfil(object sender, RoutedEventArgs e)
    {
        if (PedirNombre("Renombrar perfil", "Nombre nuevo del perfil:", _cfg.Activo.Nombre) is not { } nombre) return;
        if (!Intentar(() => _cfg.RenombrarPerfil(nombre))) return;
        _cfg.Guardar();
        CargarPerfiles();
    }

    private void AlEliminarPerfil(object sender, RoutedEventArgs e)
    {
        if (MessageBox.Show(this, $"¿Eliminar el perfil «{_cfg.Activo.Nombre}»? No afecta a los documentos ya firmados.",
                "Eliminar perfil", MessageBoxButton.OKCancel, MessageBoxImage.Question) != MessageBoxResult.OK)
            return;
        if (!Intentar(_cfg.EliminarPerfilActivo)) return;
        _cfg.Guardar();
        AvisoPerfilNuevo.Visibility = Visibility.Collapsed;
        CargarPerfiles();
        MostrarPerfil();
    }

    private bool Intentar(Action accion)
    {
        try
        {
            accion();
            return true;
        }
        catch (Exception ex) when (ex is ArgumentException or InvalidOperationException)
        {
            MessageBox.Show(this, ex.Message, "Perfiles", MessageBoxButton.OK, MessageBoxImage.Information);
            return false;
        }
    }

    /// <summary>Pequeño cuadro para escribir un nombre. Devuelve null si se cancela.</summary>
    private string? PedirNombre(string titulo, string explicacion, string inicial)
    {
        var caja = new TextBox { Text = inicial, MaxLength = 40, Margin = new Thickness(0, 10, 0, 16) };
        var aceptar = new Button { Content = "Aceptar", IsDefault = true, MinWidth = 96, Margin = new Thickness(0, 0, 8, 0) };
        var cancelar = new Button { Content = "Cancelar", IsCancel = true, MinWidth = 96 };
        var botones = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
        botones.Children.Add(aceptar);
        botones.Children.Add(cancelar);
        var contenido = new StackPanel { Margin = new Thickness(20), Width = 340 };
        contenido.Children.Add(new TextBlock { Text = explicacion, TextWrapping = TextWrapping.Wrap });
        contenido.Children.Add(caja);
        contenido.Children.Add(botones);

        var ventana = new Window
        {
            Title = titulo,
            Owner = this,
            Content = contenido,
            SizeToContent = SizeToContent.WidthAndHeight,
            ResizeMode = ResizeMode.NoResize,
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            ShowInTaskbar = false,
            Background = (Brush)FindResource("FondoPanel"),
            FontFamily = FontFamily
        };
        aceptar.Click += (_, _) => ventana.DialogResult = true;
        ventana.Loaded += (_, _) => { caja.Focus(); caja.SelectAll(); };
        return ventana.ShowDialog() == true ? caja.Text.Trim() : null;
    }

    /// <summary>Si la firma ya está colocada, la ajusta al tamaño del perfil sin moverla de sitio.</summary>
    private void AjustarRecuadro()
    {
        if (_paginaFirma < 0 || double.IsNaN(Canvas.GetLeft(_recuadro))) return;
        double centroX = Canvas.GetLeft(_recuadro) + _recuadro.Width / 2;
        double centroY = Canvas.GetTop(_recuadro) + _recuadro.Height / 2;
        MoverRecuadro(_paginaFirma, centroX, centroY);
    }

    // --- Certificado y aspecto --------------------------------------------------------

    private void CargarCertificados()
    {
        var candidatos = CertificateSelector.Buscar(_cfg);
        ListaCertificados.ItemsSource = candidatos;
        if (candidatos.Count == 0)
        {
            DetalleCertificado.Text = "No hay ningún certificado de firma vigente en el almacén de Windows.";
            CasillaPredeterminado.IsEnabled = false;
            return;
        }
        ListaCertificados.SelectedIndex = 0;
    }

    /// <summary>Selecciona el certificado del perfil; si no lo tiene o ya no está, el que proponga el programa.</summary>
    private void ElegirCertificadoDelPerfil()
    {
        if (ListaCertificados.ItemsSource is not List<Candidato> candidatos || candidatos.Count == 0) return;
        string huella = _cfg.Activo.Certificado;
        var delPerfil = candidatos.FirstOrDefault(c =>
            c.Certificado.Thumbprint.Equals(huella, StringComparison.OrdinalIgnoreCase));
        // El predeterminado por emisor, de antes de los perfiles, manda sobre el último usado.
        var ultimo = _cfg.EmisorPredeterminado.Length > 0 ? null : candidatos.FirstOrDefault(c =>
            c.Certificado.Thumbprint.Equals(_cfg.Activo.UltimoCertificado, StringComparison.OrdinalIgnoreCase));
        ListaCertificados.SelectedItem = delPerfil ?? ultimo ?? candidatos[0];
        AlCambiarCertificado(ListaCertificados, null!);
        if (delPerfil is null && huella.Length > 0)
            DetalleCertificado.Text = "El certificado de este perfil ya no está en el equipo o ha caducado: elige otro.";
    }

    private void AlCambiarCertificado(object sender, SelectionChangedEventArgs e)
    {
        var candidato = ListaCertificados.SelectedItem as Candidato;
        string huella = _cfg.Activo.Certificado;
        // Sin certificado fijo en el perfil vale el predeterminado de antes de los perfiles (por emisor).
        CasillaPredeterminado.IsChecked = candidato is not null && (huella.Length > 0
            ? candidato.Certificado.Thumbprint.Equals(huella, StringComparison.OrdinalIgnoreCase)
            : CertificateSelector.Contiene(candidato.Emisor, _cfg.EmisorPredeterminado));
        DetalleCertificado.Text = candidato is null
            ? ""
            : $"{candidato}\nVálido hasta el {candidato.Certificado.NotAfter:dd/MM/yyyy}";
        ActualizarVistaPrevia();
        ActualizarBoton();
    }

    /// <summary>Fija (o quita) el certificado elegido como el de este perfil y lo guarda.</summary>
    private void AlMarcarPredeterminado(object sender, RoutedEventArgs e)
    {
        if (ListaCertificados.SelectedItem is not Candidato candidato) return;
        bool marcado = CasillaPredeterminado.IsChecked == true;
        _cfg.Activo.Certificado = marcado ? candidato.Certificado.Thumbprint : "";
        if (!marcado) _cfg.EmisorPredeterminado = "";
        _cfg.Guardar();
    }

    /// <summary>Con o sin imagen se guarda en el perfil: unos perfiles la llevan y otros no.</summary>
    private void AlCambiarAspecto(object sender, RoutedEventArgs e)
    {
        _cfg.IncluirImagen = CasillaImagen.IsChecked == true;
        RecogerCambios();
        _cfg.Guardar();
        ActualizarVistaPrevia();
    }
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
        ActualizarRubricas();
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
        bool todas = TodasLasPaginas;
        string destino = RutaLibre(Path.Combine(
            SHGetKnownFolderPath(CarpetaDescargas, 0, IntPtr.Zero),
            WordExporter.LimpiarNombre(_nombre) + "_firmado.pdf"));

        BotonFirmar.IsEnabled = false;
        Estado.Text = "Firmando…";
        try
        {
            await Task.Run(() => PdfSignerService.Firmar(
                _rutaPdf, destino, candidato.Certificado, posicion, _cfg, incluirImagen, todas));
        }
        catch (Exception ex)
        {
            Estado.Text = "No se ha firmado.";
            BotonFirmar.IsEnabled = true;
            MessageBox.Show(this, ex.Message, "No se pudo firmar", MessageBoxButton.OK, MessageBoxImage.Error);
            return;
        }

        _cfg.UltimoEmisor = candidato.Emisor;
        _cfg.Activo.UltimoCertificado = candidato.Certificado.Thumbprint;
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
