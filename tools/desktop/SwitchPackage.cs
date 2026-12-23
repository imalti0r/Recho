namespace Recho.Desktop;

using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using LibHac;
using LibHac.Common;
using LibHac.Common.Keys;
using LibHac.Fs;
using LibHac.Fs.Fsa;
using LibHac.FsSystem;
using LibHac.Ncm;
using LibHac.Spl;
using LibHac.Tools.Fs;
using LibHac.Tools.FsSystem;
using LibHac.Tools.FsSystem.NcaUtils;
using LibHac.Tools.FsSystem.RomFs;
using LibHac.Tools.Ncm;
using ZstdSharp;
using IoFile = System.IO.File;
using IoPath = System.IO.Path;
using IoStream = System.IO.Stream;

/// <summary>
/// What a player's game package (.nsp, .xci, .nsz or .xcz) holds, read without unpacking the big NCAs.
/// </summary>
public sealed class PackageInspection
{
    /// <summary>"NSP", "XCI", "NSZ" or "XCZ" once the container was opened; "" otherwise.</summary>
    public string Kind = "";
    public bool Compressed;
    public bool HasApplication;
    public bool HasPatch;
    /// <summary>The application's title ID, 16 hex digits (lower case).</summary>
    public string BaseTitleId = "";
    /// <summary>The patch's title ID, 16 hex digits (lower case); "" without a patch.</summary>
    public string PatchTitleId = "";
    /// <summary>The control data's display version ("1.1.0"), or "" when it could not be read.</summary>
    public string DisplayVersion = "";
    /// <summary>The game's name from the control data, or "".</summary>
    public string Name = "";
    /// <summary>Why the package could not be read; "" when it could.</summary>
    public string Error = "";
}

/// <summary>
/// Reads the player's own Switch game packages: the container (PFS0 for NSP/NSZ, game card for XCI/XCZ), the NCAs
/// inside (LibHac, MIT, (c) 2018-2023 The LibHac Team), and the NCZ compression of NSZ/XCZ (the format of nsz by
/// nicoboss, read here with ZstdSharp, MIT). Key values stay in LibHac's in-memory key set: they are never shown,
/// logged or copied anywhere.
///
/// The extraction follows nx_extract (MIT, (c) 2026 seedds): tickets inside the package unlock the title keys, a
/// patch's NCAs are layered over the base game's (BKTR) to give the merged ExeFS and RomFS, and NCAs of another title
/// in a merged package are left out.
/// </summary>
public static class SwitchPackage
{
    /// <summary>Echoes of Wisdom's base title ID and the update's, and the version Recho installs.</summary>
    public const string GameTitleId = "01008CF01BAAC000";
    public const string GameUpdateTitleId = "01008CF01BAAC800";
    public const string RequiredVersion = "1.1.0";

    private static readonly string[] SupportedExtensions = { ".nsp", ".xci", ".nsz", ".xcz" };

    /// <summary>True for the file extensions the installer can install from.</summary>
    public static bool IsPackageFile(string path)
    {
        string ext = ExtensionOf(path);
        return SupportedExtensions.Contains(ext, StringComparer.OrdinalIgnoreCase);
    }

    /// <summary>True for the compressed containers that have to be turned into an NSP before LibHac reads them.</summary>
    public static bool IsCompressedFile(string path)
    {
        string ext = ExtensionOf(path);
        return string.Equals(ext, ".nsz", StringComparison.OrdinalIgnoreCase) ||
               string.Equals(ext, ".xcz", StringComparison.OrdinalIgnoreCase);
    }

    private static string ExtensionOf(string path)
    {
        try
        {
            return IoPath.GetExtension((path ?? "").Trim());
        }
        catch
        {
            return "";
        }
    }

    /// <summary>A sentence saying what is wrong with the keys file, or "" when LibHac could read it.</summary>
    public static string KeyError(string keysPath)
    {
        try
        {
            LoadKeys(keysPath);
            return "";
        }
        catch (PackageException ex)
        {
            return ex.Message;
        }
        catch
        {
            return Strings.T("无法读取密钥文件：请确认选择的是 prod.keys 格式的密钥文件。");
        }
    }

    /// <summary>
    /// Reads a package's content metas (the small CNMT NCAs, which stay uncompressed even in an NSZ) and the control
    /// data's display version and name. Never throws: failures come back in <see cref="PackageInspection.Error"/>.
    /// </summary>
    public static PackageInspection Inspect(string keysPath, string packagePath)
    {
        var result = new PackageInspection();
        try
        {
            if (string.IsNullOrWhiteSpace(packagePath) || !IoFile.Exists(packagePath))
                throw new PackageException(Strings.F("找不到游戏文件：{0}", (packagePath ?? "")));
            KeySet keys = LoadKeys(keysPath);
            using Container container = OpenContainer(keys, packagePath, result);
            ImportTickets(keys, container);

            List<MetaInfo> metas = ReadMetas(keys, container);
            MetaInfo app = null, patch = null;
            foreach (MetaInfo m in metas)
            {
                if (m.Type == ContentMetaType.Application && (app == null || m.TitleId < app.TitleId)) app = m;
                if (m.Type == ContentMetaType.Patch && (patch == null || m.TitleId < patch.TitleId)) patch = m;
            }
            result.HasApplication = app != null;
            result.HasPatch = patch != null;
            result.BaseTitleId = app != null ? app.TitleId.ToString("x16") : "";
            result.PatchTitleId = patch != null ? patch.TitleId.ToString("x16") : "";

            // The control NCA that matches the package's newest content: the patch's if it carries one, else the app's.
            string controlId = patch?.ControlId ?? app?.ControlId;
            if (!string.IsNullOrEmpty(controlId))
            {
                byte[] nacp = ReadNacp(keys, container, controlId);
                if (nacp != null)
                {
                    result.DisplayVersion = DisplayVersion(nacp);
                    result.Name = TitleName(nacp);
                }
            }
        }
        catch (PackageException ex)
        {
            result.Error = ex.Message;
        }
        catch (HorizonResultException)
        {
            result.Error = Strings.T("无法解析这个游戏文件：密钥不匹配或文件已损坏。");
        }
        catch (Exception)
        {
            result.Error = Strings.T("无法解析这个游戏文件：它不是完整的 NSP / XCI / NSZ / XCZ，或文件已损坏。");
        }
        return result;
    }

