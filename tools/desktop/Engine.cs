namespace Recho.Desktop;

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;

/// <summary>What the install is doing: 0..100 and a short Chinese line for the window (never empty once started).</summary>
public sealed record InstallProgress(int Percent, string Detail);

/// <summary>
/// What the setup and the installed launcher both do: check the player's own game files, install Recho's own files
/// into a folder of its own, keep the game's settings file, and start the game.
///
/// Two shapes of one program: <c>Recho-Setup.exe</c> (setup: choose a source tree and a folder) and <c>Recho.exe</c>
/// (the installed launcher, which the setup copies out of itself). <see cref="Installed"/> tells them apart by the
/// install marker next to the running program, never by a command line.
///
/// Game files come in two shapes. A source tree the player already has (extracted/ and build/eowgame.dll) is read
/// where it is and never copied. A game package (.nsp, .xci, .nsz or .xcz, with the player's prod.keys and an update
/// package when the base game is not 1.1.0) is unpacked into &lt;install&gt;/game/extracted and the game code is
/// built there by the bundled compiler, which gives the same tree layout inside the install folder. The data folder
/// holds just what the game writes (saves, larecomp.ini) and the fonts it reads, and the payload embedded in the
/// program is only the app, the DLLs it loads and the tools that build the game code.
/// </summary>
public sealed class Engine
{
    /// <summary>The first 16 hex digits of the game's main build ID (Echoes of Wisdom 1.1.0).</summary>
    public const string BuildId = "9F221E1AFA65BA54";

    /// <summary>The game code library's id file, as this project's generator makes it.</summary>
    public const string GameLibId = "9ba8800a504f6faf-9F221E1AFA65BA54";

    /// <summary>
    /// The source tree to offer before the player picks one: the nearest folder at or above the running program that
    /// holds the player's own game files, so a setup built into Recho/build/delivery finds the tree above it. When
    /// there is none the usual Recho tree on E: is offered. The installed launcher still reads the marker first.
    /// </summary>
    public static string DefaultSource => FindSource() ?? FallbackSource;

    private const string FallbackSource = @"E:\Folders\Opencode\Recho";

    /// <summary>The nearest folder at or above <see cref="AppContext.BaseDirectory"/> that holds the game files.</summary>
    private static string FindSource()
    {
        try
        {
            string folder = Path.GetFullPath(AppContext.BaseDirectory);
            folder = folder.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            for (int depth = 0; depth < 8; depth++)
            {
                if (LooksLikeSource(folder)) return folder;
                string parent = Path.GetDirectoryName(folder);
                if (string.IsNullOrEmpty(parent) || string.Equals(parent, folder, StringComparison.OrdinalIgnoreCase))
                    break;
                folder = parent;
            }
        }
        catch
        {
            // A program that cannot look at its own folder falls back to the usual tree.
        }
        return null;
    }

    /// <summary>True for a folder holding both the extracted program and the built game code library.</summary>
    private static bool LooksLikeSource(string folder)
    {
        try
        {
            return File.Exists(Path.Combine(folder, "extracted", "exefs", "main"))
                   && File.Exists(Path.Combine(folder, "build", GameLibName));
        }
        catch
        {
            return false;
        }
    }

    private const string MarkerName = "recho-install.json";
    private const string PayloadResource = "Recho-payload.zip";
    private const string AppFolder = "app";
    private const string LauncherName = "Recho.exe";
    private const string GameExeName = "eowrecomp.exe";
    private const string GameLibName = "eowgame.dll";
    private const string SettingsName = "larecomp.ini";
    private const string ShortcutName = "Recho.lnk";

    // Where a game installed from a package lives, under the install folder: extracted/ (exefs, romfs) and build/
    // (eowgame.dll) - the same layout as a source tree, so Play() runs both the same way.
    private const string GameFolder = "game";

    // The settings this front end owns. Every other line of larecomp.ini is left exactly as it was: the in-game menu
    // writes dozens of keys here, and a launcher that rewrote the file would drop the player's own choices.
    private static readonly string[] ManagedKeys =
    {
        "upscaler", "dlss_experimental", "dlss_quality", "resolution", "dynamic_resolution", "fps_cap",
    };

    private static readonly string[] UpscalerWords = { "fsr1", "dlss", "bilinear", "native" };
    private static readonly string[] ResolutionWords =
    {
        "match", "720p", "1080p", "1440p", "1620p", "1800p", "2160p",
    };

    // The frame rates the Frame rate row offers. 0 is Unlimited.
    private static readonly int[] FrameRates = { 30, 45, 60, 90, 120, 0 };

    // The DLSS quality words, by the runtime's own DLSSQ_* value (0 auto, 1 DLAA, 2 quality, 3 balanced, 4 performance,
    // 5 ultra performance).
    private static readonly string[] DlssQualityWords = { "auto", "dlaa", "quality", "balanced", "performance", "ultra" };

    private string _source = DefaultSource;
    private string _update = "";
    private string _keys = "";
    private string _destination = "";
    private string _upscaler = "fsr1";
    private string _resolution = "match";
    private int _fpsCap = 60;
    private int _dlssQuality;
    private bool _shortcut = true;
    private bool _upgrade;

    /// <summary>Reads the install (when this program is the installed launcher) and the current settings.</summary>
    public Engine()
    {
        try
        {
            if (Installed)
            {
                _destination = Path.GetDirectoryName(CurrentExePath()) ?? "";
                _source = ReadMarkerSource(_destination) ?? DefaultSource;
                Load();
            }
            else
            {
                _destination = Path.Combine(TestRoot ?? Path.Combine(LocalAppData, "Programs"), "Recho");
            }
        }
        catch
        {
            // A front end that cannot look at itself still has to open: the fields above already hold usable values.
        }
    }

    /// <summary>True in the installed launcher (the setup copied itself here), false in the setup itself.</summary>
    public bool Installed
    {
        get
        {
            try
            {
                string exe = CurrentExePath();
                if (exe.Length == 0) return false;
                if (!string.Equals(Path.GetFileName(exe), LauncherName, StringComparison.OrdinalIgnoreCase)) return false;
                return IsOurs(Path.GetDirectoryName(exe));
            }
            catch
            {
                return false;
            }
        }
    }

    /// <summary>
    /// The player's own game files: either a tree that holds extracted/ and build/eowgame.dll, or a game package file
    /// (.nsp, .xci, .nsz or .xcz).
    /// </summary>
    public string Source
    {
        get => _source;
        set => _source = value ?? "";
    }

    /// <summary>The optional 1.1.0 update package (NSP / NSZ / XCI / XCZ) that goes with a base game package.</summary>
    public string UpdateSource
    {
        get => _update;
        set => _update = value ?? "";
    }

    /// <summary>The player's prod.keys: read by LibHac to unlock the game packages, never copied or shown.</summary>
    public string KeysPath
    {
        get => _keys;
        set => _keys = value ?? "";
    }

    /// <summary>True while the source is a game package file rather than an already extracted tree.</summary>
    public bool PackageMode => SwitchPackage.IsPackageFile(_source);

    /// <summary>
    /// The game folder of an earlier install in the chosen destination, or "" when there is none. An upgrade keeps the
    /// game files that install already unpacked and only builds the game code again with this build's generator, so the
    /// player does not have to find their package a second time.
    /// </summary>
    public string UpgradeGameFolder
    {
        get
        {
            try
            {
                string dest = Path.GetFullPath((_destination ?? "").Trim());
                if (!IsOurs(dest)) return "";
                string game = Path.Combine(dest, GameFolder);
                return File.Exists(Path.Combine(game, "extracted", "exefs", "main")) ? game : "";
            }
            catch
            {
                return "";
            }
        }
    }

    /// <summary>True when the destination holds an earlier install whose game files can be reused as they are.</summary>
    public bool UpgradeAvailable => UpgradeGameFolder.Length > 0;

    /// <summary>
    /// Upgrade the install in <see cref="Destination"/> in place: the game files it already unpacked are kept and the
    /// game code is built again with this build's generator. Set by the window once it sees an earlier install, and by
    /// <c>--install --dest &lt;installed folder&gt;</c> without <c>--source</c>.
    /// </summary>
    public bool Upgrade
    {
        get => _upgrade;
        set => _upgrade = value;
    }

    /// <summary>The installed version in the destination ("0.3.0+abc…"), or "" when there is no install there.</summary>
    public string InstalledVersion
    {
        get
        {
            try
            {
                string dest = Path.GetFullPath((_destination ?? "").Trim());
                string path = Path.Combine(dest, MarkerName);
                if (!File.Exists(path)) return "";
                using JsonDocument doc = JsonDocument.Parse(File.ReadAllText(path));
                if (doc.RootElement.TryGetProperty("version", out JsonElement value) &&
                    value.ValueKind == JsonValueKind.String) return value.GetString() ?? "";
            }
            catch
            {
            }
            return "";
        }
    }

    /// <summary>This build's own version, as the marker records it.</summary>
    public static string ThisVersion => Version();

    /// <summary>The folder Recho is installed into (the launcher, the app, and the install marker).</summary>
    public string Destination
    {
        get => _destination;
        set => _destination = value ?? "";
    }

