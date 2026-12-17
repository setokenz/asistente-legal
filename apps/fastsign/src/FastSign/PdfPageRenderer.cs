using System.IO;
using System.Windows.Media.Imaging;
using Windows.Data.Pdf;
using Windows.Storage;
using Windows.Storage.Streams;

namespace FirmaWord;

/// <summary>Una página renderizada, con su tamaño real en puntos PDF.</summary>
public sealed record PaginaPdf(BitmapSource Imagen, double AnchoPt, double AltoPt);

/// <summary>Renderiza las páginas con el motor de PDF de Windows.</summary>
public static class PdfPageRenderer
{
    public static async Task<List<PaginaPdf>> RenderizarAsync(string rutaPdf, double pixelesPorPunto)
    {
        var archivo = await StorageFile.GetFileFromPathAsync(rutaPdf);
        var documento = await PdfDocument.LoadFromFileAsync(archivo);
        var paginas = new List<PaginaPdf>();

        for (uint i = 0; i < documento.PageCount; i++)
        {
            using var pagina = documento.GetPage(i);

            // Windows da el tamaño en unidades de 1/96 de pulgada; el PDF usa 1/72.
            double anchoPt = pagina.Size.Width * 72.0 / 96.0;
            double altoPt = pagina.Size.Height * 72.0 / 96.0;

            using var flujo = new InMemoryRandomAccessStream();
            var opciones = new PdfPageRenderOptions
            {
                DestinationWidth = (uint)Math.Round(anchoPt * pixelesPorPunto)
            };
            await pagina.RenderToStreamAsync(flujo, opciones);

            var imagen = new BitmapImage();
            imagen.BeginInit();
            imagen.CacheOption = BitmapCacheOption.OnLoad;
            imagen.StreamSource = flujo.AsStream();
            imagen.EndInit();
            imagen.Freeze();

            paginas.Add(new PaginaPdf(imagen, anchoPt, altoPt));
        }

        return paginas;
    }
}