    /// <summary>
    /// Unpacks the game into <paramref name="outDir"/> as exefs/ and romfs/ (plus control.nacp and icon.jpg when the
    /// control data holds them). <paramref name="updatePath"/> may be empty: a merged package used as the base game
    /// already carries its patch. <paramref name="report"/> gets 0..1 and a Chinese status line.
    /// </summary>
    public static void Extract(string keysPath, string basePath, string updatePath, string outDir, Action<double, string> report)
    {
        report ??= (_, _) => { };
        if (string.IsNullOrWhiteSpace(basePath) || !IoFile.Exists(basePath))
            throw new PackageException(Strings.F("找不到本体游戏文件：{0}", (basePath ?? "")));
        if (!string.IsNullOrWhiteSpace(updatePath) && !IoFile.Exists(updatePath))
            throw new PackageException(Strings.F("找不到更新包：{0}", updatePath));

        KeySet keys = LoadKeys(keysPath);
        Directory.CreateDirectory(outDir);
        string tempDir = IoPath.Combine(outDir, ".extract");
        if (Directory.Exists(tempDir))
        {
            try
            {
                Directory.Delete(tempDir, true);
            }
            catch
            {
            }
        }

        var disposables = new List<IDisposable>();
        try
        {
            // A merged package (base and update in one file) chosen only as the base game brings its own patch.
            if (string.IsNullOrWhiteSpace(updatePath))
            {
                PackageInspection baseInfo = Inspect(keysPath, basePath);
                if (baseInfo.Error.Length > 0) throw new PackageException(Strings.F("本体文件：{0}", baseInfo.Error));
                if (baseInfo.HasPatch) updatePath = basePath;
            }

            // 1. Compressed containers (NSZ / XCZ) become a plain NSP in .extract/ first; others are read where they are.
            if (IsCompressedFile(basePath) || IsCompressedFile(updatePath))
                report(0, Strings.T("正在读取压缩的游戏文件…"));
            string baseOpen = Materialize(keys, basePath, tempDir,
                p => report(p * 0.22, Strings.F("正在解压本体（{0}）…", KindOf(basePath))));
            string updateOpen = null;
            if (!string.IsNullOrWhiteSpace(updatePath))
            {
                updateOpen = SamePath(updatePath, basePath)
                    ? baseOpen
                    : Materialize(keys, updatePath, tempDir,
                        p => report(0.22 + p * 0.13, Strings.F("正在解压更新包（{0}）…", KindOf(updatePath))));
            }
            report(0.35, Strings.T("正在读取游戏内容…"));

            // 2. The NCAs: the base game's per its Application meta, the update's per its Patch meta.
            OpenedPackage basePkg = OpenNsp(keys, baseOpen, ContentMetaType.Application, null);
            disposables.Add(basePkg);
            Nca baseProg = Pick(basePkg.Ncas, NcaContentType.Program)
                           ?? throw new PackageException(Strings.T("本体文件里没有游戏程序（Program NCA）。"));
            ulong appId = baseProg.Header.TitleId;

            OpenedPackage updatePkg = null;
            if (updateOpen != null)
            {
                updatePkg = OpenNsp(keys, updateOpen, ContentMetaType.Patch, appId | 0x800);
                disposables.Add(updatePkg);
            }
            Nca updateProg = updatePkg != null
                ? Pick(updatePkg.Ncas, NcaContentType.Program, appId)
                  ?? throw new PackageException(Strings.T("更新包里没有这个游戏的更新程序（Program NCA）。"))
                : null;
            Nca control = Pick(updatePkg?.Ncas ?? basePkg.Ncas, NcaContentType.Control, appId);
            if (control != null)
            {
                try
                {
                    WriteControl(control, outDir);
                }
                catch (HorizonResultException)
                {
                    // Missing or unreadable control data is not a reason to stop: the game files may still be intact.
                }
            }

            if (updateProg == null && IsSparse(baseProg))
                throw new PackageException(Strings.T("本体是稀疏 NCA，只有配合 1.1.0 更新包才能读取。"));

            // 3. ExeFS: the update's Code section is complete; layering it over the base gives the same files.
            IFileSystem exefs = updateProg != null
                ? baseProg.OpenFileSystemWithPatch(updateProg, NcaSectionType.Code, IntegrityCheckLevel.ErrorOnInvalid)
                : baseProg.OpenFileSystem(NcaSectionType.Code, IntegrityCheckLevel.ErrorOnInvalid);
            if (exefs is IDisposable exefsDisposable) disposables.Add(exefsDisposable);
            CopyFileSystem(exefs, IoPath.Combine(outDir, "exefs"), Strings.T("正在解包 ExeFS"), 0.35, 0.39, report);

            // 4. RomFS: the merged data section (BKTR layers of the patch over the base).
            bool hasData = baseProg.SectionExists(NcaSectionType.Data) ||
                           (updateProg != null && updateProg.SectionExists(NcaSectionType.Data));
            if (!hasData) throw new PackageException(Strings.T("游戏程序里没有数据区（RomFS），游戏文件不完整。"));
            IStorage romfsStorage = updateProg != null
                ? baseProg.OpenStorageWithPatch(updateProg, NcaSectionType.Data, IntegrityCheckLevel.ErrorOnInvalid)
                : baseProg.OpenStorage(NcaSectionType.Data, IntegrityCheckLevel.ErrorOnInvalid);
            if (romfsStorage is IDisposable romfsStorageDisposable) disposables.Add(romfsStorageDisposable);
            var romfs = new RomFsFileSystem(romfsStorage);
            disposables.Add(romfs);
            CopyFileSystem(romfs, IoPath.Combine(outDir, "romfs"), Strings.T("正在解包 RomFS"), 0.39, 1.0, report);
            report(1.0, Strings.T("游戏文件解包完成"));
        }
        finally
        {
            for (int i = disposables.Count - 1; i >= 0; i--)
            {
                try
                {
                    disposables[i].Dispose();
                }
                catch
                {
                }
            }
            try
            {
                if (Directory.Exists(tempDir)) Directory.Delete(tempDir, true);
            }
            catch
            {
                // A temporary NSP that is still held open is only wasted disk space; the game files are already written.
            }
        }
    }

    private static bool SamePath(string a, string b)
    {
        try
        {
            return string.Equals(IoPath.GetFullPath(a), IoPath.GetFullPath(b), StringComparison.OrdinalIgnoreCase);
        }
        catch
        {
            return false;
        }
    }

    // ---------------------------------------------------------------- errors

    internal sealed class PackageException : Exception
    {
        public PackageException(string message) : base(message)
        {
        }
    }

    // ---------------------------------------------------------------- keys

    private static KeySet LoadKeys(string keysPath)
    {
        if (string.IsNullOrWhiteSpace(keysPath)) throw new PackageException(Strings.T("请选择密钥文件（prod.keys）。"));
        if (!IoFile.Exists(keysPath)) throw new PackageException(Strings.F("找不到密钥文件：{0}", keysPath));
        try
        {
            // LibHac's reader quietly accepts a file with no keys in it: make sure this one holds the two groups a
            // Switch keys file starts with (only the names and hex lengths are looked at, never the values).
            bool headerKey = false, keyArea = false;
            foreach (string line in IoFile.ReadLines(keysPath))
            {
                string text = line.Trim();
                if (text.Length == 0 || text[0] == '#' || text[0] == ';') continue;
                int equals = text.IndexOf('=');
                if (equals <= 0) continue;
                string name = text.Substring(0, equals).Trim();
                string value = text.Substring(equals + 1).Trim();
                if (name == "header_key" && value.Length >= 64) headerKey = true;
                else if (name.StartsWith("key_area_key_application_", StringComparison.Ordinal) &&
                         name != "key_area_key_application_source" && value.Length >= 32) keyArea = true;
                else if (name == "key_area_key_application_source" && value.Length >= 32) keyArea = true;
            }
            if (!headerKey || !keyArea)
                throw new PackageException(Strings.T("无法读取密钥文件：请确认选择的是 prod.keys 格式的密钥文件。"));
            return ExternalKeyReader.ReadKeyFile(filename: keysPath, titleKeysFilename: null, consoleKeysFilename: null);
        }
        catch (PackageException)
        {
            throw;
        }
        catch (Exception)
        {
            // Parsing errors may quote the line they failed on: never pass them on.
            throw new PackageException(Strings.T("无法读取密钥文件：请确认选择的是 prod.keys 格式的密钥文件。"));
        }
    }

