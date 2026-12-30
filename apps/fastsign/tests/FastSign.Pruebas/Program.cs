// Prueba de extremo a extremo sin tocar los certificados reales:
// Word -> PDF, render de páginas, firma con un certificado de prueba en memoria y validación.
using System.IO;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using FastSign;
using iText.Kernel.Pdf;
using iText.Signatures;

string carpeta = args.Length > 0 ? args[0] : Path.GetTempPath();
int fallos = 0;
void Comprobar(string que, bool ok, string detalle = "")
{
    Console.WriteLine($"{(ok ? "OK   " : "FALLO")} {que} {detalle}");
    if (!ok) fallos++;
}

// 0. Aviso de versión nueva: comparación de versiones (sin red).
var v11 = new Version(1, 1, 0, 0); // Una instalación antigua ve la 1.2 como nueva.
Comprobar("Versión nueva: v1.2 es posterior a 1.1", Actualizaciones.EsMasNueva("v1.2", v11));
Comprobar("Versión nueva: 1.1.1 es posterior a 1.1", Actualizaciones.EsMasNueva("1.1.1", v11));
Comprobar("Versión nueva: v2 es posterior a 1.1", Actualizaciones.EsMasNueva("v2", v11));
Comprobar("Versión nueva: fastsign-v1.2 es posterior a 1.1", Actualizaciones.EsMasNueva("fastsign-v1.2", v11));
Comprobar("Sin aviso: v1.1 es la misma", !Actualizaciones.EsMasNueva("v1.1", v11));
Comprobar("Sin aviso: v1.0 es anterior", !Actualizaciones.EsMasNueva("v1.0", v11));
Comprobar("Sin aviso: etiqueta vacía o rara", !Actualizaciones.EsMasNueva("", v11) &&
    !Actualizaciones.EsMasNueva(null, v11) && !Actualizaciones.EsMasNueva("beta", v11));
Comprobar("La versión del programa es 1.3.1", Actualizaciones.VersionInstalada.ToString(3) == "1.3.1",
    $"({Actualizaciones.VersionInstalada})");

// 0 bis. «Actualizar ahora»: solo se acepta el paquete de este repositorio y con su huella.
const string UrlPaquete = "https://github.com/setokenz/asistente-legal/releases/download/v1.3/FastSign-windows-x64.zip";
string Publicacion(string nombre, string url, string? huella) =>
    "{\"tag_name\":\"v1.3\",\"assets\":[{\"name\":\"" + nombre + "\",\"browser_download_url\":\"" + url + "\"" +
    (huella is null ? "" : ",\"digest\":\"" + huella + "\"") + "}]}";
string huellaPrueba = "sha256:" + new string('a', 64);
Comprobar("Actualizar: paquete válido",
    Actualizaciones.LeerPublicacion(Publicacion("FastSign-windows-x64.zip", UrlPaquete, huellaPrueba)).Paquete is not null);
Comprobar("Actualizar: paquete de otro sitio rechazado",
    Actualizaciones.LeerPublicacion(Publicacion("FastSign-windows-x64.zip", "https://ejemplo.com/FastSign-windows-x64.zip", huellaPrueba)).Paquete is null);
Comprobar("Actualizar: paquete sin huella rechazado",
    Actualizaciones.LeerPublicacion(Publicacion("FastSign-windows-x64.zip", UrlPaquete, null)).Paquete is null);

// 0 ter. Perfiles: una configuración antigua pasa a «Mi firma» y cada perfil guarda sus ajustes.
var cfgPerfiles = System.Text.Json.JsonSerializer.Deserialize<AppConfig>("{\"TextoFirma\":\"Antiguo\",\"IncluirImagen\":false}")!;
cfgPerfiles.AsegurarPerfiles();
string perfilInicial = cfgPerfiles.PerfilActivo;
Comprobar("Perfiles: la configuración antigua pasa a «Mi firma»",
    cfgPerfiles.Perfiles.Count == 1 && cfgPerfiles.Activo.Nombre == "Mi firma" && cfgPerfiles.Activo.TextoFirma == "Antiguo");
cfgPerfiles.CrearPerfil("Como administrador");
cfgPerfiles.TextoFirma = "Nuevo";
cfgPerfiles.IncluirImagen = true;
cfgPerfiles.CambiarPerfil(perfilInicial);
Comprobar("Perfiles: cada uno conserva su texto y su imagen",
    cfgPerfiles.TextoFirma == "Antiguo" && !cfgPerfiles.IncluirImagen &&
    cfgPerfiles.Perfiles[1].TextoFirma == "Nuevo" && cfgPerfiles.Perfiles[1].IncluirImagen);

