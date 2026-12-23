using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Security.Cryptography.X509Certificates;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace Recho.Desktop;

/// <summary>What a DLSS component fetch is doing: 0..1 and a short Chinese line for the window.</summary>
public sealed record DlssProgress(double Fraction, string Detail);

/// <summary>
/// Fetches NVIDIA's DLSS runtime (nvngx_dlss.dll) into the install's app folder, so a player without a copy beside
/// the game does not have to hunt for one.
///
/// Where it comes from: NVIDIA publishes the runtime inside its DLSS sample, in the github.com/NVIDIA/DLSS release
/// for the SDK version (the release API names the zip; the runtime is one entry in it). That is NVIDIA's own
/// distribution channel for the file, and its license (the NVIDIA RTX SDKs License, shipped in the same zip) allows
/// redistributing the runtime as part of an application - which is why the license text is written next to the DLL.
///
/// The download is checked before it is used: the file must be a PE image with NVIDIA's Authenticode signature, and
/// it is written to a temporary name and moved into place only then, so a truncated or substituted file never
/// becomes the one the game loads. The installer itself still ships no NVIDIA file (package.ps1 without -DlssDll).
/// </summary>
public static class DlssDownload
{
    /// <summary>The runtime's name as NVIDIA ships it (the same name runtime/nvn/vulkan/dlss_ngx.cpp loads).</summary>
    public const string ModuleName = "nvngx_dlss.dll";

    /// <summary>The sample's zip in the DLSS release, and the runtime's entry inside it.</summary>
    private const string AssetName = "ngx_dlss_demo_windows.zip";
    private const string EntrySuffix = "bin/ngx_dlss_demo/nvngx_dlss.dll";

    private const string ReleasesApi = "https://api.github.com/repos/NVIDIA/DLSS/releases/latest";

    /// <summary>Where the runtime goes: beside the game's program, which is where the renderer looks first.</summary>
    public static string TargetPath(string gameExePath) =>
        Path.Combine(Path.GetDirectoryName(gameExePath) ?? "", ModuleName);

    /// <summary>The license text that ships beside the runtime.</summary>
    public static string LicensePath(string gameExePath) =>
        Path.Combine(Path.GetDirectoryName(gameExePath) ?? "", "nvngx_dlss.license.txt");

    /// <summary>True when a runtime is already in place.</summary>
    public static bool Installed(string gameExePath)
    {
        try
        {
            string path = TargetPath(gameExePath);
            return File.Exists(path) && new FileInfo(path).Length > 1 << 20;
        }
        catch
        {
            return false;
        }
    }

    private sealed class Release
    {
        public string Tag = "";
        public string AssetUrl = "";
        public long AssetSize;
    }

    /// <summary>
    /// Downloads and installs the runtime. <paramref name="report"/> gets 0..1 and a Chinese status line; the returned
    /// string is the version that was installed (the release tag).
    /// </summary>
    public static async Task<string> FetchAsync(string gameExePath, IProgress<DlssProgress> report, CancellationToken cancel)
    {
        void Say(double fraction, string detail) => report?.Report(new DlssProgress(Math.Clamp(fraction, 0, 1), detail));

        string folder = Path.GetDirectoryName(gameExePath) ?? "";
        if (folder.Length == 0 || !Directory.Exists(folder))
            throw new InvalidOperationException(Strings.T("找不到游戏程序所在的文件夹，无法放置 DLSS 组件。"));

        using var http = new HttpClient { Timeout = TimeSpan.FromMinutes(10) };
        http.DefaultRequestHeaders.UserAgent.Add(new ProductInfoHeaderValue("Recho", "1.0"));
        http.DefaultRequestHeaders.Accept.Add(new MediaTypeWithQualityHeaderValue("application/vnd.github+json"));

        Say(0, Strings.T("正在查询 DLSS 版本…"));
        Release release = await LatestReleaseAsync(http, cancel);

        Say(0.04, Strings.F("正在下载 DLSS 组件（{0}）…", Mb(release.AssetSize)));
        string temp = Path.Combine(folder, "." + ModuleName + "." + Guid.NewGuid().ToString("N") + ".part");
        string moduleTemp = temp + ".dll";
        string licenseTemp = temp + ".license";
        try
        {
            await DownloadAsync(http, release.AssetUrl, temp, release.AssetSize,
                fraction => Say(0.04 + fraction * 0.90, Strings.F("正在下载 DLSS 组件（{0}）…", Mb(release.AssetSize))), cancel);

            Say(0.92, Strings.T("正在从样例包里取出运行时…"));
            ExtractModule(temp, moduleTemp);

            Say(0.95, Strings.T("正在校验 NVIDIA 签名…"));
            string problem = Verify(moduleTemp);
            if (problem.Length > 0)
                throw new InvalidOperationException(Strings.F("下载的 DLSS 组件未通过校验：{0}。请稍后重试。", problem));

            WriteLicense(licenseTemp, release.Tag);
            string target = TargetPath(gameExePath);
            Say(0.98, Strings.F("正在写入 {0}…", ModuleName));
            File.Move(moduleTemp, target, true);
            try
            {
                File.Move(licenseTemp, LicensePath(gameExePath), true);
            }
            catch
            {
                // The license note is a courtesy copy; the runtime itself is what the game needs.
            }
            Say(1.0, Strings.F("DLSS 组件已就绪（{0}）", release.Tag));
            return release.Tag;
        }
        finally
        {
            TryDelete(temp);
            TryDelete(moduleTemp);
            TryDelete(licenseTemp);
        }
    }

