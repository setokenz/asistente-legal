using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;

namespace FirmaWord.Boton
{
    // Interfaces estándar de los complementos de Office, declaradas aquí para no depender
    // de las bibliotecas de interoperabilidad de Office.
    [ComImport, Guid("B65AD801-ABAF-11D0-BB8B-00A0C90F2744"), InterfaceType(ComInterfaceType.InterfaceIsDual)]
    public interface IDTExtensibility2
    {
        [DispId(1)]
        void OnConnection([In, MarshalAs(UnmanagedType.IDispatch)] object application, [In] int connectMode,
            [In, MarshalAs(UnmanagedType.IDispatch)] object addInInst,
            [In, MarshalAs(UnmanagedType.SafeArray, SafeArraySubType = VarEnum.VT_VARIANT)] ref Array custom);

        [DispId(2)]
        void OnDisconnection([In] int removeMode,
            [In, MarshalAs(UnmanagedType.SafeArray, SafeArraySubType = VarEnum.VT_VARIANT)] ref Array custom);

        [DispId(3)]
        void OnAddInsUpdate(
            [In, MarshalAs(UnmanagedType.SafeArray, SafeArraySubType = VarEnum.VT_VARIANT)] ref Array custom);

        [DispId(4)]
        void OnStartupComplete(
            [In, MarshalAs(UnmanagedType.SafeArray, SafeArraySubType = VarEnum.VT_VARIANT)] ref Array custom);

        [DispId(5)]
        void OnBeginShutdown(
            [In, MarshalAs(UnmanagedType.SafeArray, SafeArraySubType = VarEnum.VT_VARIANT)] ref Array custom);
    }

    [ComImport, Guid("000C0396-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsDual)]
    public interface IRibbonExtensibility
    {
        [DispId(1)]
        [return: MarshalAs(UnmanagedType.BStr)]
        string GetCustomUI([In, MarshalAs(UnmanagedType.BStr)] string ribbonId);
    }

    /// <summary>Añade a la pestaña Inicio de Word el botón que abre el firmador.</summary>
    [ComVisible(true)]
    [Guid("7E2C4B1A-9D3F-4C58-A6E1-5B0F8D2C7A94")]
    [ProgId("FirmaWord.Boton")]
    [ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class Connect : IDTExtensibility2, IRibbonExtensibility
    {
        private const string Cinta =
            "<customUI xmlns='http://schemas.microsoft.com/office/2009/07/customui'>" +
            "<ribbon><tabs><tab idMso='TabHome'>" +
            "<group id='FirmaWordGrupo' label='FastSign'>" +
            "<button id='FirmaWordBoton' label='Firmar PDF' size='large' getImage='ObtenerImagen' " +
            "onAction='AlFirmar' screentip='Revisar y firmar' " +
            "supertip='Convierte este documento a PDF con sus fuentes, lo muestra para revisarlo " +
            "y lo firma con tu certificado digital. El PDF firmado se guarda en Descargas. " +
            "Una herramienta de cortesía de Táctica Legal, abogados · tacticalegal.pro · asistentelegal.si'/>" +
            "</group></tab></tabs></ribbon></customUI>";

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int MessageBox(IntPtr ventana, string texto, string titulo, uint tipo);

        public void OnConnection(object application, int connectMode, object addInInst, ref Array custom) { }
        public void OnDisconnection(int removeMode, ref Array custom) { }
        public void OnAddInsUpdate(ref Array custom) { }
        public void OnStartupComplete(ref Array custom) { }
        public void OnBeginShutdown(ref Array custom) { }

        public string GetCustomUI(string ribbonId)
        {
            return ribbonId == "Microsoft.Word.Document" ? Cinta : null;
        }

        /// <summary>Lo llama Word para pintar el icono del botón.</summary>
        public object ObtenerImagen(object control)
        {
            return Conversor.AImagenDeOffice(Icono.Crear(64));
        }

        /// <summary>Lo llama Word al pulsar el botón.</summary>
        public void AlFirmar(object control)
        {
            try
            {
                string carpeta = Path.GetDirectoryName(new Uri(typeof(Connect).Assembly.CodeBase).LocalPath);
                string firmador = Path.Combine(carpeta, "FirmaWord.exe");
                if (!File.Exists(firmador))
                    throw new FileNotFoundException("No se encuentra el firmador en " + firmador);
                Process.Start(new ProcessStartInfo(firmador) { UseShellExecute = false, WorkingDirectory = carpeta });
            }
            catch (Exception ex)
            {
                MessageBox(IntPtr.Zero, ex.Message, "FastSign", 0x30);
            }
        }
    }
}
