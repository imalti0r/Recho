using System;
using System.Runtime.InteropServices;
using System.Security.Cryptography.X509Certificates;

namespace Recho.Desktop;

/// <summary>
/// Checks a downloaded Windows file's Authenticode signature the way Explorer does: WinVerifyTrust decides whether the
/// signature is valid, and the certificate that signed it names the publisher. Used on NVIDIA's DLSS runtime before it
/// is put beside the game, so a truncated download or a substituted file is refused rather than loaded.
/// </summary>
internal static class Authenticode
{
    /// <summary>The publisher's name (the signer's subject) when the signature is valid, "" otherwise.</summary>
    public static string SignerOf(string path)
    {
        if (!IsSignedValidly(path)) return "";
        try
        {
#pragma warning disable SYSLIB0057  // (the loader API has no "certificate of a signed file" entry point)
            using var certificate = new X509Certificate2(X509Certificate.CreateFromSignedFile(path));
#pragma warning restore SYSLIB0057
            return certificate.Subject ?? "";
        }
        catch
        {
            return "";
        }
    }

    private static bool IsSignedValidly(string path)
    {
        var file = new WinTrustFileInfo
        {
            cbStruct = (uint)Marshal.SizeOf<WinTrustFileInfo>(),
            pcwszFilePath = path,
        };
        var data = new WinTrustData
        {
            cbStruct = (uint)Marshal.SizeOf<WinTrustData>(),
            pFile = Marshal.AllocHGlobal(Marshal.SizeOf<WinTrustFileInfo>()),
            dwUIChoice = 2,             // WTD_UI_NONE
            fdwRevocationChecks = 0,    // WTD_REVOKE_NONE: an offline machine still gets a verdict
            dwUnionChoice = 1,          // WTD_CHOICE_FILE
            dwStateAction = 0,
            dwProvFlags = 0x00000010,   // WTD_CACHE_ONLY_URL_RETRIEVAL: no network round trip here
        };
        try
        {
            Marshal.StructureToPtr(file, data.pFile, false);
            Guid action = WinTrustActionGenericVerifyV2;
            uint result = WinVerifyTrust(IntPtr.Zero, ref action, ref data);
            return result == 0;  // ERROR_SUCCESS
        }
        finally
        {
            Marshal.FreeHGlobal(data.pFile);
        }
    }

    private static readonly Guid WinTrustActionGenericVerifyV2 = new Guid("00AAC56B-CD44-11d0-8CC2-00C04FC295EE");

    [StructLayout(LayoutKind.Sequential)]
    private struct WinTrustFileInfo
    {
        public uint cbStruct;
        [MarshalAs(UnmanagedType.LPWStr)] public string pcwszFilePath;
        public IntPtr hFile;
        public IntPtr pgKnownSubject;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct WinTrustData
    {
        public uint cbStruct;
        public IntPtr pPolicyCallbackData;
        public IntPtr pSIPClientData;
        public uint dwUIChoice;
        public uint fdwRevocationChecks;
        public uint dwUnionChoice;
        public IntPtr pFile;
        public uint dwStateAction;
        public IntPtr hWVTStateData;
        [MarshalAs(UnmanagedType.LPWStr)] public string pwszURLReference;
        public uint dwProvFlags;
        public uint dwUIContext;
        public IntPtr pSignatureSettings;
    }

    [DllImport("wintrust.dll", ExactSpelling = true, SetLastError = true)]
    private static extern uint WinVerifyTrust(IntPtr hwnd, ref Guid action, ref WinTrustData data);
}