    private static async Task<Release> LatestReleaseAsync(HttpClient http, CancellationToken cancel)
    {
        string json;
        try
        {
            json = await http.GetStringAsync(ReleasesApi, cancel);
        }
        catch (HttpRequestException ex)
        {
            throw new InvalidOperationException(Strings.F("无法访问 NVIDIA 的 DLSS 发布页（网络不通或被拦截）：{0}", ex.Message), ex);
        }
        catch (TaskCanceledException)
        {
            throw new InvalidOperationException(Strings.T("查询 DLSS 版本超时，请稍后重试。"));
        }

        using JsonDocument doc = JsonDocument.Parse(json);
        JsonElement root = doc.RootElement;
        var release = new Release
        {
            Tag = root.TryGetProperty("tag_name", out JsonElement tag) && tag.ValueKind == JsonValueKind.String
                ? tag.GetString() ?? ""
                : "",
        };
        if (!root.TryGetProperty("assets", out JsonElement assets) || assets.ValueKind != JsonValueKind.Array)
            throw new InvalidOperationException(Strings.T("NVIDIA 的发布页里没有可下载的文件。"));
        foreach (JsonElement asset in assets.EnumerateArray())
        {
            string name = asset.TryGetProperty("name", out JsonElement n) && n.ValueKind == JsonValueKind.String
                ? n.GetString() ?? ""
                : "";
            if (!string.Equals(name, AssetName, StringComparison.OrdinalIgnoreCase)) continue;
            release.AssetUrl = asset.TryGetProperty("browser_download_url", out JsonElement url) &&
                               url.ValueKind == JsonValueKind.String
                ? url.GetString() ?? ""
                : "";
            release.AssetSize = asset.TryGetProperty("size", out JsonElement size) &&
                                size.ValueKind == JsonValueKind.Number && size.TryGetInt64(out long bytes)
                ? bytes
                : 0;
        }
        if (release.AssetUrl.Length == 0)
            throw new InvalidOperationException(Strings.F("这个 DLSS 版本里没有 Windows 样例包（{0}），请稍后重试。", AssetName));
        return release;
    }

