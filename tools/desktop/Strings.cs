namespace Recho.Desktop;

using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text.Json;
using System.Windows.Markup;

/// <summary>
/// The front end's text in the player's language. The source text is Simplified Chinese: every player-facing literal
/// goes through <see cref="T"/> or <see cref="F"/>, and <c>tools/desktop_strings.py check</c> reports the keys each
/// table (tools/desktop/lang/&lt;code&gt;.json, embedded in this program) still lacks. A key with no translation
/// shows in Chinese.
///
/// The language is chosen before the window is built (the XAML reads it while it loads): <c>--lang</c> or
/// <c>RECHO_LANG</c> first, then the player's own choice (UiPrefs), then the system's UI language, then English.
/// </summary>
public static class Strings
{
    /// <summary>The language the literals are written in; it needs no table.</summary>
    public const string Source = "zh-Hans";

    /// <summary>The languages the front end has text for, in the order the language row lists them.</summary>
    public static readonly string[] Codes =
    {
        "zh-Hans", "zh-Hant", "en", "ja", "ko", "es", "fr", "de", "pt-BR", "ru",
    };

    /// <summary>Each language in its own language, as the language row shows it.</summary>
    public static readonly string[] Names =
    {
        "简体中文", "繁體中文", "English", "日本語", "한국어", "Español", "Français", "Deutsch",
        "Português (Brasil)", "Русский",
    };

    /// <summary>
    /// The same languages as the game itself knows them (runtime/settings.c, g_language_codes): what larecomp.ini's
    /// <c>language</c> line holds, which is the language of the game's text and of its in-game menu.
    /// </summary>
    public static readonly string[] GameCodes =
    {
        "zh-Hans", "zh-Hant", "en-US", "ja", "ko", "es", "fr", "de", "pt-BR", "ru",
    };

    private static readonly Dictionary<string, string> Table = new Dictionary<string, string>(StringComparer.Ordinal);
    private static readonly Dictionary<string, string> Tables = new Dictionary<string, string>(StringComparer.Ordinal);

    /// <summary>The language in use: one of <see cref="Codes"/>.</summary>
    public static string Current { get; private set; } = Source;

    /// <summary>
    /// Chooses the language: <paramref name="forced"/> (the command line's --lang) or RECHO_LANG, else the player's
    /// saved choice, else the system's UI language, else English. An unknown code falls back to English.
    /// </summary>
    public static void Init(string forced)
    {
        string code = Normalize(forced);
        if (code.Length == 0) code = Normalize(Environment.GetEnvironmentVariable("RECHO_LANG"));
        if (code.Length == 0) code = Normalize(UiPrefs.Language);
        if (code.Length == 0) code = Detect();
        Use(code);
    }

    /// <summary>Switches to <paramref name="code"/> (one of <see cref="Codes"/>, or something <see cref="Normalize"/>
    /// understands) and loads its table.</summary>
    public static void Use(string code)
    {
        string normalized = Normalize(code);
        Current = normalized.Length > 0 ? normalized : "en";
        Table.Clear();
        if (Current == Source) return;
        if (!Tables.TryGetValue(Current, out string json))
        {
            json = ReadTable(Current) ?? "{}";
            Tables[Current] = json;
        }
        try
        {
            using JsonDocument doc = JsonDocument.Parse(json);
            if (doc.RootElement.ValueKind == JsonValueKind.Object)
                foreach (JsonProperty property in doc.RootElement.EnumerateObject())
                    if (property.Value.ValueKind == JsonValueKind.String)
                        Table[property.Name] = property.Value.GetString() ?? "";
        }
        catch (JsonException)
        {
            // A table that does not parse leaves the Chinese source text in place.
        }
    }

    /// <summary>The source text in the current language (the source text itself when there is no translation).</summary>
    public static string T(string key)
    {
        if (string.IsNullOrEmpty(key) || Current == Source) return key;
        return Table.TryGetValue(key, out string text) && text.Length > 0 ? text : key;
    }

    /// <summary>
    /// A source sentence with its parts filled in: <c>F("游戏版本不符：需要 1.1.0（{0}），这里是 {1}。", a, b)</c>. The
    /// placeholders are <c>{0}</c>, <c>{1}</c>, ... in the source text; a translation may put them in any order.
    /// </summary>
    public static string F(string key, params object[] args)
    {
        string text = T(key);
        if (args == null || args.Length == 0) return text;
        try
        {
            return string.Format(CultureInfo.CurrentCulture, text, args);
        }
        catch (FormatException)
        {
            // A translation with a broken placeholder shows the source sentence rather than taking the window down.
            return string.Format(CultureInfo.CurrentCulture, key, args);
        }
    }

    /// <summary>The index of a language in <see cref="Codes"/>, or -1.</summary>
    public static int IndexOf(string code)
    {
        string normalized = Normalize(code);
        for (int i = 0; i < Codes.Length; i++)
            if (string.Equals(Codes[i], normalized, StringComparison.Ordinal)) return i;
        return -1;
    }

