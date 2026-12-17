using System.IO;
using System.Text.Json;

namespace FastSign;

/// <summary>Ajustes del firmador. Se guardan en %APPDATA%\FastSign\config.json.</summary>
public sealed class AppConfig
{
    /// <summary>Texto que debe aparecer en el titular del certificado. Vacío = cualquier titular.</summary>
    public string TitularContiene { get; set; } = "";

    /// <summary>
    /// Emisores admitidos (basta con que el emisor contenga uno de ellos). Vacío = cualquier emisor.
    /// </summary>
    public List<string> EmisoresAdmitidos { get; set; } = new();

    /// <summary>Emisor usado la última vez; se preselecciona al abrir.</summary>
    public string UltimoEmisor { get; set; } = "";

    /// <summary>Emisor del certificado predeterminado. Vacío = el último usado.</summary>
    public string EmisorPredeterminado { get; set; } = "";

    /// <summary>
    /// Imagen de la firma (PNG o JPG), elegida desde la ventana. Vacío = la que haya en
    /// Recursos\firma.jpg o firma.png junto al programa, si existe.
    /// </summary>
    public string ImagenFirma { get; set; } = "";

    /// <summary>Si la casilla «Incluir imagen» aparece marcada al abrir.</summary>
    public bool IncluirImagen { get; set; } = true;

    /// <summary>Ruta de la imagen que se usará, o null si no hay ninguna disponible.</summary>
    public string? RutaImagen()
    {
        if (!string.IsNullOrWhiteSpace(ImagenFirma))
            return File.Exists(ImagenFirma) ? ImagenFirma : null;

        foreach (string nombre in new[] { "firma.png", "firma.jpg" })
        {
            string ruta = Path.Combine(AppContext.BaseDirectory, "Recursos", nombre);
            if (File.Exists(ruta)) return ruta;
        }
        return null;
    }

    /// <summary>
    /// Copia la imagen elegida a la carpeta de datos del programa y la deja como predeterminada.
    /// Se copia para que siga disponible aunque el original se mueva o se borre.
    /// </summary>
    public void EstablecerImagen(string origen)
    {
        Directory.CreateDirectory(CarpetaDatos);
        string destino = Path.Combine(CarpetaDatos, "firma" + Path.GetExtension(origen).ToLowerInvariant());
        if (!string.Equals(Path.GetFullPath(origen), destino, StringComparison.OrdinalIgnoreCase))
            File.Copy(origen, destino, overwrite: true);
        ImagenFirma = destino;
        IncluirImagen = true;
        Guardar();
    }

    public static string CarpetaDatos => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "FastSign");

    /// <summary>Carpeta de datos de cuando el programa se llamaba FirmaWord.</summary>
    private static string CarpetaDatosAnterior => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "FirmaWord");

    /// <summary>Texto de la firma. Admite {nombre} (sin NIF), {nif}, {emisor} y {fecha}.</summary>
    public string TextoFirma { get; set; } = "Firmado digitalmente por\n{nombre}\n{fecha}";

    public float TamanoLetra { get; set; } = 8f;

    /// <summary>Tamaño del recuadro de firma, en puntos PDF (72 por pulgada).</summary>
    public float AnchoFirma { get; set; } = 190f;
    public float AltoFirma { get; set; } = 62f;

    /// <summary>Rubricar el resto de páginas además de firmar. Se recuerda la última elección.</summary>
    public bool FirmarTodasLasPaginas { get; set; } = false;

    /// <summary>Abrir el documento ya en la última página, que es donde suele ir la firma.</summary>
    public bool AbrirAlFinal { get; set; } = true;

    public string Motivo { get; set; } = "";
    public string Lugar { get; set; } = "";

    /// <summary>Exportar desde Word como PDF/A.</summary>
    public bool PdfA { get; set; } = false;

    /// <summary>URL de sello de tiempo (TSA). Vacío = sin sello de tiempo.</summary>
    public string UrlSelloTiempo { get; set; } = "";

    /// <summary>Avisar en la ventana cuando haya una versión nueva publicada.</summary>
    public bool AvisarVersionNueva { get; set; } = true;

    /// <summary>Cuándo se consultó GitHub por última vez (como mucho una vez al día).</summary>
    public DateTime UltimaComprobacion { get; set; }

    /// <summary>Última versión publicada que se vio en esa consulta (p. ej. «v1.1»).</summary>
    public string UltimaVersionPublicada { get; set; } = "";

    /// <summary>Dirección del paquete de esa versión en GitHub. Vacío = no hay paquete instalable.</summary>
    public string PaquetePublicado { get; set; } = "";

    /// <summary>Huella SHA-256 que GitHub publica de ese paquete; la descarga debe coincidir.</summary>
    public string HuellaPaquetePublicado { get; set; } = "";

    /// <summary>Hasta cuándo no se muestra el aviso, tras pulsar «Más tarde».</summary>
    public DateTime AvisoPospuestoHasta { get; set; }

    private static string Ruta =>Path.Combine(CarpetaDatos, "config.json");

    private static readonly JsonSerializerOptions Opciones = new() { WriteIndented = true };

    public static AppConfig Cargar()
    {
        try
        {
            if (!File.Exists(Ruta)) TraerDeFirmaWord();
            if (File.Exists(Ruta))
                return JsonSerializer.Deserialize<AppConfig>(File.ReadAllText(Ruta)) ?? new AppConfig();
        }
        catch (Exception)
        {
            // Un config ilegible no debe impedir firmar: se usan los valores por defecto.
        }
        var nuevo = new AppConfig();
        nuevo.Guardar();
        return nuevo;
    }

    /// <summary>
    /// La primera vez tras actualizar desde FirmaWord, copia su configuración y su imagen de firma
    /// a la carpeta nueva. La carpeta antigua no se toca.
    /// </summary>
    private static void TraerDeFirmaWord()
    {
        string anterior = Path.Combine(CarpetaDatosAnterior, "config.json");
        if (!File.Exists(anterior)) return;

        Directory.CreateDirectory(CarpetaDatos);
        foreach (string archivo in Directory.GetFiles(CarpetaDatosAnterior))
        {
            string copiado = Path.Combine(CarpetaDatos, Path.GetFileName(archivo));
            if (!File.Exists(copiado)) File.Copy(archivo, copiado);
        }

        // La imagen se guardaba con su ruta completa: hay que apuntarla a la copia nueva.
        var cfg = JsonSerializer.Deserialize<AppConfig>(File.ReadAllText(Ruta));
        if (cfg is null || string.IsNullOrWhiteSpace(cfg.ImagenFirma)) return;
        string copia = Path.Combine(CarpetaDatos, Path.GetFileName(cfg.ImagenFirma));
        if (cfg.ImagenFirma.StartsWith(CarpetaDatosAnterior, StringComparison.OrdinalIgnoreCase) && File.Exists(copia))
        {
            cfg.ImagenFirma = copia;
            cfg.Guardar();
        }
    }

    public void Guardar()
    {
        Directory.CreateDirectory(Path.GetDirectoryName(Ruta)!);
        File.WriteAllText(Ruta, JsonSerializer.Serialize(this, Opciones));
    }
}
