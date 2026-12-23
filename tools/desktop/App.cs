using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using System.Threading;
using System.Windows;
using System.Windows.Threading;

namespace Recho.Desktop
{
    /// <summary>
    /// Entry point. No App.xaml: the application is created here and the window is built in code.
    ///
    /// <c>--install --source &lt;folder|package&gt; [--update &lt;package&gt;] [--keys &lt;prod.keys&gt;] --dest &lt;folder&gt;
    /// [--shortcut 0|1]</c> runs the same setup without a window (progress lines on stdout, exit 0 when installed),
    /// which the setup tests and scripts use. Without <c>--source</c>, a <c>--dest</c> that already holds an install is
    /// upgraded in place: its game files are reused and only the game code is built again.
    /// </summary>
    public static class Program
    {
        [STAThread]
        public static int Main(string[] args)
        {
            // --lang <code> (or RECHO_LANG) picks the front end's language; the rest of the command line is the setup's.
            string forced = "";
            var rest = new List<string>();
            for (int i = 0; i < args.Length; i++)
            {
                if (string.Equals(args[i], "--lang", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
                {
                    forced = args[++i];
                    continue;
                }
                rest.Add(args[i]);
            }
            args = rest.ToArray();

            UiPrefs.Load();
            Strings.Init(forced);

            if (args.Length > 0 && (string.Equals(args[0], "--install", StringComparison.OrdinalIgnoreCase) ||
                                    string.Equals(args[0], "--uninstall", StringComparison.OrdinalIgnoreCase) ||
                                    string.Equals(args[0], "--save", StringComparison.OrdinalIgnoreCase) ||
                                    string.Equals(args[0], "--dlss", StringComparison.OrdinalIgnoreCase)))
            {
                try
                {
                    if (string.Equals(args[0], "--uninstall", StringComparison.OrdinalIgnoreCase)) return RunUninstall();
                    if (string.Equals(args[0], "--save", StringComparison.OrdinalIgnoreCase)) return RunSave(args);
                    if (string.Equals(args[0], "--dlss", StringComparison.OrdinalIgnoreCase)) return RunDlss();
                    return RunInstall(args);
                }
                catch (Exception ex)
                {
                    try
                    {
                        Console.WriteLine("error " + ex.Message);
                    }
                    catch
                    {
                    }
                    return 1;
                }
            }

            var app = new Application
            {
                ShutdownMode = ShutdownMode.OnMainWindowClose,
            };

            // A stray exception in a click handler must not take the launcher down silently.
            app.DispatcherUnhandledException += (s, e) =>
            {
                MessageBox.Show(e.Exception.Message, "Recho", MessageBoxButton.OK, MessageBoxImage.Error);
                e.Handled = true;
            };

            try
            {
                var window = new MainWindow(new Engine());
                app.MainWindow = window;
                window.Show();
                return app.Run();
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "Recho", MessageBoxButton.OK, MessageBoxImage.Error);
                return 1;
            }
        }

        private sealed class ConsoleProgress : IProgress<InstallProgress>
        {
            public void Report(InstallProgress value)
            {
                Console.WriteLine("progress " + value.Percent + " " + value.Detail);
            }
        }

        /// <summary>Runs the installed launcher's uninstall without a window (same rules as the window's button).</summary>
        private static int RunUninstall()
        {
            UseUtf8Console();
            var engine = new Engine();
            if (!engine.Installed)
            {
                Console.WriteLine("error " + Strings.T("只有在已安装的启动器里才能卸载。"));
                return 1;
            }
            engine.Uninstall();
            Console.WriteLine("ok");
            return 0;
        }

        /// <summary>
        /// Writes the launcher's settings into larecomp.ini without a window: <c>--save [--upscaler w]
        /// [--resolution w]</c>. The installed launcher's own marker supplies the game files and the data folder, so
        /// this is the same path the window's 保存设置 takes.
        /// </summary>
        private static int RunSave(string[] args)
        {
            UseUtf8Console();
            var engine = new Engine();
            if (!engine.Installed)
            {
                Console.WriteLine("error " + Strings.T("只有在已安装的启动器里才能保存设置。"));
                return 1;
            }
            for (int i = 1; i < args.Length; i++)
            {
                string flag = args[i];
                if (i + 1 >= args.Length)
                {
                    Console.WriteLine("error " + Strings.F("参数缺少值：{0}", flag));
                    return 2;
                }
                string value = args[++i];
                switch (flag)
                {
                    case "--upscaler":
                        engine.Upscaler = value;
                        break;
                    case "--resolution":
                        engine.Resolution = value;
                        break;
                    case "--fps":
                        if (!int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out int fps))
                        {
                            Console.WriteLine("error " + Strings.F("帧率无效：{0}", value));
                            return 2;
                        }
                        engine.FrameRate = fps;
                        break;
                    case "--dlss-quality":
                        if (!int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out int quality))
                        {
                            Console.WriteLine("error " + Strings.F("DLSS 档位无效：{0}", value));
                            return 2;
                        }
                        engine.DlssQuality = quality;
                        break;
                    default:
                        Console.WriteLine("error " + Strings.F("未知参数：{0}", flag));
                        return 2;
                }
            }