    private static async Task DownloadAsync(HttpClient http, string url, string path, long expected,
        Action<double> progress, CancellationToken cancel)
    {
        using HttpResponseMessage response = await http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, cancel);
        response.EnsureSuccessStatusCode();
        long total = response.Content.Headers.ContentLength ?? expected;
        await using Stream input = await response.Content.ReadAsStreamAsync(cancel);
        await using var output = new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 20);
        var buffer = new byte[1 << 20];
        long done = 0;
        double last = -1;
        while (true)
        {
            int read = await input.ReadAsync(buffer, cancel);
            if (read <= 0) break;
            await output.WriteAsync(buffer.AsMemory(0, read), cancel);
            done += read;
            if (total > 0)
            {
                double fraction = (double)done / total;
                if (fraction - last >= 0.01)
                {
                    last = fraction;
                    progress(fraction);
                }
            }
        }
        if (expected > 0 && done != expected)
            throw new InvalidOperationException(Strings.F("下载不完整（{0} / {1} 字节）。", done, expected));
    }

    /// <summary>Empty when the file is NVIDIA's signed runtime, a short reason otherwise.</summary>
    private static string Verify(string modulePath)
    {
        long length;
        try
        {
            length = new FileInfo(modulePath).Length;
        }
        catch (Exception)
        {
            return Strings.T("取出的运行时文件读不到");
        }
        if (length < 1 << 20) return Strings.T("文件太小，不像是 DLSS 运行时");

        using (var stream = File.OpenRead(modulePath))
        {
            int first = stream.ReadByte(), second = stream.ReadByte();
            if (first != 'M' || second != 'Z') return Strings.T("不是 Windows 程序文件");
        }

        // NVIDIA's Authenticode signature: the whole point of fetching it from NVIDIA is that this can be checked.
        string signer = Authenticode.SignerOf(modulePath);
        if (signer.Length == 0) return Strings.T("文件没有有效的数字签名");
        if (signer.IndexOf("NVIDIA", StringComparison.OrdinalIgnoreCase) < 0)
            return Strings.F("签名者不是 NVIDIA（{0}）", signer);
        return "";
    }

    /// <summary>Takes the runtime out of the sample's zip, next to the download.</summary>
    private static void ExtractModule(string zipPath, string destination)
    {
        ZipArchiveEntry entry;
        try
        {
            using var zip = ZipFile.OpenRead(zipPath);
            entry = zip.Entries.FirstOrDefault(candidate =>
                candidate.FullName.Replace('\\', '/').EndsWith(EntrySuffix, StringComparison.OrdinalIgnoreCase));
            if (entry == null) throw new InvalidOperationException(Strings.F("下载的样例包里没有 {0}，请稍后重试。", ModuleName));
            using Stream stream = entry.Open();
            using var output = File.Create(destination);
            stream.CopyTo(output);
        }
        catch (InvalidDataException)
        {
            throw new InvalidOperationException(Strings.T("下载的文件不是有效的 zip，请稍后重试。"));
        }
    }

    /// <summary>
    /// The note written beside the runtime: where it came from and under which license. The sample zip carries NVIDIA's
    /// RTX SDKs license as a .docx, which is not something to drop into a game folder, so the note names it and the
    /// release instead.
    /// </summary>
    private static void WriteLicense(string destination, string version)
    {
        string text =
            "nvngx_dlss.dll - NVIDIA DLSS Super Resolution runtime\r\n" +
            "\r\n" +
            "Downloaded by Recho from NVIDIA's own release:\r\n" +
            "  https://github.com/NVIDIA/DLSS/releases/tag/" + (version.Length > 0 ? version : "latest") + "\r\n" +
            "  (the DLSS sample for Windows, bin/ngx_dlss_demo/nvngx_dlss.dll)\r\n" +
            "\r\n" +
            "The file is NVIDIA's, unmodified, and its Authenticode signature was checked before it was written here.\r\n" +
            "It is used under the NVIDIA RTX SDKs License, which the release also carries (the sample's\r\n" +
            "\"DLSS Donut and Sample Source_Pre-Release License\" document); redistributing it as part of an application\r\n" +
            "is what that license allows. Recho ships no NVIDIA file itself.\r\n" +
            "\r\n" +
            "Delete this file and nvngx_dlss.dll to remove the runtime; the game then falls back to FSR 1.\r\n";
        File.WriteAllText(destination, text, new System.Text.UTF8Encoding(false));
    }

    private static void TryDelete(string path)
    {
        try
        {
            if (File.Exists(path)) File.Delete(path);
        }
        catch
        {
        }
    }

    private static string Mb(long bytes) => bytes <= 0 ? Strings.T("未知大小") : (bytes / 1048576.0).ToString("0") + " MB";
}