    // ---------------------------------------------------------------- container (NSP / XCI / NSZ / XCZ)

    private sealed class Container : IDisposable
    {
        public string Kind = "";
        public bool Compressed;
        public LocalStorage Storage;
        public IFileSystem Fs;
        public List<DirectoryEntryEx> Entries = new List<DirectoryEntryEx>();

        public void Dispose()
        {
            try
            {
                (Fs as IDisposable)?.Dispose();
            }
            catch
            {
            }
            try
            {
                Storage?.Dispose();
            }
            catch
            {
            }
        }
    }

    private static Container OpenContainer(KeySet keys, string path, PackageInspection info)
    {
        var storage = new LocalStorage(path, FileAccess.Read);
        var container = new Container { Storage = storage };
        try
        {
            Span<byte> magic = stackalloc byte[4];
            storage.Read(0, magic).ThrowIfFailure();
            if (magic[0] == (byte)'P' && magic[1] == (byte)'F' && magic[2] == (byte)'S' && magic[3] == (byte)'0')
            {
                var pfs = new PartitionFileSystem();
                pfs.Initialize(storage).ThrowIfFailure();
                container.Fs = pfs;
                container.Entries = pfs.EnumerateEntries("*", SearchOptions.Default).ToList();
                container.Compressed = container.Entries.Any(e => e.Name.EndsWith(".ncz", StringComparison.OrdinalIgnoreCase));
                container.Kind = container.Compressed ? "NSZ" : "NSP";
            }
            else
            {
                storage.Read(0x100, magic).ThrowIfFailure();
                if (magic[0] != (byte)'H' || magic[1] != (byte)'E' || magic[2] != (byte)'A' || magic[3] != (byte)'D')
                    throw new PackageException(Strings.T("不支持的文件格式：只支持 NSP、XCI、NSZ、XCZ。"));
                var xci = new Xci(keys, storage);
                if (!xci.HasPartition(XciPartitionType.Secure))
                    throw new PackageException(Strings.T("这个 XCI 里没有游戏分区（secure），不是完整的游戏卡带镜像。"));
                XciPartition partition = xci.OpenPartition(XciPartitionType.Secure);
                container.Fs = partition;
                container.Entries = partition.EnumerateEntries("*", SearchOptions.Default).ToList();
                container.Compressed = container.Entries.Any(e => e.Name.EndsWith(".ncz", StringComparison.OrdinalIgnoreCase));
                container.Kind = container.Compressed ? "XCZ" : "XCI";
            }
            if (info != null)
            {
                info.Kind = container.Kind;
                info.Compressed = container.Compressed;
            }
            return container;
        }
        catch
        {
            container.Dispose();
            throw;
        }
    }

    private static string KindOf(string path)
    {
        string ext = ExtensionOf(path).ToLowerInvariant();
        return ext switch
        {
            ".nsz" => "NSZ",
            ".xcz" => "XCZ",
            ".xci" => "XCI",
            _ => "NSP",
        };
    }

    private static void ImportTickets(KeySet keys, Container container)
    {
        foreach (DirectoryEntryEx entry in container.Entries)
        {
            if (!entry.Name.EndsWith(".tik", StringComparison.OrdinalIgnoreCase)) continue;
            try
            {
                using var file = new UniqueRef<IFile>();
                container.Fs.OpenFile(ref file.Ref, entry.FullPath.ToU8Span(), OpenMode.Read).ThrowIfFailure();
                byte[] ticket = new byte[0x2c0];
                IStorage storage = file.Release().AsStorage();
                try
                {
                    storage.Read(0, ticket).ThrowIfFailure();
                }
                finally
                {
                    storage.Dispose();
                }
                if (ticket[0x281] == 0)  // a common ticket: its title key unlocks the NCAs of its rights ID
                {
                    try
                    {
                        keys.ExternalKeySet
                            .Add(new RightsId(ticket.AsSpan(0x2a0, 0x10)), new AccessKey(ticket.AsSpan(0x180, 0x10)))
                            .ThrowIfFailure();
                    }
                    catch (HorizonResultException)
                    {
                        // Already known (the same ticket twice in a merged package): nothing to add.
                    }
                }
            }
            catch (HorizonResultException)
            {
            }
        }
    }

    private sealed class MetaInfo
    {
        public ContentMetaType Type;
        public ulong TitleId;
        public string ControlId = "";

        public MetaInfo(ContentMetaType type, ulong titleId, string controlId)
        {
            Type = type;
            TitleId = titleId;
            ControlId = controlId;
        }
    }

    /// <summary>The content metas of the container's meta NCAs (the small CNMT files), without unpacking anything big.</summary>
    private static List<MetaInfo> ReadMetas(KeySet keys, Container container)
    {
        var metas = new List<MetaInfo>();
        foreach (DirectoryEntryEx entry in container.Entries)
        {
            if (entry.Type == DirectoryEntryType.Directory) continue;
            // A meta NCA is never compressed (it stays &lt;id&gt;.cnmt.nca in an NSZ); a plain container may also name it .nca.
            bool metaName = entry.Name.EndsWith(".cnmt.nca", StringComparison.OrdinalIgnoreCase);
            bool plainNca = entry.Name.EndsWith(".nca", StringComparison.OrdinalIgnoreCase);
            if (!metaName && !(plainNca && !container.Compressed)) continue;
            try
            {
                using var file = new UniqueRef<IFile>();
                container.Fs.OpenFile(ref file.Ref, entry.FullPath.ToU8Span(), OpenMode.Read).ThrowIfFailure();
                IStorage storage = file.Release().AsStorage();
                try
                {
                    var nca = new Nca(keys, storage);
                    if (nca.Header.ContentType != NcaContentType.Meta) continue;
                    IFileSystem metaFs = nca.OpenFileSystem(NcaSectionType.Data, IntegrityCheckLevel.None);
                    try
                    {
                        foreach (DirectoryEntryEx metaEntry in metaFs.EnumerateEntries("*.cnmt", SearchOptions.Default))
                        {
                            using var metaFile = new UniqueRef<IFile>();
                            if (metaFs.OpenFile(ref metaFile.Ref, metaEntry.FullPath.ToU8Span(), OpenMode.Read).IsFailure()) continue;
                            IFile opened = metaFile.Release();
                            try
                            {
                                var cnmt = new Cnmt(opened.AsStream());
                                string controlId = "";
                                foreach (CnmtContentEntry content in cnmt.ContentEntries)
                                {
                                    if (content.Type == LibHac.Ncm.ContentType.Control)
                                    {
                                        controlId = Convert.ToHexString(content.NcaId).ToLowerInvariant();
                                        break;
                                    }
                                }
                                metas.Add(new MetaInfo(cnmt.Type, cnmt.TitleId, controlId));
                            }
                            finally
                            {
                                opened.Dispose();
                            }
                        }
                    }
                    finally
                    {
                        (metaFs as IDisposable)?.Dispose();
                    }
                }
                finally
                {
                    storage.Dispose();
                }
            }
            catch (HorizonResultException)
            {
            }
        }
        return metas;
    }