    /// <summary>
    /// Where the game keeps what it writes: saves, larecomp.ini and fonts. Outside the install folder, so uninstalling
    /// or replacing the program never touches a save. The game's own files are not here: they stay in the source tree.
    /// </summary>
    public string DataDir
    {
        get
        {
            string test = TestRoot;
            if (test != null) return Path.Combine(test, "data");
            string root = Path.Combine(LocalAppData, "Recho");
            string leaf = SafeLeaf(Destination);
            return string.Equals(leaf, "Recho", StringComparison.OrdinalIgnoreCase) ? Path.Combine(root, "data")
                                                                                   : Path.Combine(root, leaf);
        }
    }

    /// <summary>"fsr1", "dlss", "bilinear" or "native" (the game's own upscaler words).</summary>
    public string Upscaler
    {
        get => _upscaler;
        set => _upscaler = value ?? "";
    }

    /// <summary>"1x", "2x", "match", "75%", "50%", "1080p", "1440p", "1800p" or "2160p" (the internal 3D size).</summary>
    public string Resolution
    {
        get => _resolution;
        set => _resolution = value ?? "";
    }

    /// <summary>The rate the game is paced to (30, 45, 60, 90 or 120), or 0 for unlimited.</summary>
    public int FrameRate
    {
        get => _fpsCap;
        set => _fpsCap = value;
    }

    /// <summary>The DLSS quality: 0 auto, 1 DLAA, 2 quality, 3 balanced, 4 performance, 5 ultra performance.</summary>
    public int DlssQuality
    {
        get => _dlssQuality;
        set => _dlssQuality = value;
    }

    /// <summary>Put a Recho shortcut on the desktop too (a Start menu entry is always made).</summary>
    public bool Shortcut
    {
        get => _shortcut;
        set => _shortcut = value;
    }

    /// <summary>
    /// Whether DLSS can work here: NVIDIA's DLSS module beside the app (or in LARECOMP_UPSCALER_DIR) and the driver's
    /// own NGX core. The module is never shipped with Recho; the player puts it there.
    /// </summary>
    public bool DlssAvailable
    {
        get
        {
            try
            {
                string dir = Path.GetDirectoryName(GameExePath) ?? "";
                bool module = File.Exists(Path.Combine(dir, "nvngx_dlss.dll"));
                string env = Environment.GetEnvironmentVariable("LARECOMP_UPSCALER_DIR");
                if (!module && !string.IsNullOrWhiteSpace(env))
                    module = File.Exists(Path.Combine(env, "nvngx_dlss.dll"));
                if (!module) return false;
                string system = Environment.SystemDirectory;
                if (HasNgxCore(dir) || HasNgxCore(env) || HasNgxCore(system)) return true;
                foreach (string folder in NgxCoreFolders())
                    if (HasNgxCore(folder)) return true;
                return false;
            }
            catch
            {
                return false;
            }
        }
    }

    // The NGX core's module names as NVIDIA ships them: _nvngx.dll since driver 471.11, nvngx.dll before.
    private static readonly string[] NgxCoreNames = { "_nvngx.dll", "nvngx.dll" };

    /// <summary>Whether one of the NGX core modules is in this folder.</summary>
    private static bool HasNgxCore(string folder)
    {
        if (string.IsNullOrWhiteSpace(folder)) return false;
        foreach (string name in NgxCoreNames)
        {
            try
            {
                if (File.Exists(Path.Combine(folder.Trim(), name))) return true;
            }
            catch
            {
            }
        }
        return false;
    }

    /// <summary>
    /// The NGX core's install folder as the driver's installer records it. This is the same lookup NVIDIA's own loader
    /// (nvsdk_ngx_loader.h, NGXLoadCoreLibrary) and runtime/nvn/vulkan/dlss_ngx.cpp do: the DCH key first, then the
    /// legacy one. The folder is inside DriverStore, so the core is never beside the game; without this lookup a
    /// machine with a working driver was reported as having no DLSS.
    /// </summary>
    private static IEnumerable<string> NgxCoreFolders()
    {
        string[] keys =
        {
            @"HKEY_LOCAL_MACHINE\SOFTWARE\NVIDIA Corporation\Global\NGXCore",
            @"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\nvlddmkm\Parameters\NGXCore",
        };
        foreach (string key in keys)
        {
            foreach (string value in new[] { "FullPath", "NGXPath" })
            {
                string path = null;
                try
                {
                    path = Microsoft.Win32.Registry.GetValue(key, value, null) as string;
                }
                catch
                {
                    // A missing key or value is the normal answer on a machine without an NVIDIA driver.
                }
                if (!string.IsNullOrWhiteSpace(path)) yield return path.Trim();
            }
        }
    }

    /// <summary>The game's program as installed (what <see cref="Play"/> starts).</summary>
    public string GameExePath => Path.Combine(Destination, AppFolder, GameExeName);

    /// <summary>Where this program itself runs from.</summary>
    public static string CurrentExePath()
    {
        try
        {
            string path = Environment.ProcessPath;
            if (!string.IsNullOrEmpty(path)) return path;
        }
        catch
        {
        }
        try
        {
            // AppContext.BaseDirectory, not Assembly.Location: the latter is empty in a single-file app and the
            // trimmer cannot see through it (IL3000).
            Assembly entry = Assembly.GetEntryAssembly() ?? Assembly.GetExecutingAssembly();
            string name = entry.GetName().Name;
            if (string.IsNullOrEmpty(name)) return "";
            return Path.Combine(AppContext.BaseDirectory, name + ".exe");
        }
        catch
        {
            return "";
        }
    }

    /// <summary>
    /// Empty when the source tree, the install folder and the video settings are usable; a Chinese sentence saying what
    /// is wrong otherwise (the window shows it as it is).
    /// </summary>
    public string Validate()
    {
        if (!UpscalerWords.Contains(_upscaler ?? "", StringComparer.Ordinal))
            return Strings.T("放大方式无效（只能是 fsr1、dlss、bilinear 或 native）。");
        if (!ResolutionWords.Contains(_resolution ?? "", StringComparer.Ordinal))
            return Strings.T("分辨率无效（只能是 match、720p、1080p、1440p、1620p、1800p 或 2160p）。");
        if (!FrameRates.Contains(_fpsCap))
            return Strings.T("帧率无效（只能是 30、45、60、90、120 或不限）。");
        if (_dlssQuality < 0 || _dlssQuality >= DlssQualityWords.Length)
            return Strings.T("DLSS 档位无效（只能是 auto、dlaa、quality、balanced、performance 或 ultra）。");

        string source = (_source ?? "").Trim();
        if (_upgrade)
        {
            // An upgrade keeps the earlier install's own game files: whatever the source box still shows is not read.
            return ValidateUpgrade();
        }
        if (source.Length == 0) return Strings.T("请选择游戏文件所在的目录，或 NSP / XCI / NSZ 游戏文件。");
        if (SwitchPackage.IsPackageFile(source)) return ValidatePackage(source);
        if (File.Exists(source)) return Strings.T("不支持的游戏文件格式：只支持 NSP、XCI、NSZ、XCZ。");
        if (!Directory.Exists(source)) return Strings.F("找不到这个目录：{0}", source);

        string main = Path.Combine(source, "extracted", "exefs", "main");
        if (!File.Exists(main))
            return Strings.T("这个目录里没有 extracted/exefs/main：请选择解包好游戏文件的 Recho 目录。");

        string buildId;
        try
        {
            buildId = ReadBuildId(main);
        }
        catch (Exception ex)
        {
            return Strings.F("无法读取游戏程序：{0}", ex.Message);
        }
        if (buildId == null)
            return Strings.T("extracted/exefs/main 不是游戏程序（没有 NSO0 文件头）。");
        if (!string.Equals(buildId, BuildId, StringComparison.OrdinalIgnoreCase))
            return Strings.F("游戏版本不符：需要 1.1.0（{0}），这个目录里是 {1}。", BuildId, buildId);

        if (!Directory.Exists(Path.Combine(source, "extracted", "romfs")))
            return Strings.T("这个目录里没有 extracted/romfs：游戏文件不完整。");

        string lib = Path.Combine(source, "build", GameLibName);
        if (!File.Exists(lib))
            return Strings.T("缺少 build/eowgame.dll：请先在源码目录里编译游戏代码（make GEN=generated-eow）。");
        string libIdPath = lib + ".id";
        if (!File.Exists(libIdPath))
            return Strings.T("缺少 build/eowgame.dll.id：游戏代码需要重新编译。");
        string libId;
        try
        {
            libId = File.ReadAllText(libIdPath).Trim();
        }
        catch (Exception ex)
        {
            return Strings.F("无法读取 build/eowgame.dll.id：{0}", ex.Message);
        }
        if (!string.Equals(libId, GameLibId, StringComparison.OrdinalIgnoreCase))
        {
            if (libId.EndsWith("-" + BuildId, StringComparison.OrdinalIgnoreCase))
                return Strings.F("eowgame.dll 是别的构建生成的（{0}），请在这个源码目录里重新编译。", libId);
            return Strings.F("eowgame.dll 与游戏版本不匹配（{0}），需要 {1}。", libId, GameLibId);
        }

        return ValidateDestination(source);
    }

    // ---------------------------------------------------------------- package install checks

