using System.IO;
using System.Runtime.InteropServices;

namespace FirmaWord;

/// <summary>Exporta a PDF el documento activo del Word que ya está abierto.</summary>
public static class WordExporter
{
    private const int WdExportFormatPdf = 17;
    private const int WdExportOptimizeForPrint = 0;

    [DllImport("ole32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
    private static extern void CLSIDFromProgID(string progId, out Guid clsid);

    [DllImport("oleaut32.dll", PreserveSig = false)]
    private static extern void GetActiveObject(ref Guid clsid, IntPtr reserved,
        [MarshalAs(UnmanagedType.IUnknown)] out object instancia);

    /// <returns>Ruta del PDF generado y nombre del documento sin extensión.</returns>
    public static (string RutaPdf, string Nombre) ExportarDocumentoActivo(bool pdfA)
    {
        dynamic word;
        try
        {
            CLSIDFromProgID("Word.Application", out var clsid);
            GetActiveObject(ref clsid, IntPtr.Zero, out var instancia);
            word = instancia;
        }
        catch (COMException)
        {
            throw new InvalidOperationException("No hay ningún Word abierto.");
        }

        if ((int)word.Documents.Count == 0)
            throw new InvalidOperationException("Word no tiene ningún documento abierto.");

        dynamic doc = word.ActiveDocument;
        try
        {
            string nombre = Path.GetFileNameWithoutExtension((string)doc.Name);

            string carpeta = Path.Combine(Path.GetTempPath(), "FirmaWord");
            Directory.CreateDirectory(carpeta);
            string rutaPdf = Path.Combine(carpeta, LimpiarNombre(nombre) + ".pdf");

            // La conversión la hace el propio Word: fuentes incrustadas y mismo aspecto.
            doc.ExportAsFixedFormat(
                OutputFileName: rutaPdf,
                ExportFormat: WdExportFormatPdf,
                OpenAfterExport: false,
                OptimizeFor: WdExportOptimizeForPrint,
                UseISO19005_1: pdfA);

            return (rutaPdf, nombre);
        }
        finally
        {
            // Soltar Word cuanto antes: no debe quedar ninguna referencia viva al cerrar.
            Marshal.ReleaseComObject(doc);
            Marshal.ReleaseComObject(word);
        }
    }

    public static string LimpiarNombre(string nombre)
    {
        foreach (char c in Path.GetInvalidFileNameChars())
            nombre = nombre.Replace(c, '_');
        return string.IsNullOrWhiteSpace(nombre) ? "documento" : nombre;
    }
}
