using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace FastSign;

/// <summary>
/// Ajustes del firmador. Se guardan en %APPDATA%\FastSign\config.json.
/// Los ajustes de la firma (texto, imagen, tamaño, todas las páginas…) que aparecen aquí son los del
/// perfil activo: se copian del perfil al elegirlo y vuelven a él cada vez que se guarda.
/// </summary>
public sealed class AppConfig
{
    /// <summary>Perfiles de firma guardados. Siempre hay al menos uno tras <see cref="Cargar"/>.</summary>
    public List<PerfilFirma> Perfiles { get; set; } = new();

    /// <summary>Id del perfil en uso.</summary>
    public string PerfilActivo { get; set; } = "";

    [JsonIgnore]
    public PerfilFirma Activo => Perfiles.FirstOrDefault(p => p.Id == PerfilActivo)
        ?? throw new InvalidOperationException("No hay ningún perfil activo.");

    /// <summary>Los certificados cuyo titular contiene este texto salen primero. No oculta los demás.</summary>
    public string TitularContiene { get; set; } = "";

    /// <summary>
    /// Los certificados de estos emisores salen antes que el resto. No oculta los demás.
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
        // Un archivo por perfil, para que cambiar la imagen de uno no cambie la de los demás.
        string sufijo = Perfiles.Count > 0 ? "-" + PerfilActivo : "";
        string destino = Path.Combine(CarpetaDatos, "firma" + sufijo + Path.GetExtension(origen).ToLowerInvariant());
        if (!string.Equals(Path.GetFullPath(origen), destino, StringComparison.OrdinalIgnoreCase))
            File.Copy(origen, destino, overwrite: true);
        string anterior = ImagenFirma;
        ImagenFirma = destino;
        if (Perfiles.Count > 0) VolcarEnActivo();
        BorrarImagenSiHuerfana(anterior);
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
        AppConfig? cfg = null;
        try
        {
            if (!File.Exists(Ruta)) TraerDeFirmaWord();
            if (File.Exists(Ruta))
                cfg = JsonSerializer.Deserialize<AppConfig>(File.ReadAllText(Ruta));
        }
        catch (Exception)
        {
            // Un config ilegible no debe impedir firmar: se usan los valores por defecto.
        }
        cfg ??= new AppConfig();
        bool cambia = cfg.AsegurarPerfiles();
        if (cambia || !File.Exists(Ruta)) cfg.Guardar();
        return cfg;
    }

    // --- Perfiles -----------------------------------------------------------------------

    /// <summary>
    /// Deja al menos un perfil y uno activo, y carga sus ajustes. Una configuración de antes de los
    /// perfiles se convierte en el perfil «Mi firma». Devuelve true si ha tenido que cambiar algo.
    /// </summary>
    public bool AsegurarPerfiles()
    {
        bool cambia = false;
        if (Perfiles.Count == 0)
        {
            var primero = new PerfilFirma { Nombre = "Mi firma" };
            primero.CopiarDe(this);
            Perfiles.Add(primero);
            cambia = true;
        }
        if (!Perfiles.Any(p => p.Id == PerfilActivo))
        {
            PerfilActivo = Perfiles[0].Id;
            cambia = true;
        }
        Activo.AplicarA(this);
        return cambia;
    }

    /// <summary>Pasa al perfil indicado, guardando antes en el actual lo que se haya cambiado.</summary>
    public void CambiarPerfil(string id)
    {
        if (!Perfiles.Any(p => p.Id == id)) throw new ArgumentException("Ese perfil no existe.", nameof(id));
        VolcarEnActivo();
        PerfilActivo = id;
        Activo.AplicarA(this);
    }

    /// <summary>Crea un perfil con los mismos ajustes que el actual y lo deja activo.</summary>
    public PerfilFirma CrearPerfil(string nombre)
    {
        ComprobarNombre(nombre, excepto: null);
        VolcarEnActivo();
        var nuevo = new PerfilFirma { Nombre = nombre.Trim(), Certificado = Activo.Certificado, UltimoCertificado = Activo.UltimoCertificado };
        nuevo.CopiarDe(this);
        Perfiles.Add(nuevo);
        PerfilActivo = nuevo.Id;
        return nuevo;
    }

    public void RenombrarPerfil(string nombre)
    {
        ComprobarNombre(nombre, excepto: Activo);
        Activo.Nombre = nombre.Trim();
    }

    /// <summary>Elimina el perfil activo (si no es el único) y pasa al primero de los que quedan.</summary>
    public void EliminarPerfilActivo()
    {
        if (Perfiles.Count <= 1) throw new InvalidOperationException("Tiene que quedar al menos un perfil.");
        var eliminado = Activo;
        Perfiles.Remove(eliminado);
        PerfilActivo = Perfiles[0].Id;
        Activo.AplicarA(this);
        BorrarImagenSiHuerfana(eliminado.ImagenFirma);
    }

    private void ComprobarNombre(string nombre, PerfilFirma? excepto)
    {
        if (string.IsNullOrWhiteSpace(nombre)) throw new ArgumentException("Escribe un nombre para el perfil.");
        if (Perfiles.Any(p => p != excepto && p.Nombre.Equals(nombre.Trim(), StringComparison.OrdinalIgnoreCase)))
            throw new ArgumentException($"Ya hay un perfil llamado «{nombre.Trim()}».");
    }

    private void VolcarEnActivo()
    {
        if (Perfiles.Any(p => p.Id == PerfilActivo)) Activo.CopiarDe(this);
    }

    /// <summary>Borra una imagen copiada por el programa si ya no la usa ningún perfil.</summary>
    private void BorrarImagenSiHuerfana(string ruta)
    {
        if (string.IsNullOrWhiteSpace(ruta) || ruta == ImagenFirma) return;
        if (Perfiles.Any(p => string.Equals(p.ImagenFirma, ruta, StringComparison.OrdinalIgnoreCase))) return;
        if (!string.Equals(Path.GetDirectoryName(ruta), CarpetaDatos, StringComparison.OrdinalIgnoreCase)) return;
        try { File.Delete(ruta); } catch (IOException) { } catch (UnauthorizedAccessException) { }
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
        VolcarEnActivo();
        Directory.CreateDirectory(Path.GetDirectoryName(Ruta)!);
        File.WriteAllText(Ruta, JsonSerializer.Serialize(this, Opciones));
    }
}