    /// <summary>
    /// Empty when the destination can be upgraded in place, a Chinese sentence saying why not otherwise. An upgrade
    /// reuses the game files the earlier install unpacked (&lt;install&gt;/game/extracted) and only builds the game code
    /// again with this build's generator, so nothing of the player's own has to be chosen a second time.
    /// </summary>
    private string ValidateUpgrade()
    {
        string destination = (_destination ?? "").Trim();
        if (destination.Length == 0) return Strings.F("请选择安装位置，例如 {0}。", SuggestFolder(null));
        if (!Path.IsPathRooted(destination)) return Strings.F("安装位置必须是完整路径，例如 {0}。", SuggestFolder(null));

        string full;
        try
        {
            full = Path.GetFullPath(destination);
        }
        catch (Exception)
        {
            return Strings.F("安装位置无效，请换一个文件夹，例如 {0}。", SuggestFolder(null));
        }

        if (!IsOurs(full)) return Strings.T("这个文件夹里没有已安装的 Recho，请选择游戏文件后再安装。");

        string game = Path.Combine(full, GameFolder);
        string main = Path.Combine(game, "extracted", "exefs", "main");
        if (!File.Exists(main))
            return Strings.F("安装目录里的游戏文件不完整（缺少 {0}）：请选择游戏文件后重新安装。", main);

        string buildId;
        try
        {
            buildId = ReadBuildId(main);
        }
        catch (Exception ex)
        {
            return Strings.F("无法读取安装目录里的游戏程序：{0} 请选择游戏文件后重新安装。", ex.Message);
        }
        if (buildId == null)
            return Strings.T("安装目录里的游戏程序无效（没有 NSO0 文件头）：请选择游戏文件后重新安装。");
        if (!string.Equals(buildId, BuildId, StringComparison.OrdinalIgnoreCase))
            return Strings.F("安装目录里的游戏版本不符：需要 1.1.0（{0}），这里是 {1}。", BuildId, buildId);

        if (!Directory.Exists(Path.Combine(game, "extracted", "romfs")))
            return Strings.T("安装目录里的游戏文件不完整（缺少 game/extracted/romfs）：请选择游戏文件后重新安装。");

        if (!HasPayloadGameExe())
            return Strings.F("安装包不完整：内嵌的程序里没有游戏程序 {0}。", GameExeName);

        return CheckSpace("", "");
    }

    /// <summary>Whether the embedded payload carries the app (the upgrade builds the game code with it).</summary>
    private static bool HasPayloadGameExe()
    {
        try
        {
            using ZipArchive zip = OpenPayload();
            if (zip == null) return false;
            // The payload's entries are the app folder's own contents (ExtractPayload writes them under app/).
            return zip.Entries.Any(e => string.Equals(e.FullName.Replace('\\', '/'), GameExeName, StringComparison.OrdinalIgnoreCase));
        }
        catch
        {
            return false;
        }
    }

    private readonly Dictionary<string, PackageInspection> _inspections = new Dictionary<string, PackageInspection>(StringComparer.Ordinal);

    /// <summary>Inspect() of a package, remembered while the file and the keys are unchanged (the window validates often).</summary>
    private PackageInspection InspectCached(string packagePath)
    {
        string key;
        try
        {
            var file = new FileInfo(packagePath);
            var keys = new FileInfo((_keys ?? "").Trim());
            key = file.FullName + "|" + file.Length + "|" + file.LastWriteTimeUtc.Ticks + "|" +
                  keys.FullName + "|" + (keys.Exists ? keys.Length + "|" + keys.LastWriteTimeUtc.Ticks : "missing");
        }
        catch
        {
            key = packagePath + "|" + (_keys ?? "");
        }
        if (_inspections.TryGetValue(key, out PackageInspection cached)) return cached;
        PackageInspection value = SwitchPackage.Inspect(_keys, packagePath);
        if (_inspections.Count > 16) _inspections.Clear();
        _inspections[key] = value;
        return value;
    }

    /// <summary>Checks a game package (base, optional update, prod.keys) before anything is written.</summary>
    private string ValidatePackage(string source)
    {
        if (!File.Exists(source)) return Strings.F("找不到游戏文件：{0}", source);
        string keys = (_keys ?? "").Trim();
        if (keys.Length == 0) return Strings.T("请选择密钥文件（prod.keys）。");
        if (!File.Exists(keys)) return Strings.F("找不到密钥文件：{0}", keys);
        string keyError = SwitchPackage.KeyError(keys);
        if (keyError.Length > 0) return keyError;

        PackageInspection baseInfo = InspectCached(source);
        if (baseInfo.Error.Length > 0) return Strings.F("本体文件：{0}", baseInfo.Error);
        if (!baseInfo.HasApplication) return Strings.T("本体文件里没有游戏内容（Application）。");
        if (!string.Equals(baseInfo.BaseTitleId, SwitchPackage.GameTitleId, StringComparison.OrdinalIgnoreCase))
            return Strings.F("这不是《塞尔达传说：智慧的再现》的本体（title ID {0}）。", baseInfo.BaseTitleId);

        string update = (_update ?? "").Trim();
        if (update.Length > 0)
        {
            if (!SwitchPackage.IsPackageFile(update)) return Strings.T("更新包格式不支持：只支持 NSP、XCI、NSZ、XCZ。");
            if (!File.Exists(update)) return Strings.F("找不到更新包：{0}", update);
        }

        // Effective version: the update's control data when there is one; a merged package brings its own patch.
        PackageInspection updateInfo = null;
        if (update.Length > 0)
        {
            updateInfo = InspectCached(update);
            if (updateInfo.Error.Length > 0) return Strings.F("更新包：{0}", updateInfo.Error);
            if (!updateInfo.HasPatch) return Strings.T("更新包里没有更新补丁（Patch）。");
        }
        PackageInspection newest = updateInfo ?? baseInfo;
        if (newest.HasPatch && !string.Equals(newest.PatchTitleId, SwitchPackage.GameUpdateTitleId, StringComparison.OrdinalIgnoreCase))
            return Strings.F(updateInfo != null ? "这个更新包不属于《智慧的再现》（title ID {0}）。"
                                                : "这个合并包里的更新内容不属于《智慧的再现》（title ID {0}）。",
                            newest.PatchTitleId);
        string version = newest.DisplayVersion;
        if (version.Length == 0) return Strings.T("无法读取游戏版本：请确认密钥文件（prod.keys）与游戏文件匹配。");
        if (!string.Equals(version, SwitchPackage.RequiredVersion, StringComparison.Ordinal))
        {
            if (updateInfo != null) return Strings.F("游戏版本不符：更新包是 {0}，需要 {1}。", version, SwitchPackage.RequiredVersion);
            return Strings.F("游戏版本不符：所选游戏文件是 {0}，需要 {1}。请再选择 1.1.0 更新包（NSP / NSZ）。", version, SwitchPackage.RequiredVersion);
        }

        string destinationError = ValidateDestination(source);
        if (destinationError.Length > 0) return destinationError;
        return CheckSpace(source, update);
    }

    /// <summary>Whether the destination's disk has room for unpacking and building (about 12 GB, 7 GB more for an NSZ/XCZ).</summary>
    private string CheckSpace(string basePath, string updatePath)
    {
        try
        {
            string full = Path.GetFullPath((_destination ?? "").Trim());
            string root = Path.GetPathRoot(full) ?? "";
            if (root.Length == 0) return "";
            var drive = new DriveInfo(root);
            if (!drive.IsReady) return "";
            long free = drive.AvailableFreeSpace;
            long needed = 12L << 30;
            if (SwitchPackage.IsCompressedFile(basePath) || SwitchPackage.IsCompressedFile(updatePath)) needed += 7L << 30;
            if (free < needed)
            {
                return Strings.F("安装位置所在磁盘空间不足：需要约 {0} GB 可用空间，当前只有 {1} GB。", (needed >> 30), (free >> 30));
            }
        }
        catch
        {
            // A drive that cannot be measured (network share, odd path) is checked by the writes themselves.
        }
        return "";
    }

    /// <summary>Installs Recho: the launcher, the app, the game's files in the data folder, settings and a shortcut.</summary>
    /// <param name="progress">0 to 100 with a status line, for the window. May be null.</param>
    public Task InstallAsync(IProgress<InstallProgress> progress)
    {
        string error = Validate();
        if (error.Length > 0) throw new InvalidOperationException(error);
        return Task.Run(() => InstallCore(progress));
    }

    /// <summary>Opens the installed launcher (nothing to do when this program is it).</summary>
    public void OpenLauncher()
    {
        if (Installed) return;
        string exe = Path.Combine(Destination, LauncherName);
        if (!File.Exists(exe)) throw new InvalidOperationException(Strings.F("还没有安装：找不到 {0}。", exe));
        Process.Start(new ProcessStartInfo(exe)
        {
            UseShellExecute = true,
            WorkingDirectory = Destination,
        });
    }