            string error = engine.Validate();
            if (error.Length > 0)
            {
                Console.WriteLine("error " + error);
                return 1;
            }
            engine.Save();
            Console.WriteLine("ok");
            return 0;
        }

        /// <summary>
        /// Fetches NVIDIA's DLSS runtime into the install without a window: <c>--dlss</c>. Same download and checks the
        /// window's button runs.
        /// </summary>
        private static int RunDlss()
        {
            UseUtf8Console();
            var engine = new Engine();
            if (!engine.Installed)
            {
                Console.WriteLine("error " + Strings.T("只有在已安装的启动器里才能下载 DLSS 组件。"));
                return 1;
            }
            var progress = new Progress<DlssProgress>(p =>
            {
                int percent = (int)Math.Round(p.Fraction * 100);
                Console.WriteLine("progress " + percent + " " + p.Detail);
            });
            try
            {
                string version = DlssDownload.FetchAsync(engine.GameExePath, progress, CancellationToken.None)
                    .GetAwaiter().GetResult();
                Console.WriteLine("ok " + version);
                return 0;
            }
            catch (InvalidOperationException ex)
            {
                Console.WriteLine("error " + ex.Message);
                return 1;
            }
        }

        private static void UseUtf8Console()
        {
            try
            {
                Console.OutputEncoding = new UTF8Encoding(false);
            }
            catch
            {
            }
        }

        private static int RunInstall(string[] args)
        {
            UseUtf8Console();

            var engine = new Engine();
            bool sourceGiven = false, upgradeGiven = false;
            for (int i = 1; i < args.Length; i++)
            {
                string flag = args[i];
                if (flag == "--shortcut")
                {
                    string on = i + 1 < args.Length ? args[++i] : "";
                    engine.Shortcut = on != "0" && !string.Equals(on, "false", StringComparison.OrdinalIgnoreCase);
                    continue;
                }
                if (flag == "--upgrade")
                {
                    engine.Upgrade = true;
                    upgradeGiven = true;
                    continue;
                }
                if (i + 1 >= args.Length)
                {
                    Console.WriteLine("error " + Strings.F("参数缺少值：{0}", flag));
                    return 2;
                }
                string value = args[++i];
                switch (flag)
                {
                    case "--source":
                        engine.Source = value;
                        sourceGiven = true;
                        break;
                    case "--update":
                        engine.UpdateSource = value;
                        break;
                    case "--keys":
                        engine.KeysPath = value;
                        break;
                    case "--dest":
                        engine.Destination = value;
                        break;
                    default:
                        Console.WriteLine("error " + Strings.F("未知参数：{0}", flag));
                        return 2;
                }
            }

            // --install --dest <an earlier install> with no --source upgrades it: the game files it already unpacked are
            // reused and only the game code is built again. Without a source the default tree must not stand in: the
            // destination alone decides, and one that holds no install is refused by the upgrade checks.
            if (!upgradeGiven)
            {
                engine.Upgrade = !sourceGiven;
                if (!sourceGiven) engine.Source = "";
            }

            string error = engine.Validate();
            if (error.Length > 0)
            {
                Console.WriteLine("error " + error);
                return 1;
            }
            engine.InstallAsync(new ConsoleProgress()).GetAwaiter().GetResult();            Console.WriteLine("ok");
            return 0;
        }
    }
}