    /// <summary>The control data's control.nacp (0x4000 bytes), or null when the NCA or entry isn't there.</summary>
    private static byte[] ReadNacp(KeySet keys, Container container, string controlId)
    {
        DirectoryEntryEx plain = null, compressed = null;
        foreach (DirectoryEntryEx entry in container.Entries)
        {
            if (!entry.Name.StartsWith(controlId, StringComparison.OrdinalIgnoreCase)) continue;
            if (entry.Name.EndsWith(".nca", StringComparison.OrdinalIgnoreCase)) plain = entry;
            else if (entry.Name.EndsWith(".ncz", StringComparison.OrdinalIgnoreCase)) compressed = entry;
        }
        if (plain == null && compressed == null) return null;

        string tempDir = null;
        try
        {
            DirectoryEntryEx entry = plain ?? compressed;
            using var file = new UniqueRef<IFile>();
            container.Fs.OpenFile(ref file.Ref, entry.FullPath.ToU8Span(), OpenMode.Read).ThrowIfFailure();
            IFile opened = file.Release();
            try
            {
                IStorage storage;
                if (plain != null)
                {
                    storage = opened.AsStorage();
                }
                else
                {
                    // An NSZ/XCZ keeps this NCA as an NCZ: unpack just this small one to a temporary file.
                    tempDir = IoPath.Combine(IoPath.GetTempPath(), "Recho-probe-" + Guid.NewGuid().ToString("N"));
                    Directory.CreateDirectory(tempDir);
                    string tempFile = IoPath.Combine(tempDir, controlId + ".nca");
                    using (var input = new EntryStream(opened, entry.Size))
                    using (var output = new FileStream(tempFile, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 20))
                        Ncz.DecompressTo(input, output, null);
                    opened.Dispose();
                    opened = null;
                    storage = new LocalStorage(tempFile, FileAccess.Read);
                }
                try
                {
                    var nca = new Nca(keys, storage);
                    IFileSystem fs = nca.OpenFileSystem(NcaSectionType.Data, IntegrityCheckLevel.ErrorOnInvalid);
                    try
                    {
                        return ReadAll(fs, "/control.nacp");
                    }
                    finally
                    {
                        (fs as IDisposable)?.Dispose();
                    }
                }
                finally
                {
                    storage.Dispose();
                }
            }
            finally
            {
                opened?.Dispose();
            }
        }
        catch (PackageException)
        {
            throw;
        }
        catch (HorizonResultException)
        {
            return null;
        }
        finally
        {
            if (tempDir != null)
            {
                try
                {
                    Directory.Delete(tempDir, true);
                }
                catch
                {
                }
            }
        }
    }

    private static byte[] ReadAll(IFileSystem fs, string path)
    {
        using var file = new UniqueRef<IFile>();
        fs.OpenFile(ref file.Ref, path.ToU8Span(), OpenMode.Read).ThrowIfFailure();
        IFile opened = file.Release();
        try
        {
            opened.GetSize(out long size).ThrowIfFailure();
            byte[] data = new byte[size];
            if (size > 0) opened.Read(out _, 0, data, ReadOption.None).ThrowIfFailure();
            return data;
        }
        finally
        {
            opened.Dispose();
        }
    }

    // ---------------------------------------------------------------- the control data (NACP)

    private static readonly string[] IconLanguages =
    {
        "AmericanEnglish", "BritishEnglish", "Japanese", "French", "German", "LatinAmericanSpanish", "Spanish",
        "Italian", "Dutch", "CanadianFrench", "Portuguese", "Russian", "Korean", "TraditionalChinese",
        "SimplifiedChinese", "BrazilianPortuguese",
    };

    private static string DisplayVersion(byte[] nacp)
    {
        if (nacp == null || nacp.Length < 0x3070) return "";
        int end = 0x3060;
        while (end < 0x3070 && nacp[end] != 0) end++;
        return Encoding.ASCII.GetString(nacp, 0x3060, end - 0x3060).Trim();
    }

    private static string TitleName(byte[] nacp)
    {
        if (nacp == null || nacp.Length < 2) return "";
        byte[] table = nacp;
        int compressedSize = nacp[0] | (nacp[1] << 8);
        if (compressedSize > 0 && compressedSize <= 0x2ffe)
        {
            try
            {
                using var z = new DeflateStream(new MemoryStream(nacp, 2, compressedSize), CompressionMode.Decompress);
                using var decoded = new MemoryStream();
                z.CopyTo(decoded);
                if (decoded.Length == 0x6000) table = decoded.ToArray();
            }
            catch (InvalidDataException)
            {
                // Not a compressed name table: read it as it is.
            }
        }
        int entries = ReferenceEquals(table, nacp) ? 16 : 32;
        for (int i = 0; i < entries; i++)
        {
            int start = i * 0x300;
            if (start + 0x200 > table.Length) break;
            int nul = Array.IndexOf(table, (byte)0, start, 0x200);
            int length = (nul < 0 ? start + 0x200 : nul) - start;
            if (length > 0) return Encoding.UTF8.GetString(table, start, length);
        }
        return "";
    }

    private static void WriteControl(Nca control, string outDir)
    {
        IFileSystem fs = control.OpenFileSystem(NcaSectionType.Data, IntegrityCheckLevel.ErrorOnInvalid);
        try
        {
            byte[] nacp = ReadAll(fs, "/control.nacp");
            IoFile.WriteAllBytes(IoPath.Combine(outDir, "control.nacp"), nacp);
            foreach (string language in IconLanguages)
            {
                try
                {
                    byte[] icon = ReadAll(fs, "/icon_" + language + ".dat");
                    if (icon.Length > 0)
                    {
                        IoFile.WriteAllBytes(IoPath.Combine(outDir, "icon.jpg"), icon);
                        break;
                    }
                }
                catch (HorizonResultException)
                {
                }
            }
        }
        finally
        {
            (fs as IDisposable)?.Dispose();
        }
    }

    // ---------------------------------------------------------------- the NCAs of a package

    private sealed class OpenedPackage : IDisposable
    {
        public List<Nca> Ncas = new List<Nca>();
        public List<string> Ids = new List<string>();
        private readonly List<IDisposable> _owned = new List<IDisposable>();

        public void Own(IDisposable item)
        {
            if (item != null) _owned.Add(item);
        }

        public void Dispose()
        {
            for (int i = _owned.Count - 1; i >= 0; i--)
            {
                try
                {
                    _owned[i].Dispose();
                }
                catch
                {
                }
            }
            _owned.Clear();
            Ncas.Clear();
            Ids.Clear();
        }
    }

