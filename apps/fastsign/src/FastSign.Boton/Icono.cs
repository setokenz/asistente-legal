using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace FirmaWord.Boton
{
    /// <summary>Dibuja el icono del botón: una rúbrica blanca con su pluma sobre una ficha petróleo.</summary>
    public static class Icono
    {
        public static Bitmap Crear(int lado)
        {
            float u = lado / 32f; // El dibujo está pensado sobre una rejilla de 32 x 32.
            var bmp = new Bitmap(lado, lado, System.Drawing.Imaging.PixelFormat.Format32bppArgb);
            using (var g = Graphics.FromImage(bmp))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                g.Clear(Color.Transparent);
                g.ScaleTransform(u, u);

                // Ficha de fondo en el petróleo corporativo de Táctica Legal: color plano, esquinas rectas.
                using (var fondo = new SolidBrush(Color.FromArgb(0x1E, 0x5A, 0x66)))
                    g.FillRectangle(fondo, 1, 1, 30, 30);

                // Línea de firma.
                using (var linea = new Pen(Color.FromArgb(190, Color.White), 1.4f)
                           { StartCap = LineCap.Round, EndCap = LineCap.Round })
                    g.DrawLine(linea, 6f, 25.5f, 26f, 25.5f);

                // Rúbrica.
                using (var trazo = new Pen(Color.White, 2.2f)
                           { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round })
                using (var rubrica = new GraphicsPath())
                {
                    rubrica.AddBezier(5.5f, 21f, 7.5f, 11f, 11.5f, 10.5f, 10.5f, 17f);
                    rubrica.AddBezier(10.5f, 17f, 9.5f, 24f, 13.5f, 15f, 15.5f, 18f);
                    rubrica.AddBezier(15.5f, 18f, 17f, 21.5f, 18.5f, 21f, 20.5f, 19.5f);
                    g.DrawPath(trazo, rubrica);
                }

                // Pluma, en diagonal, con la punta donde termina la rúbrica.
                using (var cuerpo = new Pen(Color.White, 3.6f) { StartCap = LineCap.Flat, EndCap = LineCap.Round })
                    g.DrawLine(cuerpo, 22.6f, 15.4f, 27f, 8f);
                using (var punta = new SolidBrush(Color.White))
                    g.FillPolygon(punta, new[]
                    {
                        new PointF(20.4f, 19.6f), new PointF(21.1f, 14.5f), new PointF(24.2f, 16.3f)
                    });
            }
            return bmp;
        }

        private static GraphicsPath Redondeado(float x, float y, float ancho, float alto, float radio)
        {
            float d = radio * 2;
            var p = new GraphicsPath();
            p.AddArc(x, y, d, d, 180, 90);
            p.AddArc(x + ancho - d, y, d, d, 270, 90);
            p.AddArc(x + ancho - d, y + alto - d, d, d, 0, 90);
            p.AddArc(x, y + alto - d, d, d, 90, 90);
            p.CloseFigure();
            return p;
        }
    }

    /// <summary>Convierte la imagen al formato que pide la cinta de Office.</summary>
    internal sealed class Conversor : AxHost
    {
        private Conversor() : base(string.Empty) { }

        public static object AImagenDeOffice(Image imagen)
        {
            return GetIPictureDispFromPicture(imagen);
        }
    }
}