/// <summary>
/// Un perfil de firma: con qué certificado y con qué aspecto se firma. Sirve, por ejemplo, para
/// firmar unas veces en nombre propio y otras como representante, cada una con su sello.
/// </summary>
public sealed class PerfilFirma
{
    public string Id { get; set; } = Guid.NewGuid().ToString("N")[..12];
    public string Nombre { get; set; } = "";

    /// <summary>Huella del certificado de este perfil. Vacío = el que proponga el programa.</summary>
    public string Certificado { get; set; } = "";

    /// <summary>Huella del último certificado con que se firmó en este perfil; se propone al abrir.</summary>
    public string UltimoCertificado { get; set; } = "";

    public string TextoFirma { get; set; } = "";
    public string ImagenFirma { get; set; } = "";
    public bool IncluirImagen { get; set; } = true;
    public bool FirmarTodasLasPaginas { get; set; }
    public float TamanoLetra { get; set; } = 8f;
    public float AnchoFirma { get; set; } = 190f;
    public float AltoFirma { get; set; } = 62f;
    public string Motivo { get; set; } = "";
    public string Lugar { get; set; } = "";

    public override string ToString() => Nombre;

    /// <summary>Guarda en el perfil los ajustes de firma que tiene ahora la configuración.</summary>
    public void CopiarDe(AppConfig cfg)
    {
        TextoFirma = cfg.TextoFirma;
        ImagenFirma = cfg.ImagenFirma;
        IncluirImagen = cfg.IncluirImagen;
        FirmarTodasLasPaginas = cfg.FirmarTodasLasPaginas;
        TamanoLetra = cfg.TamanoLetra;
        AnchoFirma = cfg.AnchoFirma;
        AltoFirma = cfg.AltoFirma;
        Motivo = cfg.Motivo;
        Lugar = cfg.Lugar;
    }

    /// <summary>Pone en la configuración los ajustes de este perfil.</summary>
    public void AplicarA(AppConfig cfg)
    {
        cfg.TextoFirma = TextoFirma;
        cfg.ImagenFirma = ImagenFirma;
        cfg.IncluirImagen = IncluirImagen;
        cfg.FirmarTodasLasPaginas = FirmarTodasLasPaginas;
        cfg.TamanoLetra = TamanoLetra;
        cfg.AnchoFirma = AnchoFirma;
        cfg.AltoFirma = AltoFirma;
        cfg.Motivo = Motivo;
        cfg.Lugar = Lugar;
    }
}