    /// <summary>
    /// Opens a plain NSP (PFS0) or the secure partition of an XCI, imports its common tickets and lists its NCAs.
    /// With <paramref name="only"/> (a content meta type) only the NCAs that the package's metas of that type list are
    /// kept, and with <paramref name="titleId"/> only that title's: a merged package holds the base game's and the
    /// update's NCAs side by side under the same title ID.
    /// </summary>
    private static OpenedPackage OpenNsp(KeySet keys, string path, ContentMetaType? only, ulong? titleId)
    {
        var package = new OpenedPackage();
        var storage0 = new LocalStorage(path, FileAccess.Read);
        package.Own(storage0);
        IFileSystem fs;
        byte[] magic = new byte[4];
        storage0.Read(0x100, magic).ThrowIfFailure();
        if (magic[0] == (byte)'H' && magic[1] == (byte)'E' && magic[2] == (byte)'A' && magic[3] == (byte)'D')
        {
            var xci = new Xci(keys, storage0);
            if (!xci.HasPartition(XciPartitionType.Secure))
                throw new PackageException(Strings.T("XCI 文件里没有游戏分区（secure）。"));
            fs = xci.OpenPartition(XciPartitionType.Secure);
        }
        else
        {
            var pfs = new PartitionFileSystem();
            pfs.Initialize(storage0).ThrowIfFailure();
            fs = pfs;
        }
        package.Own(fs as IDisposable);

        foreach (DirectoryEntryEx entry in fs.EnumerateEntries("*", SearchOptions.Default))
        {
            if (entry.Type == DirectoryEntryType.Directory) continue;
            if (entry.Name.EndsWith(".tik", StringComparison.OrdinalIgnoreCase))
            {
                using var file = new UniqueRef<IFile>();
                fs.OpenFile(ref file.Ref, entry.FullPath.ToU8Span(), OpenMode.Read).ThrowIfFailure();
                IStorage ticketStorage = file.Release().AsStorage();
                byte[] ticket = new byte[0x2c0];
                try
                {
                    ticketStorage.Read(0, ticket).ThrowIfFailure();
                }
                finally
                {
                    ticketStorage.Dispose();
                }
                if (ticket[0x281] != 0)
                {
                    continue;
                }
                try
                {
                    keys.ExternalKeySet
                        .Add(new RightsId(ticket.AsSpan(0x2a0, 0x10)), new AccessKey(ticket.AsSpan(0x180, 0x10)))
                        .ThrowIfFailure();
                }
                catch (HorizonResultException)
                {
                    // Already known.
                }
            }
            else if (entry.Name.EndsWith(".nca", StringComparison.OrdinalIgnoreCase))
            {
                using var file = new UniqueRef<IFile>();
                fs.OpenFile(ref file.Ref, entry.FullPath.ToU8Span(), OpenMode.Read).ThrowIfFailure();
                IStorage storage = file.Release().AsStorage();
                package.Own(storage);
                package.Ncas.Add(new Nca(keys, storage));
                package.Ids.Add(entry.Name.Substring(0, entry.Name.IndexOf('.')).ToLowerInvariant());
            }
        }

        if (only == null) return package;

        var listed = new HashSet<string>();
        var titles = new List<ulong>();
        foreach (Cnmt cnmt in ReadCnmts(package.Ncas))
        {
            if (cnmt.Type != only.Value) continue;
            titles.Add(cnmt.TitleId);
            if (titleId == null || cnmt.TitleId == titleId.Value)
            {
                foreach (CnmtContentEntry content in cnmt.ContentEntries)
                    listed.Add(Convert.ToHexString(content.NcaId).ToLowerInvariant());
            }
        }
        if (titleId != null && titles.Count > 0 && !titles.Contains(titleId.Value))
            throw new PackageException(Strings.F("这个包里没有对应的更新内容（Patch：{0}）。", titleId.Value.ToString("x16")));
        if (listed.Count == 0) return package;

        var keptNcas = new List<Nca>();
        var keptIds = new List<string>();
        for (int i = 0; i < package.Ncas.Count; i++)
        {
            if (listed.Contains(package.Ids[i]))
            {
                keptNcas.Add(package.Ncas[i]);
                keptIds.Add(package.Ids[i]);
            }
        }
        if (!keptNcas.Exists(n => n.Header.ContentType == NcaContentType.Program))
        {
            // File names that are not content IDs (renamed NCAs): read every NCA as before.
            return package;
        }
        package.Ncas = keptNcas;
        package.Ids = keptIds;
        return package;
    }

    private static List<Cnmt> ReadCnmts(List<Nca> ncas)
    {
        var list = new List<Cnmt>();
        foreach (Nca nca in ncas)
        {
            if (nca.Header.ContentType != NcaContentType.Meta) continue;
            IFileSystem metaFs = nca.OpenFileSystem(NcaSectionType.Data, IntegrityCheckLevel.ErrorOnInvalid);
            try
            {
                foreach (DirectoryEntryEx entry in metaFs.EnumerateEntries("*.cnmt", SearchOptions.Default))
                {
                    using var file = new UniqueRef<IFile>();
                    if (metaFs.OpenFile(ref file.Ref, entry.FullPath.ToU8Span(), OpenMode.Read).IsFailure()) continue;
                    IFile opened = file.Release();
                    try
                    {
                        list.Add(new Cnmt(opened.AsStream()));
                    }
                    finally
                    {
                        opened.Dispose();
                    }
                }
            }
            finally
            {
                (metaFs as IDisposable)?.Dispose();
            }
        }
        return list;
    }

    /// <summary>The NCA of a content type; with no title ID the lowest one (the base game's), else that title's.</summary>
    private static Nca Pick(List<Nca> ncas, NcaContentType type, ulong? titleId = null)
    {
        Nca result = null;
        foreach (Nca nca in ncas)
        {
            if (nca.Header.ContentType != type) continue;
            if (titleId == null ? result == null || nca.Header.TitleId < result.Header.TitleId : nca.Header.TitleId == titleId.Value)
                result = nca;
        }
        return result;
    }

    private static bool IsSparse(Nca nca)
    {
        for (int i = 0; i < 4; i++)
            if (nca.Header.IsSectionEnabled(i) && nca.Header.GetFsHeader(i).ExistsSparseLayer()) return true;
        return false;
    }

    // ---------------------------------------------------------------- writing the files out