// 0 quater. Certificados: se ofrecen todos los de firma, aunque la configuración prefiera un titular.
using (var claveAc = RSA.Create(2048))
{
    const X509KeyUsageFlags Firma = X509KeyUsageFlags.DigitalSignature | X509KeyUsageFlags.NonRepudiation;
    X509Certificate2 Crear(string titular, string? emisor, X509KeyUsageFlags? uso, string? eku = null, int dias = 30)
    {
        var clave = RSA.Create(2048);
        var pet = new CertificateRequest(titular, clave, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
        if (uso is { } u) pet.CertificateExtensions.Add(new X509KeyUsageExtension(u, true));
        if (eku is not null) pet.CertificateExtensions.Add(new X509EnhancedKeyUsageExtension(new OidCollection { new Oid(eku) }, false));
        var desde = DateTimeOffset.Now.AddDays(-20);
        var hasta = DateTimeOffset.Now.AddDays(dias);
        if (emisor is null) return pet.CreateSelfSigned(desde, hasta);
        using var emitido = pet.Create(new X500DistinguishedName(emisor),
            X509SignatureGenerator.CreateForRSA(claveAc, RSASignaturePadding.Pkcs1), desde, hasta, RandomNumberGenerator.GetBytes(8));
        return emitido.CopyWithPrivateKey(clave);
    }

    const string Cliente = "1.3.6.1.5.5.7.3.2";
    var propio = Crear("CN=PERSONA PROPIA - 00000000T, G=PERSONA, SN=PROPIA", "CN=AC FNMT Usuarios", Firma);
    var ajeno = Crear("CN=PERSONA AJENA - 00000001R, G=PERSONA, SN=AJENA", "CN=AC FNMT Usuarios", Firma, dias: 900);
    var empresa = Crear("CN=00000001R PERSONA AJENA (R: B00000000), G=PERSONA, SN=AJENA, O=EMPRESA DE PRUEBA SL, OID.2.5.4.97=VATES-B00000000",
        "CN=UANATACA CA1 2021", Firma, dias: 900);
    var caducado = Crear("CN=CADUCADO", "CN=AC FNMT Usuarios", Firma, dias: -1);
    var servidor = Crear("CN=localhost", null, X509KeyUsageFlags.DigitalSignature | X509KeyUsageFlags.KeyEncipherment, "1.3.6.1.5.5.7.3.1");
    var equipo = Crear("CN=" + Guid.NewGuid(), "CN=MS-Organization-Access", null, Cliente);
    var interno = Crear("CN=trust_" + Guid.NewGuid(), null, X509KeyUsageFlags.DigitalSignature);
    var todos = new[] { empresa, ajeno, caducado, servidor, equipo, interno, propio };

    var cfgFiltro = new AppConfig { TitularContiene = "PROPIA", EmisoresAdmitidos = { "FNMT", "ACA" }, UltimoEmisor = "FNMT" };
    var ofrecidos = CertificateSelector.Elegir(todos, cfgFiltro).Select(c => c.Certificado).ToList();
    Comprobar("Certificados: salen los de otras personas y empresas", ofrecidos.Contains(ajeno) && ofrecidos.Contains(empresa));
    Comprobar("Certificados: el titular preferido sale primero", ofrecidos[0] == propio);
    Comprobar("Certificados: fuera caducados y técnicos", ofrecidos.Count == 3, $"({ofrecidos.Count} de {todos.Length})");
    Comprobar("Certificados: sin preferencias salen los mismos", CertificateSelector.Elegir(todos, new AppConfig()).Count == 3);
    Comprobar("Certificados: el de empresa muestra la empresa",
        new Candidato(empresa, "UANATACA").ToString() == "EMPRESA DE PRUEBA SL (Persona Ajena) — UANATACA" &&
        TextoSello.Empresa(propio) == "", $"({new Candidato(empresa, "UANATACA")})");
}

// 1. Word exporta a PDF un documento con fuentes que no son las estándar de PDF.
string pdf;
dynamic word = Activator.CreateInstance(Type.GetTypeFromProgID("Word.Application")!)!;
try
{
    word.Visible = true; // Visible para que Word se registre como instancia activa.
    dynamic doc = word.Documents.Add();
    doc.Content.Text = "AL JUZGADO DE PRIMERA INSTANCIA\r\rDocumento de prueba del firmador.\r" +
                       "Texto en Garamond y en Segoe UI para comprobar las fuentes incrustadas.";
    doc.Paragraphs[1].Range.Font.Name = "Garamond";
    doc.Paragraphs[3].Range.Font.Name = "Garamond";
    doc.Paragraphs[4].Range.Font.Name = "Segoe UI";
    Thread.Sleep(1500);
    (pdf, string nombre) = WordExporter.ExportarDocumentoActivo(pdfA: false);
    Comprobar("Word exporta el documento activo", File.Exists(pdf), $"({nombre})");
    doc.Close(SaveChanges: false);
}
finally
{
    word.Quit(SaveChanges: false);
}

// 2. Fuentes incrustadas.
using (var lectura = new PdfDocument(new PdfReader(pdf)))
{
    var fuentes = lectura.GetPage(1).GetResources().GetResource(PdfName.Font);
    int total = 0, incrustadas = 0;
    var nombres = new List<string>();
    foreach (var clave in fuentes.KeySet())
    {
        var fuente = fuentes.GetAsDictionary(clave);
        var descriptor = fuente.GetAsDictionary(PdfName.FontDescriptor)
            ?? fuente.GetAsArray(PdfName.DescendantFonts)?.GetAsDictionary(0)?.GetAsDictionary(PdfName.FontDescriptor);
        total++;
        nombres.Add(fuente.GetAsName(PdfName.BaseFont)?.GetValue() ?? "?");
        if (descriptor != null && (descriptor.ContainsKey(PdfName.FontFile) ||
            descriptor.ContainsKey(PdfName.FontFile2) || descriptor.ContainsKey(PdfName.FontFile3)))
            incrustadas++;
    }
    Comprobar("Fuentes incrustadas", total > 0 && total == incrustadas,
        $"({incrustadas}/{total}: {string.Join(", ", nombres)})");
}

// 3. Render de páginas para el visor.
var paginas = PdfPageRenderer.RenderizarAsync(pdf, 2.0).GetAwaiter().GetResult();
Comprobar("Render de páginas", paginas.Count == 1 && Math.Abs(paginas[0].AnchoPt - 595.3) < 1,
    $"({paginas.Count} pág., {paginas[0].AnchoPt:0.#} x {paginas[0].AltoPt:0.#} pt)");

// 4. Firma con un certificado de prueba que solo existe en memoria.
using var rsa = RSA.Create(2048);
var peticion = new CertificateRequest("CN=PRUEBA FIRMADOR", rsa, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
using var cert = peticion.CreateSelfSigned(DateTimeOffset.Now.AddDays(-1), DateTimeOffset.Now.AddDays(2));

// Imagen de prueba generada aquí mismo: el proyecto no incluye ninguna imagen de firma.
string imagenPrueba = Path.Combine(carpeta, "imagen_prueba.png");
File.WriteAllBytes(imagenPrueba, Convert.FromBase64String( // PNG de 1 x 1 píxel
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="));

var cfg = new AppConfig { ImagenFirma = imagenPrueba };
foreach (bool conImagen in new[] { true, false })
{
    string firmado = Path.Combine(carpeta, conImagen ? "prueba_firmado_con_imagen.pdf" : "prueba_firmado_sin_imagen.pdf");
    PdfSignerService.Firmar(pdf, firmado, cert,
        new PosicionFirma(1, 360, 80, cfg.AnchoFirma, cfg.AltoFirma), cfg, conImagen);

    using var documento = new PdfDocument(new PdfReader(firmado));
    var util = new SignatureUtil(documento);
    var firmas = util.GetSignatureNames();
    bool valida = false, completa = false;
    string subfiltro = "";
    if (firmas.Count == 1)
    {
        PdfPKCS7 datos = util.ReadSignatureData(firmas[0]);
        valida = datos.VerifySignatureIntegrityAndAuthenticity();
        completa = util.SignatureCoversWholeDocument(firmas[0]);
        subfiltro = util.GetSignature(firmas[0]).GetSubFilter().GetValue();
    }
    Comprobar($"Firma {(conImagen ? "con" : "sin")} imagen", firmas.Count == 1 && valida && completa,
        $"(válida={valida}, cubre todo={completa}, {subfiltro}) -> {firmado}");
}

// 5. Todas las páginas: una sola firma, que cubre también las rúbricas del margen.
string rubricado = Path.Combine(carpeta, "prueba_firmado_todas.pdf");
PdfSignerService.Firmar(pdf, rubricado, cert,
    new PosicionFirma(1, 360, 80, cfg.AnchoFirma, cfg.AltoFirma), cfg, true, todasLasPaginas: true);
using (var documento = new PdfDocument(new PdfReader(rubricado)))
{
    var util = new SignatureUtil(documento);
    var firmas = util.GetSignatureNames();
    Comprobar("Todas las páginas: una única firma válida", firmas.Count == 1 &&
        util.ReadSignatureData(firmas[0]).VerifySignatureIntegrityAndAuthenticity() &&
        util.SignatureCoversWholeDocument(firmas[0]), $"-> {rubricado}");
}
Comprobar("Rúbrica: una línea con el número de página",
    TextoSello.Rubrica("Firmado por\nAna", null, 2, 5) == "Firmado por Ana · Página 2 de 5");

// Un PDF ya firmado no se rubrica: dibujar encima invalidaría la firma anterior.
bool rechazado = false;
try
{
    PdfSignerService.Firmar(rubricado, Path.Combine(carpeta, "no_debe_existir.pdf"), cert,
        new PosicionFirma(1, 100, 200, cfg.AnchoFirma, cfg.AltoFirma), cfg, false, todasLasPaginas: true);
}
catch (InvalidOperationException) { rechazado = true; }
Comprobar("Un PDF ya firmado no se rubrica", rechazado);

Console.WriteLine(fallos == 0 ? "TODO CORRECTO" : $"{fallos} FALLO(S)");
return fallos;