    /// <summary>
    /// Writes this front end's video settings into the game's larecomp.ini, keeping every other line (the in-game
    /// menu's own settings, and anything the player edited by hand).
    /// </summary>
    public void Save()
    {
        WriteSettings(new Dictionary<string, string>(StringComparer.Ordinal)
        {
            ["upscaler"] = _upscaler,
            ["dlss_experimental"] = string.Equals(_upscaler, "dlss", StringComparison.Ordinal) ? "1" : "0",
            ["dlss_quality"] = _dlssQuality.ToString(CultureInfo.InvariantCulture),
            ["resolution"] = _resolution,
            ["fps_cap"] = _fpsCap.ToString(CultureInfo.InvariantCulture),
            ["dynamic_resolution"] = "0",
        }, ManagedKeys);

        // The installed launcher may be pointed at another source tree: the marker carries it, so the next start
        // (and the next reinstall) reads the tree the player actually chose.
        if (Installed) WriteMarkerSource(Destination, _source);
    }

    /// <summary>Reads the video settings the game's larecomp.ini holds now (anything unreadable keeps the defaults).</summary>
    public void Load()
    {
        try
        {
            string path = Path.Combine(DataDir, SettingsName);
            if (!File.Exists(path)) return;
            foreach (string line in File.ReadAllLines(path))
            {
                if (!TryKey(line, out string key)) continue;
                string value = ValueOf(line);
                if (key == "upscaler")
                {
                    if (UpscalerWords.Contains(value, StringComparer.Ordinal)) _upscaler = value;
                }
                else if (key == "resolution")
                {
                    if (ResolutionWords.Contains(value, StringComparer.Ordinal)) _resolution = value;
                }
                else if (key == "fps_cap")
                {
                    if (int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out int cap) &&
                        FrameRates.Contains(cap))
                        _fpsCap = cap;
                }
                else if (key == "dlss_quality")
                {
                    if (int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out int quality) &&
                        quality >= 0 && quality < DlssQualityWords.Length)
                        _dlssQuality = quality;
                }
            }
        }
        catch
        {
            // An unreadable settings file is not a reason to refuse to start: the defaults are already set.
        }
    }

    /// <summary>
    /// Sets larecomp.ini's <c>language</c> line - the language of the game's text and of its in-game menu - and leaves
    /// every other line as it was. Written once, when the player picks a language for the window; the game's own
    /// Language row (runtime/settings.c) may change it again later, and this front end never touches it afterwards.
    /// </summary>
    public void SetGameLanguage(string gameCode)
    {
        if (string.IsNullOrEmpty(gameCode)) return;
        WriteSettings(new Dictionary<string, string>(StringComparer.Ordinal) { ["language"] = gameCode },
                      new[] { "language" });
    }

    /// <summary>
    /// Rewrites the given keys of larecomp.ini and keeps every other line exactly as it was (the in-game menu writes
    /// dozens of keys here, and a launcher that rewrote the file would drop the player's own choices). A key the file
    /// does not have is appended.
    /// </summary>
    private void WriteSettings(Dictionary<string, string> wanted, string[] order)
    {
        Directory.CreateDirectory(DataDir);
        string path = Path.Combine(DataDir, SettingsName);
        string text = "";
        try
        {
            if (File.Exists(path)) text = File.ReadAllText(path);
        }
        catch (Exception ex)
        {
            throw new InvalidOperationException(Strings.F("无法读取设置文件 {0}：{1}", path, ex.Message), ex);
        }

        string eol = text.Contains("\r\n", StringComparison.Ordinal) ? "\r\n" : "\n";
        var lines = new List<string>();
        if (text.Length > 0)
        {
            lines.AddRange(text.Replace("\r\n", "\n").Split('\n'));
            if (lines.Count > 0 && lines[lines.Count - 1].Length == 0) lines.RemoveAt(lines.Count - 1);
        }

        var seen = new HashSet<string>(StringComparer.Ordinal);
        for (int i = 0; i < lines.Count; i++)
        {
            if (!TryKey(lines[i], out string key) || !wanted.ContainsKey(key)) continue;
            lines[i] = key + " = " + wanted[key];
            seen.Add(key);
        }
        if (lines.Count == 0)
            lines.Add("# Recho settings (the in-game menu writes the rest: F1, Esc, or Minus+Plus on a controller)");
        foreach (string key in order)
            if (!seen.Contains(key)) lines.Add(key + " = " + wanted[key]);

        var builder = new StringBuilder();
        foreach (string line in lines) builder.Append(line).Append(eol);

        string temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllText(temp, builder.ToString(), new UTF8Encoding(false));
            File.Move(temp, path, true);
        }
        catch (Exception ex)
        {
            try
            {
                if (File.Exists(temp)) File.Delete(temp);
            }
            catch
            {
            }
            throw new InvalidOperationException(Strings.F("无法写入设置文件 {0}：{1}", path, ex.Message), ex);
        }
    }

    /// <summary>
    /// Starts the game straight from the source tree: the extracted files and build/eowgame.dll are passed where they
    /// are, and the data folder is only where saves, larecomp.ini and fonts live. No update check, and the in-game start
    /// screen skipped (this front end is that start screen). Returns at once; the caller may watch the process.
    /// </summary>
    public Process Play()
    {
        string exe = GameExePath;
        if (!File.Exists(exe)) throw new InvalidOperationException(Strings.T("还没有安装：找不到游戏程序，请先安装。"));

        string source = (_source ?? "").Trim();
        if (source.Length == 0) throw new InvalidOperationException(Strings.T("请选择游戏文件所在的目录。"));
        string extracted = Path.GetFullPath(Path.Combine(source, "extracted"));
        if (!File.Exists(Path.Combine(extracted, "exefs", "main")))
            throw new InvalidOperationException(Strings.T("游戏文件不完整：源目录里没有 extracted/exefs/main，请检查游戏文件。"));
        string lib = Path.GetFullPath(Path.Combine(source, "build", GameLibName));
        if (!File.Exists(lib))
            throw new InvalidOperationException(Strings.T("游戏文件不完整：源目录里没有 build/eowgame.dll，请先编译游戏代码。"));

        string data = DataDir;
        Directory.CreateDirectory(data);
        Save();

        var start = new ProcessStartInfo(exe)
        {
            UseShellExecute = false,
            WorkingDirectory = data,
        };
        start.ArgumentList.Add("--data-dir");
        start.ArgumentList.Add(data);
        start.ArgumentList.Add("--no-update-check");
        start.ArgumentList.Add(extracted);

        start.Environment["LARECOMP_DATA_ROOT"] = data;
        start.Environment["LARECOMP_GAME_LIB"] = lib;
        start.Environment["LARECOMP_SAVE_DIR"] = Path.Combine(data, "saves");
        start.Environment["LARECOMP_SETTINGS"] = Path.Combine(data, SettingsName);
        start.Environment["LARECOMP_NO_LAUNCHER"] = "1";
        start.Environment["LARECOMP_NO_UPDATE_CHECK"] = "1";

        Process process = Process.Start(start);
        if (process == null) throw new InvalidOperationException(Strings.T("无法启动游戏。"));
        return process;
    }

    /// <summary>
    /// Removes what the install put down: the files of the embedded payload, the launcher, the shortcuts, the game
    /// files it unpacked from a package into &lt;install&gt;/game, and the marker. The payload names come from the
    /// payload itself, so only files this build shipped can be deleted; the data folder (saves, settings, fonts) and
    /// a source tree the player picked are left alone, and nothing outside the install folder is touched.
    /// </summary>
    public void Uninstall()
    {
        if (!Installed) throw new InvalidOperationException(Strings.T("只有在已安装的启动器里才能卸载。"));
        string dest = Path.GetFullPath(Destination);
        if (!IsOurs(dest)) throw new InvalidOperationException(Strings.T("这个文件夹不是 Recho 的安装目录，已停止。"));
        if (HasReparseAncestor(dest)) throw new InvalidOperationException(Strings.T("安装目录的路径里有一个链接，已停止。"));

        List<string> payload = PayloadEntryPaths();
        if (payload.Count == 0)
            throw new InvalidOperationException(Strings.F("安装包不完整，无法安全卸载（请手动删除 {0}）。", dest));

        string app = Path.GetFullPath(Path.Combine(dest, AppFolder));
        var failed = new List<string>();
        var folders = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (string relative in payload)
        {
            string path;
            try
            {
                path = Path.GetFullPath(Path.Combine(dest, relative.Replace('/', Path.DirectorySeparatorChar)));
            }
            catch
            {
                continue;
            }
            if (!Under(path, app) || string.Equals(path, app, StringComparison.OrdinalIgnoreCase)) continue;
            try
            {
                if (IsReparse(path)) continue;
                if (File.Exists(path)) File.Delete(path);
                string dir = Path.GetDirectoryName(path);
                while (!string.IsNullOrEmpty(dir) && Under(dir, app) &&
                       !string.Equals(dir, app, StringComparison.OrdinalIgnoreCase))
                {
                    folders.Add(dir);
                    dir = Path.GetDirectoryName(dir);
                }
            }
            catch
            {
                failed.Add(path);
            }
        }

        // Folders the payload needed, deepest first; only when they are empty (a folder holding anything else stays).
        foreach (string dir in folders.OrderByDescending(d => d.Length))
        {
            try
            {
                if (Directory.Exists(dir) && !IsReparse(dir)) Directory.Delete(dir, false);
            }
            catch
            {
            }
        }
        try
        {
            if (Directory.Exists(app) && !IsReparse(app) && !Directory.EnumerateFileSystemEntries(app).Any())
                Directory.Delete(app, false);
        }
        catch
        {
        }

        // Game files this install unpacked from a package and built itself (<install>/game) are the install's own and go
        // with it. A source tree elsewhere, or the data folder (saves, settings, fonts), is never touched.
        if (SelfInstalledGame)
        {
            string game = Path.GetFullPath(Path.Combine(dest, GameFolder));
            if (Under(game, dest) && !string.Equals(game, dest, StringComparison.OrdinalIgnoreCase) &&
                Directory.Exists(game) && !IsReparse(game))
            {
                try
                {
                    Directory.Delete(game, true);
                }
                catch
                {
                    failed.Add(game);
                }
            }
        }

        RemoveShortcuts();
        try
        {
            File.Delete(Path.Combine(dest, MarkerName));
        }
        catch
        {
        }

        string exe = CurrentExePath();
        string renamed = Path.Combine(dest, LauncherName + ".old");
        bool moved = false;
        try
        {
            // A .old left by an earlier run is not this install's to delete: a second name is used instead.
            string target = renamed;
            for (int n = 1; File.Exists(target) && n < 10; n++)
                target = Path.Combine(dest, LauncherName + ".old" + n.ToString(CultureInfo.InvariantCulture));
            if (SamePath(Path.GetDirectoryName(exe) ?? "", dest) && !File.Exists(target))
            {
                File.Move(exe, target);  // a running program can be renamed, never deleted
                renamed = target;
                moved = true;
            }
        }
        catch
        {
        }
        // Only the file this run renamed is scheduled for deletion; an existing .old is left where it is.
        if (moved) ScheduleRemoval(renamed, dest);
        else ScheduleRemoval(exe, dest);

        if (failed.Count > 0)
            throw new InvalidOperationException(Strings.F("卸载没有完成：有文件正在使用，请关闭 Recho 后重试（{0}）。", failed[0]));
    }

    // ---------------------------------------------------------------- install

    /// <summary>
    /// Moves the installed launcher out of the way so this program can take its name: Windows lets a running program be
    /// renamed, never overwritten. The moved copy is scheduled for deletion, like the uninstall does; an .old another
    /// run left behind is not this run's to touch, so a numbered name is used instead.
    /// </summary>
    private static void RenameRunningLauncher(string dest)
    {
        string launcher = Path.Combine(dest, LauncherName);
        if (!File.Exists(launcher)) return;
        try
        {
            string target = launcher + ".old";
            for (int n = 1; File.Exists(target) && n < 10; n++)
                target = launcher + ".old" + n.ToString(CultureInfo.InvariantCulture);
            File.Move(launcher, target);
            ScheduleRemoval(target, dest);
        }
        catch
        {
            // Not running (or not movable): the copy below overwrites it as it always has.
        }
    }

    private void InstallCore(IProgress<InstallProgress> progress)
    {
        void Report(int value, string detail)
        {
            try
            {
                progress?.Report(new InstallProgress(Math.Clamp(value, 0, 100), detail ?? ""));
            }
            catch
            {
            }
        }

        string dest = Path.GetFullPath(Destination);
        string data = DataDir;
        try
        {
            bool package = SwitchPackage.IsPackageFile((_source ?? "").Trim());
            string packagePath = package ? _source.Trim() : "";
            bool upgrade = _upgrade;
            Report(0, upgrade ? Strings.T("正在准备升级…") : Strings.T("正在准备安装…"));
            Directory.CreateDirectory(dest);
            Directory.CreateDirectory(data);

            string self = CurrentExePath();
            string launcher = Path.Combine(dest, LauncherName);
            // An upgrade runs from the new setup, which writes itself over the installed launcher: that copy is running
            // (or was, a moment ago), so it is renamed first and this program takes its name.
            if (upgrade && SamePath(self, launcher)) throw new InvalidOperationException(Strings.T("升级需要从安装包运行，而不是已安装的启动器。"));
            if (!SamePath(self, launcher))
            {
                if (upgrade) RenameRunningLauncher(dest);
                File.Copy(self, launcher, true);
            }
            Report(4, Strings.T("正在释放程序文件…"));

            List<string> entries = ExtractPayload(dest, fraction => Report(4 + (int)(fraction * 20), Strings.T("正在释放程序文件…")));
            Report(24, Strings.T("正在复制字体…"));

            CopyFonts();
            if (package)
            {
                // Game files from the player's own package: <install>/game/extracted (exefs, romfs) and game code in
                // <install>/game/build - a source tree layout of its own, so Play() and Validate() treat it like one.
                string gameRoot = Path.Combine(dest, GameFolder);
                string extracted = Path.Combine(gameRoot, "extracted");
                Directory.CreateDirectory(gameRoot);
                Report(25, Strings.T("正在解包游戏文件…"));
                SwitchPackage.Extract(_keys, packagePath, _update.Trim(), extracted,
                    (fraction, detail) => Report(25 + (int)(Math.Clamp(fraction, 0, 1) * 35), detail));

                string main = Path.Combine(extracted, "exefs", "main");
                string buildId = ReadBuildId(main);
                if (buildId == null)
                    throw new InvalidOperationException(Strings.F("解包后的游戏程序无效：{0}。", main));
                if (!string.Equals(buildId, BuildId, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException(Strings.F("游戏版本不符：需要 1.1.0（{0}），解包出的游戏程序是 {1}。请选择 1.1.0 更新包。", BuildId, buildId));

                Report(60, Strings.T("正在构建游戏代码（首次较慢，请耐心等待）…"));
                BuildGameCode(extracted, data, (fraction, detail) =>
                    Report(60 + (int)(Math.Clamp(fraction, 0, 1) * 35), detail));

                string buildDir = Path.Combine(gameRoot, "build");
                Directory.CreateDirectory(buildDir);
                string builtLib = Path.Combine(extracted, GameLibName);
                string builtId = builtLib + ".id";
                if (!File.Exists(builtLib) || !File.Exists(builtId))
                    throw new InvalidOperationException(Strings.F("游戏代码构建结束，但没有找到 {0}。", GameLibName));
                string libId;
                try
                {
                    libId = File.ReadAllText(builtId).Trim();
                }
                catch (Exception ex)
                {
                    throw new InvalidOperationException(Strings.F("无法读取构建出的 {0}.id：{1}", GameLibName, ex.Message), ex);
                }
                if (!string.Equals(libId, GameLibId, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException(Strings.F("构建出的游戏代码与游戏版本不匹配（{0}），需要 {1}。", libId, GameLibId));
                File.Move(builtLib, Path.Combine(buildDir, GameLibName), true);
                File.Move(builtId, Path.Combine(buildDir, GameLibName + ".id"), true);
                _source = gameRoot;
                Report(96, Strings.T("正在写入设置…"));
            }
            else if (upgrade)
            {
                // The earlier install's game files stay where they are: the game code is built again beside them, so an
                // upgrade costs the compilation and nothing else. <install>/game/build keeps the result.
                string gameRoot = Path.Combine(dest, GameFolder);
                string extracted = Path.Combine(gameRoot, "extracted");
                Report(24, Strings.T("正在构建游戏代码（复用已解包的游戏文件，首次较慢）…"));
                BuildGameCode(extracted, data, (fraction, detail) =>
                    Report(24 + (int)(Math.Clamp(fraction, 0, 1) * 71), detail));

                string buildDir = Path.Combine(gameRoot, "build");
                Directory.CreateDirectory(buildDir);
                string builtLib = Path.Combine(extracted, GameLibName);
                string builtId = builtLib + ".id";
                if (!File.Exists(builtLib) || !File.Exists(builtId))
                    throw new InvalidOperationException(Strings.F("游戏代码构建结束，但没有找到 {0}。", GameLibName));
                string libId;
                try
                {
                    libId = File.ReadAllText(builtId).Trim();
                }
                catch (Exception ex)
                {
                    throw new InvalidOperationException(Strings.F("无法读取构建出的 {0}.id：{1}", GameLibName, ex.Message), ex);
                }
                if (!string.Equals(libId, GameLibId, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException(Strings.F("构建出的游戏代码与游戏版本不匹配（{0}），需要 {1}。", libId, GameLibId));
                File.Move(builtLib, Path.Combine(buildDir, GameLibName), true);
                File.Move(builtId, Path.Combine(buildDir, GameLibName + ".id"), true);
                _source = gameRoot;
                Report(96, Strings.T("正在写入设置…"));
            }

            Save();
            WriteMarker(dest, entries, package || upgrade, packagePath);
            Report(98, Strings.T("正在创建快捷方式…"));

            CreateShortcuts();
            Report(100, Strings.T("安装完成"));
        }
        catch (InvalidOperationException)
        {
            throw;
        }
        catch (Exception ex)
        {
            throw new InvalidOperationException(Strings.F("安装失败：{0}", ex.Message), ex);
        }
    }

    /// <summary>
    /// Builds the game code (game_dir/eowgame.dll and its .id) with the app's own generator and the bundled compiler:
    /// eowrecomp --prepare, the same headless setup the upstream launcher uses. It also prepares the shader caches in
    /// the data folder, so the first start is quick. <paramref name="report"/> gets 0..1 and a Chinese status line.
    /// </summary>
    private void BuildGameCode(string gameDir, string dataDir, Action<double, string> report)
    {
        string exe = GameExePath;
        if (!File.Exists(exe)) throw new InvalidOperationException(Strings.F("安装包不完整：找不到游戏程序 {0}。", exe));
        var start = new ProcessStartInfo(exe)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            WorkingDirectory = dataDir,
            StandardOutputEncoding = new UTF8Encoding(false),
        };
        start.ArgumentList.Add("--data-dir");
        start.ArgumentList.Add(dataDir);
        start.ArgumentList.Add("--prepare");
        start.ArgumentList.Add("--no-update-check");
        start.ArgumentList.Add("--game-files");
        start.ArgumentList.Add(gameDir);
        start.ArgumentList.Add(gameDir);
        start.Environment["LARECOMP_NO_UPDATE_CHECK"] = "1";

        object gate = new object();
        string lastError = null;
        double fraction = 0;
        using var process = new Process { StartInfo = start };
        process.OutputDataReceived += (sender, e) =>
        {
            string line = (e.Data ?? "").Trim();
            if (line.StartsWith("progress ", StringComparison.Ordinal))
            {
                // "progress 0.123 Step text": the build's own progress, then the shader preparation.
                string rest = line.Substring(9).Trim();
                int space = rest.IndexOf(' ');
                string number = space < 0 ? rest : rest.Substring(0, space);
                string step = space < 0 ? "" : rest.Substring(space + 1).Trim();
                if (!double.TryParse(number, NumberStyles.Float, CultureInfo.InvariantCulture, out double value)) return;
                fraction = Math.Clamp(value, 0, 1);
                report(fraction, Strings.F("正在构建游戏代码：{0}", SetupStepText(step)));
            }
            else if (line.StartsWith("error ", StringComparison.Ordinal))
            {
                lock (gate) lastError = line.Substring(6).Trim();
            }
        };
        process.ErrorDataReceived += (sender, e) =>
        {
            // The log file has the details (eowrecomp.log in the data folder); draining stderr keeps the pipe free.
        };
        process.Start();
        process.BeginOutputReadLine();
        process.BeginErrorReadLine();
        process.WaitForExit();
        if (process.ExitCode != 0)
        {
            string why;
            lock (gate) why = lastError;
            if (string.IsNullOrEmpty(why)) why = Strings.F("游戏代码构建失败（退出码 {0}）", process.ExitCode);
            string log = Path.Combine(dataDir, "eowrecomp.log");
            throw new InvalidOperationException(why + (File.Exists(log) ? Strings.F("（详细日志见 {0}）", log) : ""));
        }
        if (!File.Exists(Path.Combine(gameDir, GameLibName)))
            throw new InvalidOperationException(Strings.F("游戏代码构建结束，但没有生成 {0}。", GameLibName));
        report(1.0, Strings.T("正在构建游戏代码：完成"));
    }

    /// <summary>The setup step names eowrecomp --prepare prints, in the window's language.</summary>
    private static string SetupStepText(string step)
    {
        switch (step)
        {
            case "Checking completed build files...": return Strings.T("检查构建缓存…");
            case "Reading the game code...": return Strings.T("读取游戏代码…");
            case "Resuming compilation...": return Strings.T("继续编译…");
            case "Recompiling...": return Strings.T("重编译…");
            case "Finishing...": return Strings.T("收尾…");
            case "Preparing shaders": return Strings.T("准备着色器…");
            case "Copying the game files...": return Strings.T("复制游戏文件…");
            case "Looking for the game files...": return Strings.T("查找游戏文件…");
            case "Game files ready.": return Strings.T("准备完成");
            case "Ready to play": return Strings.T("完成");
            default: return step.Length > 0 ? step : Strings.T("编译中…");
        }
    }

    /// <summary>
    /// Writes the embedded payload under &lt;install&gt;/app. Returns the files it wrote, as paths relative to the
    /// install folder (forward slashes), which is what the marker keeps: the install never records a path outside it.
    /// </summary>
    private List<string> ExtractPayload(string dest, Action<double> progress)
    {
        string app = Path.GetFullPath(Path.Combine(dest, AppFolder));
        Directory.CreateDirectory(app);
        var written = new List<string>();
        using (ZipArchive zip = OpenPayload() ?? throw new InvalidOperationException(
                   Strings.T("安装包不完整：缺少内置文件包。请用 tools/desktop/package.ps1 重新生成 Recho-Setup.exe。")))
        {
            List<ZipArchiveEntry> entries = zip.Entries.Where(e => !string.IsNullOrEmpty(e.Name)).ToList();
            for (int i = 0; i < entries.Count; i++)
            {
                ZipArchiveEntry entry = entries[i];
                string relative = entry.FullName.Replace('\\', '/');
                string to = Path.GetFullPath(Path.Combine(app, relative.Replace('/', Path.DirectorySeparatorChar)));
                if (!Under(to, app) || string.Equals(to, app, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException(Strings.T("安装包内容异常（路径越界），已停止。"));
                string dir = Path.GetDirectoryName(to);
                if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                entry.ExtractToFile(to, true);
                written.Add(AppFolder + "/" + relative);
                progress?.Invoke((i + 1) / (double)entries.Count);
            }
        }
        progress?.Invoke(1.0);
        return written;
    }

    private static ZipArchive OpenPayload()
    {
        Assembly assembly = Assembly.GetExecutingAssembly();
        Stream stream = assembly.GetManifestResourceStream(PayloadResource);
        if (stream == null)
        {
            foreach (string name in assembly.GetManifestResourceNames())
                if (name.EndsWith(PayloadResource, StringComparison.OrdinalIgnoreCase))
                {
                    stream = assembly.GetManifestResourceStream(name);
                    break;
                }
        }
        return stream == null ? null : new ZipArchive(stream, ZipArchiveMode.Read);
    }

    /// <summary>
    /// The payload's own file list, relative to the install folder (used when the marker's list is missing). The list
    /// comes from the embedded ZIP, never from the player's marker, so only files this build shipped can be named.
    /// </summary>
    private static List<string> PayloadEntryPaths()
    {
        var paths = new List<string>();
        try
        {
            using (ZipArchive zip = OpenPayload())
            {
                if (zip == null) return paths;
                foreach (ZipArchiveEntry entry in zip.Entries)
                {
                    if (string.IsNullOrEmpty(entry.Name)) continue;
                    string relative = entry.FullName.Replace('\\', '/').TrimStart('/');
                    if (relative.Length == 0 || relative.Contains("..", StringComparison.Ordinal)) continue;
                    paths.Add(AppFolder + "/" + relative);
                }
            }
        }
        catch
        {
            paths.Clear();
        }
        return paths;
    }

    private void CopyFonts()
    {
        string from = Path.Combine(Source, "fonts");
        if (!Directory.Exists(from)) return;
        string to = Path.Combine(DataDir, "fonts");
        Directory.CreateDirectory(to);
        foreach (string file in Directory.EnumerateFiles(from))
        {
            string target = Path.Combine(to, Path.GetFileName(file));
            if (!File.Exists(target)) File.Copy(file, target, false);
        }
    }

    // ---------------------------------------------------------------- shortcuts

    private void CreateShortcuts()
    {
        string target = Path.Combine(Destination, LauncherName);
        CreateShortcut(StartMenuShortcut, target);
        if (_shortcut) CreateShortcut(DesktopShortcut, target);
    }

    private void RemoveShortcuts()
    {
        string target = Path.Combine(Destination, LauncherName);
        foreach (string path in new[] { DesktopShortcut, StartMenuShortcut })
        {
            try
            {
                // Only a shortcut this install made: one that points somewhere else is the player's, and stays.
                if (!File.Exists(path)) continue;
                string current = ShortcutTarget(path);
                if (current == null || !SamePath(current, target)) continue;
                File.Delete(path);
            }
            catch
            {
            }
        }
        if (TestRoot == null)
        {
            string folder = Path.GetDirectoryName(StartMenuShortcut);
            try
            {
                if (!string.IsNullOrEmpty(folder) && Directory.Exists(folder) &&
                    !Directory.EnumerateFileSystemEntries(folder).Any())
                    Directory.Delete(folder, false);
            }
            catch
            {
            }
        }
    }

    private string DesktopShortcut => TestRoot != null
        ? Path.Combine(TestRoot, "shortcuts", "Recho-desktop.lnk")
        : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), ShortcutName);

    private string StartMenuShortcut => TestRoot != null
        ? Path.Combine(TestRoot, "shortcuts", "Recho-startmenu.lnk")
        : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Recho", ShortcutName);

    /// <summary>A .lnk through WScript.Shell (COM, part of Windows: no library to ship).</summary>
    private static void CreateShortcut(string path, string target)
    {
        string dir = Path.GetDirectoryName(path);
        if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
        Type shellType = Type.GetTypeFromProgID("WScript.Shell");
        if (shellType == null) throw new InvalidOperationException(Strings.T("系统不支持创建快捷方式（WScript.Shell 不可用）。"));
        object shell = Activator.CreateInstance(shellType);
        object link = null;
        try
        {
            link = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { path });
            Type type = link.GetType();
            type.InvokeMember("TargetPath", BindingFlags.SetProperty, null, link, new object[] { target });
            type.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, link,
                              new object[] { Path.GetDirectoryName(target) ?? "" });
            type.InvokeMember("IconLocation", BindingFlags.SetProperty, null, link, new object[] { target + ",0" });
            type.InvokeMember("Description", BindingFlags.SetProperty, null, link, new object[] { "Recho" });
            type.InvokeMember("Save", BindingFlags.InvokeMethod, null, link, null);
        }
        finally
        {
            if (link != null && Marshal.IsComObject(link)) Marshal.ReleaseComObject(link);
            if (shell != null && Marshal.IsComObject(shell)) Marshal.ReleaseComObject(shell);
        }
    }

    /// <summary>
    /// The program a .lnk points at, or null when it cannot be read. Used only to tell this install's own shortcuts
    /// from the player's, so that uninstalling leaves everything it did not create alone.
    /// </summary>
    private static string ShortcutTarget(string path)
    {
        Type shellType = Type.GetTypeFromProgID("WScript.Shell");
        if (shellType == null) return null;
        object shell = null;
        object link = null;
        try
        {
            shell = Activator.CreateInstance(shellType);
            link = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { path });
            object value = link.GetType().InvokeMember("TargetPath", BindingFlags.GetProperty, null, link, null);
            string target = value as string;
            return string.IsNullOrWhiteSpace(target) ? null : target;
        }
        catch
        {
            return null;
        }
        finally
        {
            if (link != null && Marshal.IsComObject(link)) Marshal.ReleaseComObject(link);
            if (shell != null && Marshal.IsComObject(shell)) Marshal.ReleaseComObject(shell);
        }
    }

    /// <summary>Deletes a file and then the folder, once this program has exited (both only when they are empty).</summary>
    private static void ScheduleRemoval(string file, string folder)
    {
        try
        {
            // The paths go through the environment, not the command line: cmd.exe never parses them, so a quote or a
            // percent sign in a player's folder name cannot turn into a second command. /v:on lets it read them late.
            var start = new ProcessStartInfo("cmd.exe")
            {
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden,
            };
            start.Arguments = "/v:on /s /c \"ping -n 4 127.0.0.1 >nul & del /f /q \"!RECHO_REMOVE_FILE!\" & " +
                              "rmdir \"!RECHO_REMOVE_DIR!\"\"";
            start.Environment["RECHO_REMOVE_FILE"] = file;
            start.Environment["RECHO_REMOVE_DIR"] = folder;
            Process.Start(start);
        }
        catch
        {
            // No cmd: the renamed launcher and the folder stay, which is why the marker is deleted last.
        }
    }

    // ---------------------------------------------------------------- marker

    private static bool IsOurs(string folder)
    {
        if (string.IsNullOrEmpty(folder)) return false;
        try
        {
            return File.Exists(Path.Combine(folder, MarkerName));
        }
        catch
        {
            return false;
        }
    }

    private void WriteMarker(string dest, List<string> payload, bool extractedGame, string packagePath)
    {
        var marker = new Dictionary<string, object>
        {
            ["app"] = "Recho",
            ["version"] = Version(),
            ["installed"] = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ", CultureInfo.InvariantCulture),
            ["source"] = _source ?? "",
            ["data"] = DataDir,
            ["payload"] = payload,
            ["extracted"] = extractedGame,
            ["package"] = packagePath ?? "",
        };
        string json = JsonSerializer.Serialize(marker, new JsonSerializerOptions { WriteIndented = true });
        File.WriteAllText(Path.Combine(dest, MarkerName), json, new UTF8Encoding(false));
    }

    /// <summary>
    /// True when this install unpacked the game from a package into &lt;install&gt;/game: those files are the install's
    /// own, so uninstalling removes them too (a source tree or a data folder is never touched).
    /// </summary>
    public bool SelfInstalledGame
    {
        get
        {
            if (!Installed) return false;
            try
            {
                string path = Path.Combine(Destination, MarkerName);
                if (!File.Exists(path)) return false;
                using JsonDocument doc = JsonDocument.Parse(File.ReadAllText(path));
                if (doc.RootElement.ValueKind != JsonValueKind.Object) return false;
                if (!doc.RootElement.TryGetProperty("extracted", out JsonElement extracted) ||
                    extracted.ValueKind != JsonValueKind.True) return false;
                string source = ReadMarkerSource(Destination) ?? "";
                return source.Length > 0 && SamePath(source, Path.Combine(Destination, GameFolder));
            }
            catch
            {
                return false;
            }
        }
    }

    /// <summary>
    /// Rewrites only the marker's source line, leaving the rest of the install record as it was. A marker that cannot
    /// be read or written leaves the file alone: a launcher that starts the game is worth more than a perfect record.
    /// </summary>
    private static void WriteMarkerSource(string folder, string source)
    {
        try
        {
            string path = Path.Combine(folder, MarkerName);
            if (!File.Exists(path)) return;
            var values = new Dictionary<string, object>(StringComparer.Ordinal);
            using (JsonDocument doc = JsonDocument.Parse(File.ReadAllText(path)))
            {
                if (doc.RootElement.ValueKind != JsonValueKind.Object) return;
                foreach (JsonProperty property in doc.RootElement.EnumerateObject())
                {
                    if (property.NameEquals("source")) continue;
                    values[property.Name] = property.Value.Clone();
                }
            }
            values["source"] = source ?? "";
            string json = JsonSerializer.Serialize(values, new JsonSerializerOptions { WriteIndented = true });
            string temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            File.WriteAllText(temp, json, new UTF8Encoding(false));
            File.Move(temp, path, true);
        }
        catch
        {
        }
    }

    private static string Version()
    {
        try
        {
            Assembly assembly = Assembly.GetExecutingAssembly();
            string informational = assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion;
            if (!string.IsNullOrEmpty(informational)) return informational;
            return assembly.GetName().Version?.ToString(3) ?? "0.0.0";
        }
        catch
        {
            return "0.0.0";
        }
    }

    private static string ReadMarkerSource(string folder)
    {
        try
        {
            string path = Path.Combine(folder, MarkerName);
            if (!File.Exists(path)) return null;
            using (JsonDocument doc = JsonDocument.Parse(File.ReadAllText(path)))
            {
                if (doc.RootElement.TryGetProperty("source", out JsonElement value))
                {
                    string text = value.GetString();
                    return string.IsNullOrWhiteSpace(text) ? null : text;
                }
            }
        }
        catch
        {
        }
        return null;
    }

    // ---------------------------------------------------------------- checks

    /// <summary>True for a link (symbolic link or junction): such a path is never written to or deleted through.</summary>
    private static bool IsReparse(string path)
    {
        try
        {
            return (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0;
        }
        catch
        {
            return true;  // a path that cannot be inspected is not one to touch
        }
    }

    /// <summary>
    /// Empty when Recho can be installed into the destination, a short Chinese sentence saying why not otherwise (each
    /// refusal names a folder that would work). What the source is decides the containment rules: a game package is one
    /// file the install only reads, so the folder holding it and the folder above are allowed - only the file itself is
    /// not; the install's own &lt;install&gt;/game is part of the install, so the install folder may be chosen again;
    /// any other source tree is the player's own and is refused on both sides, because Recho's files would land among
    /// the game's, or the game's files would be taken for the install's own (Validate, Play and Uninstall all read the
    /// destination and the source as two separate trees).
    /// </summary>
    private string ValidateDestination(string source)
    {
        string destination = (_destination ?? "").Trim();
        string suggestion = SuggestFolder(source);
        if (destination.Length == 0) return Strings.F("请选择安装位置，例如 {0}。", suggestion);
        if (!Path.IsPathRooted(destination)) return Strings.F("安装位置必须是完整路径，例如 {0}。", suggestion);

        string full;
        try
        {
            full = Path.GetFullPath(destination);
        }
        catch (Exception)
        {
            return Strings.F("安装位置无效，请换一个文件夹，例如 {0}。", suggestion);
        }

        string root = Path.GetPathRoot(full) ?? "";
        if (string.Equals(full.TrimEnd('\\'), root.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase))
            return Strings.F("不能直接安装到磁盘根目录，请选择一个子文件夹，例如 {0}。", suggestion);

        foreach (Environment.SpecialFolder folder in new[]
                 {
                     Environment.SpecialFolder.ProgramFiles, Environment.SpecialFolder.ProgramFilesX86,
                     Environment.SpecialFolder.Windows, Environment.SpecialFolder.System,
                 })
        {
            string special = Environment.GetFolderPath(folder);
            if (special.Length > 0 && Under(full, special))
                return Strings.F("安装不需要管理员权限：请选择用户目录下的文件夹，例如 {0}。", suggestion);
        }

        bool package = SwitchPackage.IsPackageFile(source ?? "");
        if (package)
        {
            // One file, read where it is: the folder it sits in is no more the install's than the folder above it, so
            // choosing the package's own folder (or its parent) is fine and only the files themselves cannot be the
            // install - the launcher would be written over the player's own game file.
            foreach (string file in new[] { source, (_update ?? "").Trim(), (_keys ?? "").Trim() })
            {
                if (!string.IsNullOrEmpty(file) && SamePath(full, file))
                    return Strings.F("安装位置不能是游戏文件本身，请选择一个文件夹，例如 {0}。", suggestion);
            }
        }
        else
        {
            // The game an install unpacked itself into <install>/game is part of that install, so the install folder it
            // belongs to - or a folder inside it - may be chosen again. Any other tree is the player's own: Recho's
            // files must not land among the game's, and the game's must not be taken for the install's own.
            string own = OwnInstallOf(source);
            bool allowed = own != null && Under(full, own);
            if (!allowed)
            {
                if (Under(full, source))
                    return Strings.F("安装位置不能放在游戏目录里，请选择游戏目录之外的文件夹，例如 {0}。", suggestion);
                if (Under(source, full))
                    return Strings.F("安装位置不能是游戏目录的上一级：游戏文件会被算进安装内容。请改用 {0}。", suggestion);
            }
        }

        // <install>/app and <install>/game of an existing install belong to that install; a second one inside them
        // would overwrite its program or be removed by its uninstall.
        if (InstallRootOf(full) != null)
            return Strings.F("安装位置在 Recho 自己的程序或游戏文件夹里，请换一个独立的文件夹，例如 {0}。", suggestion);

        if (File.Exists(full))
            return Strings.F("安装位置已经是一个文件，请选择一个文件夹，例如 {0}。", suggestion);

        if (HasReparseAncestor(full))
            return Strings.F("安装位置的路径里有一个链接（符号链接或联接点），请换一个普通文件夹，例如 {0}。", suggestion);

        if (Directory.Exists(full))
        {
            if (!IsOurs(full))
            {
                bool empty;
                try
                {
                    empty = !Directory.EnumerateFileSystemEntries(full).Any();
                }
                catch (Exception ex)
                {
                    return Strings.F("无法查看安装位置：{0} 请换一个文件夹，例如 {1}。", ex.Message, suggestion);
                }
                // In package mode the folder the player keeps their game file in - and any folder above it - is
                // theirs to install next to: the install only opens the package and writes app/ and game/ beside it,
                // and never deletes what it did not put there.
                bool besidePackage = package &&
                                     (HoldsPackageFolder(full, source) || HoldsPackageFolder(full, (_update ?? "").Trim()));
                if (!empty && !besidePackage)
                    return Strings.F("这个文件夹里已经有其他文件，请选择一个空文件夹或新的文件夹，例如 {0}。", suggestion);

                // Installing writes app/ and game/, so a folder that already holds one of those of its own would have
                // its files overwritten. That is the one thing a non-empty folder cannot offer.
                foreach (string name in new[] { AppFolder, GameFolder })
                {
                    if (Directory.Exists(Path.Combine(full, name)))
                        return Strings.F("这个文件夹里已经有一个 {0} 文件夹，安装会覆盖它，请换一个文件夹，例如 {1}。", name, suggestion);
                }
            }
        }
        return "";
    }

    /// <summary>
    /// The install folder whose own &lt;install&gt;/game is <paramref name="source"/>, or null when the source is any
    /// other tree: the game an install unpacked is part of that install, so its folder may be chosen again.
    /// </summary>
    private static string OwnInstallOf(string source)
    {
        if (string.IsNullOrEmpty(source)) return null;
        try
        {
            string full = Path.GetFullPath(source).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            if (!string.Equals(Path.GetFileName(full), GameFolder, StringComparison.OrdinalIgnoreCase)) return null;
            string parent = Path.GetDirectoryName(full);
            return parent != null && IsOurs(parent) ? parent : null;
        }
        catch
        {
            return null;
        }
    }

    /// <summary>The install folder whose own app/ or game/ folder holds <paramref name="path"/>, or null.</summary>
    private static string InstallRootOf(string path)
    {
        try
        {
            string current = Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            while (!string.IsNullOrEmpty(current))
            {
                string parent = Path.GetDirectoryName(current);
                if (string.IsNullOrEmpty(parent)) break;
                string name = Path.GetFileName(current);
                if ((string.Equals(name, AppFolder, StringComparison.OrdinalIgnoreCase) ||
                     string.Equals(name, GameFolder, StringComparison.OrdinalIgnoreCase)) && IsOurs(parent))
                    return parent;
                current = parent.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            }
        }
        catch
        {
        }
        return null;
    }

    /// <summary>
    /// True when the destination is the folder the game package sits in, or the folder just above it: both hold the
    /// player's own game file, so they count as the install's own and are not refused for being non-empty (the install
    /// only writes app/ and game/ beside the package and never deletes what it did not put there). Any other folder
    /// keeps the non-empty rule.
    /// </summary>
    private static bool HoldsPackageFolder(string folder, string package)
    {
        if (string.IsNullOrEmpty(package)) return false;
        try
        {
            string own = Path.GetDirectoryName(Path.GetFullPath(package).TrimEnd(Path.DirectorySeparatorChar));
            if (string.IsNullOrEmpty(own)) return false;
            if (SamePath(folder, own)) return true;
            string above = Path.GetDirectoryName(own.TrimEnd(Path.DirectorySeparatorChar));
            return !string.IsNullOrEmpty(above) && SamePath(folder, above);
        }
        catch
        {
            return false;
        }
    }

    /// <summary>
    /// A folder to name in a refusal: the user's own programs folder when it is usable, otherwise a folder beside the
    /// source - so the sentence never points at a place the same rule refuses.
    /// </summary>
    private static string SuggestFolder(string source)
    {
        var candidates = new List<string>
        {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Recho"),
        };
        try
        {
            string tree = string.IsNullOrWhiteSpace(source) ? null : Path.GetFullPath(source);
            string parent = tree == null ? null
                : Path.GetDirectoryName(tree.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar));
            if (!string.IsNullOrEmpty(parent))
            {
                candidates.Add(Path.Combine(parent, "Recho"));
                candidates.Add(Path.Combine(parent, "Recho-2"));
            }
        }
        catch
        {
        }

        foreach (string candidate in candidates)
        {
            try
            {
                // Refused by the same rules the destination has: inside the source tree, or the tree inside it.
                if (!Under(candidate, source) && !Under(source, candidate)) return candidate;
            }
            catch
            {
            }
        }
        return candidates[candidates.Count - 1];
    }

    private static bool Under(string path, string parent)
    {
        if (string.IsNullOrEmpty(path) || string.IsNullOrEmpty(parent)) return false;
        string a = Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar);
        string b = Path.GetFullPath(parent).TrimEnd(Path.DirectorySeparatorChar);
        if (a.Equals(b, StringComparison.OrdinalIgnoreCase)) return true;
        return a.StartsWith(b + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
    }

    private static bool HasReparseAncestor(string path)
    {
        try
        {
            string current = Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar);
            while (!string.IsNullOrEmpty(current))
            {
                if (Directory.Exists(current) &&
                    (File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0) return true;
                string parent = Path.GetDirectoryName(current);
                if (string.IsNullOrEmpty(parent) || parent == current) break;
                current = parent;
            }
        }
        catch
        {
            return true;  // an unreadable path is not one to write into
        }
        return false;
    }

    private static bool SamePath(string a, string b)
    {
        try
        {
            return string.Equals(Path.GetFullPath(a), Path.GetFullPath(b), StringComparison.OrdinalIgnoreCase);
        }
        catch
        {
            return false;
        }
    }

    /// <summary>The first 16 hex digits of an NSO0 program's build ID (the same bytes runtime/game_addresses.c reads).</summary>
    private static string ReadBuildId(string path)
    {
        using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
        {
            var head = new byte[0x60];
            int read = 0;
            while (read < head.Length)
            {
                int n = stream.Read(head, read, head.Length - read);
                if (n <= 0) break;
                read += n;
            }
            if (read < head.Length) return null;
            if (head[0] != (byte)'N' || head[1] != (byte)'S' || head[2] != (byte)'O' || head[3] != (byte)'0') return null;
            var builder = new StringBuilder(16);
            for (int i = 0x40; i < 0x48; i++) builder.Append(head[i].ToString("x2", CultureInfo.InvariantCulture));
            return builder.ToString().ToUpperInvariant();
        }
    }

    private static bool TryKey(string line, out string key)
    {
        key = null;
        if (line == null) return false;
        string text = line.Trim();
        if (text.Length == 0 || text[0] == '#' || text[0] == ';') return false;
        int equals = text.IndexOf('=');
        if (equals <= 0) return false;
        key = text.Substring(0, equals).Trim();
        return key.Length > 0;
    }

    private static string ValueOf(string line)
    {
        int equals = line.IndexOf('=');
        return equals < 0 ? "" : line.Substring(equals + 1).Trim();
    }

    private static string SafeLeaf(string path)
    {
        string leaf;
        try
        {
            leaf = Path.GetFileName((path ?? "").TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar));
        }
        catch
        {
            leaf = "";
        }
        if (string.IsNullOrWhiteSpace(leaf)) return "Recho";
        var builder = new StringBuilder(leaf.Length);
        foreach (char c in leaf)
            builder.Append(char.IsLetterOrDigit(c) || c == '-' || c == '_' || c == ' ' ? c : '_');
        return builder.ToString().Trim();
    }

    /// <summary>RECHO_TEST_ROOT: a planner's own folder for the data and the shortcuts (nothing real is touched).</summary>
    private static string TestRoot
    {
        get
        {
            try
            {
                string value = Environment.GetEnvironmentVariable("RECHO_TEST_ROOT");
                if (string.IsNullOrWhiteSpace(value)) return null;
                return Path.IsPathRooted(value) ? Path.GetFullPath(value) : null;
            }
            catch
            {
                return null;
            }
        }
    }

    private static string LocalAppData =>
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
}