    private static void CopyFileSystem(IFileSystem fs, string destination, string label, double from, double to,
                                       Action<double, string> report)
    {
        string root = IoPath.GetFullPath(destination);
        Directory.CreateDirectory(root);
        List<DirectoryEntryEx> entries = fs.EnumerateEntries("*", SearchOptions.RecurseSubdirectories).ToList();
        long total = 0;
        int files = 0;
        foreach (DirectoryEntryEx entry in entries)
        {
            if (entry.Type == DirectoryEntryType.Directory) continue;
            total += entry.Size;
            files++;
        }

        long done = 0;
        int index = 0;
        double last = -1;
        byte[] buffer = new byte[4 << 20];
        foreach (DirectoryEntryEx entry in entries)
        {
            string relative = SafeRelative(entry.FullPath);
            string path = IoPath.GetFullPath(IoPath.Combine(root, relative.Replace('/', IoPath.DirectorySeparatorChar)));
            if (!path.StartsWith(root + IoPath.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                throw new PackageException(Strings.F("游戏文件里有越界的路径：{0}", relative));
            if (entry.Type == DirectoryEntryType.Directory)
            {
                Directory.CreateDirectory(path);
                continue;
            }
            string dir = IoPath.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            using var file = new UniqueRef<IFile>();
            try
            {
                fs.OpenFile(ref file.Ref, entry.FullPath.ToU8Span(), OpenMode.Read).ThrowIfFailure();
            }
            catch (HorizonResultException ex)
            {
                throw Damaged(relative, ex);
            }
            index++;
            using (var output = new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 20))
            {
                long offset = 0;
                while (offset < entry.Size)
                {
                    int want = (int)Math.Min(buffer.Length, entry.Size - offset);
                    long got;
                    try
                    {
                        file.Get.Read(out got, offset, buffer.AsSpan(0, want), ReadOption.None).ThrowIfFailure();
                    }
                    catch (HorizonResultException ex)
                    {
                        throw Damaged(relative, ex);
                    }
                    if (got <= 0)
                        throw new PackageException(Strings.F("解包失败：{0} 的数据提前结束（文件损坏或不完整）。", relative));
                    output.Write(buffer, 0, (int)got);
                    offset += got;
                    done += got;
                    double fraction = total > 0 ? (double)done / total : 0;
                    if (fraction - last >= 0.002 || done == total)
                    {
                        last = fraction;
                        report(from + (to - from) * fraction, Strings.F("{0}…（{1}/{2} 个文件）", label, index, files));
                    }
                }
            }
        }
        report(to, Strings.F("{0}完成（{1} 个文件）", label, files));
    }

    private static string SafeRelative(string fullPath)
    {
        string relative = (fullPath ?? "").Replace('\\', '/').TrimStart('/');
        if (relative.Length == 0) throw new PackageException(Strings.T("游戏文件里有空的文件路径。"));
        foreach (string part in relative.Split('/'))
        {
            if (part.Length == 0 || part == "." || part == ".." || part.IndexOf(':') >= 0 || part.IndexOf('\0') >= 0)
                throw new PackageException(Strings.F("游戏文件里有无法在 Windows 上使用的文件名：{0}", relative));
        }
        return relative;
    }

    private static PackageException Damaged(string relative, HorizonResultException ex)
    {
        if (ex.ResultValue.Module == 2 && ex.ResultValue.Description >= 4600 && ex.ResultValue.Description < 4700)
            return new PackageException(Strings.F("游戏文件损坏（校验失败）：{0}。请重新复制或重新获取游戏文件。", relative));
        return new PackageException(Strings.F("解包游戏文件时出错：{0}（错误码 {1}-{2}）。", relative, ex.ResultValue.Module, ex.ResultValue.Description));
    }

    // ---------------------------------------------------------------- uncompress NSZ / XCZ to an NSP

    private sealed class Pfs0Item
    {
        public string Name = "";
        public string SourcePath = "";
        public long InputSize;
        public long OutputSize;
        public bool Compressed;
    }

    private static string Materialize(KeySet keys, string path, string tempDir, Action<double> progress)
    {
        using Container container = OpenContainer(keys, path, null);
        if (!container.Compressed) return path;  // a plain NSP or XCI is read where it is
        Directory.CreateDirectory(tempDir);
        string temp = IoPath.Combine(tempDir, Guid.NewGuid().ToString("N") + ".nsp");
        ConvertToNsp(container, temp, progress);
        return temp;
    }

    /// <summary>Writes the container back as a plain PFS0 (NSP): NCZ entries become their NCA, everything else is copied.</summary>
    private static void ConvertToNsp(Container container, string destination, Action<double> progress)
    {
        var items = new List<Pfs0Item>();
        long totalInput = 0;
        foreach (DirectoryEntryEx entry in container.Entries)
        {
            if (entry.Type == DirectoryEntryType.Directory) continue;
            bool ncz = entry.Name.EndsWith(".ncz", StringComparison.OrdinalIgnoreCase);
            var item = new Pfs0Item
            {
                Name = ncz ? entry.Name.Substring(0, entry.Name.Length - 4) + ".nca" : entry.Name,
                Compressed = ncz,
                SourcePath = entry.FullPath,
                InputSize = Math.Max(1, entry.Size),
            };
            if (ncz)
            {
                using var file = new UniqueRef<IFile>();
                container.Fs.OpenFile(ref file.Ref, entry.FullPath.ToU8Span(), OpenMode.Read).ThrowIfFailure();
                IFile opened = file.Release();
                try
                {
                    using var stream = new EntryStream(opened, entry.Size);
                    item.OutputSize = Ncz.DecompressedSize(stream);
                }
                finally
                {
                    opened.Dispose();
                }
            }
            else
            {
                item.OutputSize = entry.Size;
            }
            totalInput += item.InputSize;
            items.Add(item);
        }

        // PFS0: "PFS0", count, string table size, reserved; then one 24-byte entry each; then the names; then the data.
        var names = new MemoryStream();
        var nameOffsets = new int[items.Count];
        for (int i = 0; i < items.Count; i++)
        {
            nameOffsets[i] = (int)names.Length;
            byte[] encoded = Encoding.UTF8.GetBytes(items[i].Name);
            names.Write(encoded, 0, encoded.Length);
            names.WriteByte(0);
        }
        int stringTableSize = (int)names.Length;
        long expectedHeader = 16 + 24L * items.Count + stringTableSize;

        using (var output = new FileStream(destination, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 20))
        {
            output.Write(Encoding.ASCII.GetBytes("PFS0"));
            WriteU32(output, (uint)items.Count);
            WriteU32(output, (uint)stringTableSize);
            WriteU32(output, 0);
            long offset = 0;
            for (int i = 0; i < items.Count; i++)
            {
                WriteU64(output, (ulong)offset);
                WriteU64(output, (ulong)items[i].OutputSize);
                WriteU32(output, (uint)nameOffsets[i]);
                WriteU32(output, 0);
                offset += items[i].OutputSize;
            }
            names.Position = 0;
            names.CopyTo(output);
            if (output.Position != expectedHeader)
                throw new PackageException(Strings.T("写入临时 NSP 失败。"));

            long completedInput = 0;
            double lastReported = -1;
            byte[] copyBuffer = new byte[4 << 20];
            foreach (Pfs0Item item in items)
            {
                long expectedEnd = output.Position + item.OutputSize;
                using var file = new UniqueRef<IFile>();
                container.Fs.OpenFile(ref file.Ref, item.SourcePath.ToU8Span(), OpenMode.Read).ThrowIfFailure();
                IFile opened = file.Release();
                try
                {
                    using var input = new EntryStream(opened, item.InputSize);
                    if (item.Compressed)
                    {
                        long itemStart = completedInput;
                        long itemInput = item.InputSize;
                        Ncz.DecompressTo(input, output, written =>
                        {
                            double fraction = itemInput > 0 ? Math.Min(1.0, (double)written / itemInput) : 1.0;
                            double overall = (double)(itemStart + (long)(fraction * itemInput)) / totalInput;
                            if (overall - lastReported >= 0.005)
                            {
                                lastReported = overall;
                                progress?.Invoke(Math.Clamp(overall, 0, 1));
                            }
                        });
                    }
                    else
                    {
                        long remaining = item.OutputSize;
                        while (remaining > 0)
                        {
                            int want = (int)Math.Min(copyBuffer.Length, remaining);
                            int got = input.Read(copyBuffer, 0, want);
                            if (got <= 0) throw new PackageException(Strings.F("NSZ / XCZ 文件不完整：{0}", item.Name));
                            output.Write(copyBuffer, 0, got);
                            remaining -= got;
                            double overall = (double)(completedInput + (item.OutputSize - remaining)) / totalInput;
                            if (overall - lastReported >= 0.005)
                            {
                                lastReported = overall;
                                progress?.Invoke(Math.Clamp(overall, 0, 1));
                            }
                        }
                    }
                }
                finally
                {
                    opened.Dispose();
                }
                if (output.Position != expectedEnd)
                    throw new PackageException(Strings.F("解压 NSZ / XCZ 失败：{0} 的大小与预期不符（文件可能损坏）。", item.Name));
                completedInput += item.InputSize;
            }
        }
        progress?.Invoke(1.0);
    }

    private static void WriteU32(Stream stream, uint value)
    {
        Span<byte> buffer = stackalloc byte[4];
        BinaryPrimitives.WriteUInt32LittleEndian(buffer, value);
        stream.Write(buffer);
    }

    private static void WriteU64(Stream stream, ulong value)
    {
        Span<byte> buffer = stackalloc byte[8];
        BinaryPrimitives.WriteUInt64LittleEndian(buffer, value);
        stream.Write(buffer);
    }

    // ---------------------------------------------------------------- streams

    /// <summary>A seekable read-only stream over a LibHac file (random access with offsets).</summary>
    private sealed class EntryStream : IoStream
    {
        private readonly IFile _file;
        private long _length;
        private long _position;

        public EntryStream(IFile file, long length)
        {
            _file = file;
            _length = length;
        }

        public void SetKnownLength(long length) => _length = length;

        public override bool CanRead => true;
        public override bool CanSeek => true;
        public override bool CanWrite => false;
        public override long Length => _length;

        public override long Position
        {
            get => _position;
            set
            {
                if (value < 0) throw new IOException("negative stream position");
                _position = value;
            }
        }

        public override int Read(byte[] buffer, int offset, int count)
        {
            if (count <= 0 || _position >= _length) return 0;
            int want = (int)Math.Min(count, _length - _position);
            _file.Read(out long got, _position, buffer.AsSpan(offset, want), ReadOption.None).ThrowIfFailure();
            _position += (int)got;
            return (int)got;
        }

        public override long Seek(long offset, SeekOrigin origin)
        {
            long target = origin switch
            {
                SeekOrigin.Begin => offset,
                SeekOrigin.Current => _position + offset,
                SeekOrigin.End => _length + offset,
                _ => throw new IOException("bad seek origin"),
            };
            if (target < 0) throw new IOException("negative stream position");
            _position = target;
            return _position;
        }

        public override void Flush()
        {
        }

        public override void SetLength(long value) => throw new NotSupportedException();

        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    }

    /// <summary>
    /// The NCZ format of NSZ / XCZ: an NCA header, the NCZSECTN table of the original NCA's sections, and the section
    /// bytes compressed as zstd (solid: one stream, or NCZBLOCK: independent blocks of 2^exponent bytes). CTR sections
    /// (crypto type 3 and 4) are stored as plain bytes and encrypted again while writing the NCA.
    /// </summary>
    private static class Ncz
    {
        private const int HeaderSize = 0x4000;
        private const int SectionEntrySize = 0x40;

        private sealed class Section
        {
            public ulong Offset;
            public ulong Size;
            public ulong CryptoType;
            public readonly byte[] Key = new byte[16];
            public readonly byte[] Counter = new byte[16];
        }

        public static long DecompressedSize(IoStream source)
        {
            source.Position = 0;
            byte[] header = new byte[HeaderSize];
            ReadExactly(source, header, HeaderSize);
            List<Section> sections = ReadSections(source);
            List<Section> walk = WithGap(sections);
            ulong total = HeaderSize;
            bool first = true;
            foreach (Section section in walk)
            {
                ulong start = section.Offset;
                ulong end = section.Offset + section.Size;
                if (end < start) throw new PackageException(Strings.T("NSZ / XCZ 文件损坏：段大小无效。"));
                if (first)
                {
                    first = false;
                    ulong insideHeader = (ulong)HeaderSize > walk[0].Offset ? HeaderSize - walk[0].Offset : 0;
                    if (insideHeader > 0) start += insideHeader;
                }
                if (end > start) total += end - start;
            }
            return (long)total;
        }

        public static void DecompressTo(IoStream source, IoStream destination, Action<long> writtenCallback)
        {
            source.Position = 0;
            byte[] header = new byte[HeaderSize];
            ReadExactly(source, header, HeaderSize);
            destination.Write(header, 0, HeaderSize);
            List<Section> sections = ReadSections(source);
            List<Section> walk = WithGap(sections);

            byte[] peek = new byte[8];
            int peeked = ReadFull(source, peek, 8);
            source.Position -= peeked;
            bool blockMode = peeked == 8 &&
                             peek[0] == (byte)'N' && peek[1] == (byte)'C' && peek[2] == (byte)'Z' && peek[3] == (byte)'B' &&
                             peek[4] == (byte)'L' && peek[5] == (byte)'O' && peek[6] == (byte)'C' && peek[7] == (byte)'K';

            BlockStream blocks = null;
            IoStream decompressed;
            if (blockMode)
            {
                blocks = new BlockStream(source);
                decompressed = blocks;
            }
            else
            {
                decompressed = new DecompressionStream(source);
            }
            try
            {
                long written = HeaderSize;
                long nextReport = 64L << 20;
                byte[] buffer = new byte[1 << 20];
                bool first = true;
                foreach (Section section in walk)
                {
                    bool useCrypto = section.CryptoType == 3 || section.CryptoType == 4;
                    AesCtr ctr = useCrypto ? new AesCtr(section.Key, section.Counter) : null;
                    try
                    {
                        ulong start = section.Offset;
                        ulong end = section.Offset + section.Size;
                        if (first)
                        {
                            first = false;
                            ulong insideHeader = (ulong)HeaderSize > walk[0].Offset ? HeaderSize - walk[0].Offset : 0;
                            if (insideHeader > 0) start += insideHeader;
                        }
                        while (start < end)
                        {
                            if (ctr != null) ctr.Seek(start);
                            int want = (int)Math.Min((ulong)buffer.Length, end - start);
                            int got = ReadFull(decompressed, buffer, want);
                            if (got <= 0) throw new PackageException(Strings.T("NSZ / XCZ 文件损坏：压缩数据提前结束。"));
                            if (ctr != null) ctr.Transform(buffer, 0, got);
                            destination.Write(buffer, 0, got);
                            start += (ulong)got;
                            written += got;
                            if (written >= nextReport)
                            {
                                writtenCallback?.Invoke(written);
                                nextReport += 64L << 20;
                            }
                        }
                    }
                    finally
                    {
                        ctr?.Dispose();
                    }
                }
                writtenCallback?.Invoke(written);
            }
            finally
            {
                if (blockMode) blocks.Dispose();
                else ((DecompressionStream)decompressed).Dispose();
            }
        }

        private static List<Section> ReadSections(IoStream stream)
        {
            byte[] raw = new byte[SectionEntrySize];
            ReadExactly(stream, raw, 8);
            for (int i = 0; i < 8; i++)
            {
                if (raw[i] != "NCZSECTN"[i]) throw new PackageException(Strings.T("NSZ / XCZ 文件损坏：找不到 NCZSECTN。"));
            }
            ReadExactly(stream, raw, 8);
            ulong count = BinaryPrimitives.ReadUInt64LittleEndian(raw);
            // NCZ stores the original NCA as many consecutive regions (one per uncompressed/encrypted run), not just its
            // up to four NCA sections: a 200 MB NCA has hundreds of them.
            if (count == 0 || count > 4_000_000) throw new PackageException(Strings.T("NSZ / XCZ 文件损坏：段数量异常。"));
            var sections = new List<Section>((int)count);
            for (ulong i = 0; i < count; i++)
            {
                ReadExactly(stream, raw, SectionEntrySize);
                var section = new Section
                {
                    Offset = BinaryPrimitives.ReadUInt64LittleEndian(raw.AsSpan(0)),
                    Size = BinaryPrimitives.ReadUInt64LittleEndian(raw.AsSpan(8)),
                    CryptoType = BinaryPrimitives.ReadUInt64LittleEndian(raw.AsSpan(16)),
                };
                Array.Copy(raw, 32, section.Key, 0, 16);
                Array.Copy(raw, 48, section.Counter, 0, 16);
                sections.Add(section);
            }
            return sections;
        }

        /// <summary>An NCZ whose first section starts past the header stores the bytes in between as a plain section.</summary>
        private static List<Section> WithGap(List<Section> sections)
        {
            if (sections[0].Offset <= HeaderSize) return sections;
            var walk = new List<Section>(sections.Count + 1)
            {
                new Section { Offset = HeaderSize, Size = sections[0].Offset - HeaderSize, CryptoType = 1 },
            };
            walk.AddRange(sections);
            return walk;
        }

        public static void ReadExactly(IoStream stream, byte[] buffer, int count)
        {
            if (ReadFull(stream, buffer, count) != count)
                throw new PackageException(Strings.T("NSZ / XCZ 文件不完整。"));
        }

        private static int ReadFull(IoStream stream, byte[] buffer, int count)
        {
            int total = 0;
            while (total < count)
            {
                int got = stream.Read(buffer, total, count - total);
                if (got <= 0) break;
                total += got;
            }
            return total;
        }
    }

    /// <summary>AES-CTR as the NCAs use it: nonce (first 8 bytes of the counter) then a big-endian block counter.</summary>
    private sealed class AesCtr : IDisposable
    {
        private readonly Aes _aes;
        private readonly ICryptoTransform _ecb;
        private readonly byte[] _prefix = new byte[16];
        private readonly byte[] _counter = new byte[16];
        private readonly byte[] _keystream = new byte[16];
        private ulong _block;
        private int _skip;

        public AesCtr(byte[] key, byte[] counter)
        {
            _aes = Aes.Create();
            _aes.Mode = CipherMode.ECB;
            _aes.Padding = PaddingMode.None;
            _aes.Key = key;
            _ecb = _aes.CreateEncryptor();
            Array.Copy(counter, 0, _prefix, 0, 8);
        }

        public void Seek(ulong offset)
        {
            _block = offset >> 4;
            _skip = (int)(offset & 15);
            Fill();
        }

        private void Fill()
        {
            Array.Copy(_prefix, 0, _counter, 0, 8);
            BinaryPrimitives.WriteUInt64BigEndian(_counter.AsSpan(8), _block);
            _ecb.TransformBlock(_counter, 0, 16, _keystream, 0);
        }

        public void Transform(byte[] data, int offset, int count)
        {
            int position = offset;
            int end = offset + count;
            while (position < end)
            {
                int take = Math.Min(16 - _skip, end - position);
                for (int k = 0; k < take; k++) data[position + k] ^= _keystream[_skip + k];
                position += take;
                _skip += take;
                if (_skip == 16)
                {
                    _skip = 0;
                    _block++;
                    Fill();
                }
            }
        }

        public void Dispose()
        {
            _ecb.Dispose();
            _aes.Dispose();
        }
    }

    /// <summary>The decompressed byte stream of an NCZBLOCK NCZ: independent blocks, each zstd or stored raw.</summary>
    private sealed class BlockStream : IoStream
    {
        private readonly IoStream _source;
        private readonly long _blockSize;
        private readonly long _totalSize;
        private readonly int[] _compressedSizes;
        private readonly long[] _offsets;
        private readonly Decompressor _decompressor;
        private byte[] _block = Array.Empty<byte>();
        private byte[] _packed = Array.Empty<byte>();
        private int _blockLength;
        private int _blockOffset;
        private int _blockIndex = -1;

        public BlockStream(IoStream source)
        {
            _source = source;
            byte[] head = new byte[24];
            Ncz.ReadExactly(source, head, 24);
            int exponent = head[11];
            if (exponent < 14 || exponent > 28) throw new PackageException(Strings.T("NSZ / XCZ 文件损坏：块大小无效。"));
            _blockSize = 1L << exponent;
            uint blocks = BinaryPrimitives.ReadUInt32LittleEndian(head.AsSpan(12));
            _totalSize = (long)BinaryPrimitives.ReadUInt64LittleEndian(head.AsSpan(16));
            if (blocks == 0 || blocks > (1u << 24) || _totalSize <= 0)
                throw new PackageException(Strings.T("NSZ / XCZ 文件损坏：块表无效。"));
            byte[] sizesRaw = new byte[checked((int)blocks * 4)];
            Ncz.ReadExactly(source, sizesRaw, sizesRaw.Length);
            _compressedSizes = new int[blocks];
            _offsets = new long[blocks];
            long position = source.Position;
            for (int i = 0; i < blocks; i++)
            {
                _compressedSizes[i] = BinaryPrimitives.ReadInt32LittleEndian(sizesRaw.AsSpan(i * 4));
                if (_compressedSizes[i] <= 0) throw new PackageException(Strings.T("NSZ / XCZ 文件损坏：块大小无效。"));
                _offsets[i] = position;
                position += _compressedSizes[i];
            }
            _decompressor = new Decompressor();
        }

        public override bool CanRead => true;
        public override bool CanSeek => false;
        public override bool CanWrite => false;
        public override long Length => _totalSize;
        public override long Position
        {
            get => throw new NotSupportedException();
            set => throw new NotSupportedException();
        }

        public override int Read(byte[] buffer, int offset, int count)
        {
            int produced = 0;
            while (count > 0)
            {
                if (_blockOffset >= _blockLength)
                {
                    if (!LoadNextBlock()) break;
                }
                int take = Math.Min(count, _blockLength - _blockOffset);
                Buffer.BlockCopy(_block, _blockOffset, buffer, offset, take);
                _blockOffset += take;
                offset += take;
                count -= take;
                produced += take;
            }
            return produced;
        }

        private bool LoadNextBlock()
        {
            int next = _blockIndex + 1;
            if (next >= _compressedSizes.Length) return false;
            long remaining = _totalSize - (long)next * _blockSize;
            long expected = Math.Min(_blockSize, remaining);
            if (expected <= 0) return false;
            _source.Position = _offsets[next];
            int compressed = _compressedSizes[next];
            if (_block.Length < expected) _block = new byte[expected];
            if (compressed < expected)
            {
                if (_packed.Length < compressed) _packed = new byte[compressed];
                Ncz.ReadExactly(_source, _packed, compressed);
                int got = _decompressor.Unwrap(_packed.AsSpan(0, compressed), _block.AsSpan(0, (int)expected));
                if (got <= 0) throw new PackageException(Strings.T("NSZ / XCZ 文件损坏：zstd 块解压失败。"));
                _blockLength = got;
            }
            else
            {
                // Stored as it is (the compressed size equals the block's size): read the block's bytes.
                Ncz.ReadExactly(_source, _block, (int)expected);
                _blockLength = (int)expected;
            }
            _blockIndex = next;
            _blockOffset = 0;
            return true;
        }

        public override void Flush()
        {
        }

        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();

        protected override void Dispose(bool disposing)
        {
            if (disposing) _decompressor.Dispose();
            base.Dispose(disposing);
        }
    }
}