    /// <summary>
    /// Anything that names one of the languages -> its code, or "". Besides the codes themselves: the game's own
    /// codes ("en-US"), Windows and Unix locale names ("zh-CN", "zh_TW", "pt", "en-GB").
    /// </summary>
    public static string Normalize(string code)
    {
        if (string.IsNullOrWhiteSpace(code)) return "";
        string text = code.Trim().Replace('_', '-');
        for (int i = 0; i < Codes.Length; i++)
            if (string.Equals(Codes[i], text, StringComparison.OrdinalIgnoreCase)) return Codes[i];
        for (int i = 0; i < GameCodes.Length; i++)
            if (string.Equals(GameCodes[i], text, StringComparison.OrdinalIgnoreCase)) return Codes[i];

        string lower = text.ToLowerInvariant();
        if (lower.StartsWith("zh", StringComparison.Ordinal))
        {
            bool traditional = lower.Contains("hant", StringComparison.Ordinal);
            foreach (string part in lower.Split('-'))
                if (part == "tw" || part == "hk" || part == "mo") traditional = true;
            return traditional ? "zh-Hant" : "zh-Hans";
        }
        if (lower.StartsWith("pt", StringComparison.Ordinal)) return "pt-BR";
        string language = lower.Split('-')[0];
        foreach (string known in Codes)
            if (string.Equals(known, language, StringComparison.OrdinalIgnoreCase)) return known;
        return "";
    }

    /// <summary>The system's UI language as one of <see cref="Codes"/>; English for anything else.</summary>
    public static string Detect()
    {
        try
        {
            string code = Normalize(CultureInfo.CurrentUICulture.Name);
            if (code.Length == 0) code = Normalize(CultureInfo.InstalledUICulture.Name);
            return code.Length > 0 ? code : "en";
        }
        catch
        {
            return "en";
        }
    }

    private static string ReadTable(string code)
    {
        try
        {
            Assembly assembly = Assembly.GetExecutingAssembly();
            string wanted = "lang." + code + ".json";
            Stream stream = assembly.GetManifestResourceStream(wanted);
            if (stream == null)
            {
                foreach (string name in assembly.GetManifestResourceNames())
                    if (name.EndsWith(wanted, StringComparison.OrdinalIgnoreCase))
                    {
                        stream = assembly.GetManifestResourceStream(name);
                        break;
                    }
            }
            if (stream == null) return null;
            using (stream)
            using (var reader = new StreamReader(stream))
                return reader.ReadToEnd();
        }
        catch
        {
            return null;
        }
    }
}

/// <summary>
/// The player's own choice of the window's language: <c>ui.json</c> in the Recho data root, so it survives an
/// install, an upgrade and a new setup. RECHO_TEST_ROOT keeps a test's choice to itself. The game's own text
/// language is not here: it is larecomp.ini's <c>language</c> line, which the in-game menu and the launcher share.
/// </summary>
public static class UiPrefs
{
    private static readonly JsonSerializerOptions Options = new JsonSerializerOptions { WriteIndented = true };

    /// <summary>The window's language as the player chose it ("" when they never chose one).</summary>
    public static string Language { get; private set; } = "";

    private static string Path_ => System.IO.Path.Combine(Root, "ui.json");

    private static string Root
    {
        get
        {
            try
            {
                string test = Environment.GetEnvironmentVariable("RECHO_TEST_ROOT");
                if (!string.IsNullOrWhiteSpace(test) && System.IO.Path.IsPathRooted(test))
                    return System.IO.Path.GetFullPath(test);
            }
            catch
            {
            }
            return System.IO.Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Recho");
        }
    }

    /// <summary>Reads the saved choice (a file that cannot be read leaves it empty).</summary>
    public static void Load()
    {
        try
        {
            if (!File.Exists(Path_)) return;
            using JsonDocument doc = JsonDocument.Parse(File.ReadAllText(Path_));
            if (doc.RootElement.ValueKind != JsonValueKind.Object) return;
            if (doc.RootElement.TryGetProperty("language", out JsonElement language) &&
                language.ValueKind == JsonValueKind.String)
                Language = Strings.Normalize(language.GetString());
        }
        catch
        {
            // A broken file must not keep the window from opening.
        }
    }

    /// <summary>Saves the choice (an empty language means "follow the system").</summary>
    public static void Save(string language)
    {
        Language = Strings.Normalize(language);
        try
        {
            Directory.CreateDirectory(Root);
            string json = JsonSerializer.Serialize(new Dictionary<string, string> { ["language"] = Language }, Options);
            string temp = Path_ + "." + Guid.NewGuid().ToString("N") + ".tmp";
            File.WriteAllText(temp, json);
            File.Move(temp, Path_, true);
        }
        catch
        {
            // The choice lasts for this run even when it cannot be written down.
        }
    }
}

/// <summary>
/// A XAML attribute's text in the player's language: <c>Text="{local:T '开始安装'}"</c>. The language is already
/// chosen when the XAML loads, so the value is plain text; changing the language builds a new window.
/// </summary>
public sealed class TExtension : MarkupExtension
{
    public TExtension(string key)
    {
        Key = key;
    }

    public string Key { get; }

    public override object ProvideValue(IServiceProvider serviceProvider) => Strings.T(Key);
}
