using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;

namespace Recho.Desktop
{
    public partial class MainWindow : Window
    {
        private readonly Engine _engine;
        private bool _loading;
        private bool _busy;
        // True once the player picks game files themselves: an earlier install in the destination is then not reused.
        private bool _sourceChosen;

        public MainWindow(Engine engine)
        {
            _engine = engine ?? throw new ArgumentNullException(nameof(engine));
            InitializeComponent();

            Loaded += MainWindow_Loaded;
            SizeChanged += (s, e) => AdaptColumns();
            StateChanged += (s, e) => MaxButton.ToolTip = WindowState == WindowState.Maximized ? Strings.T("还原") : Strings.T("最大化");
        }

        /// <summary>The panel keeps its comfortable width until the window is too narrow for the art.</summary>
        private void AdaptColumns()
        {
            double w = ActualWidth;
            if (w <= 0) return;

            double want = Math.Clamp(w * 0.46, 392, 452);
            if (PanelColumn.Width.Value != want) PanelColumn.Width = new GridLength(want);
        }

        // ---- settings lists ---------------------------------------------------------------

        /// <summary>
        /// The language row's entries: each language in its own language only ("简体中文", "English", "日本語"), the
        /// usual way a language picker reads. None of these names is translated, so a player can always find theirs.
        /// </summary>
        private static (string Value, string Label)[] LanguageOptions()
        {
            var options = new (string, string)[Strings.Codes.Length];
            for (int i = 0; i < Strings.Codes.Length; i++)
                options[i] = (Strings.Codes[i], Strings.Names[i]);
            return options;
        }

        private static readonly (string Value, string Label)[] UpscalerOptions =
        {
            ("fsr1", "FSR 1"),
            ("dlss", "DLSS"),
            ("bilinear", Strings.T("双线性")),
            ("native", Strings.T("原生")),
        };

        private static readonly (string Value, string Label)[] ResolutionOptions =
        {
            ("match", Strings.T("匹配显示器")),
            ("720p", "1280×720"),
            ("1080p", "1920×1080"),
            ("1440p", "2560×1440"),
            ("1620p", "2880×1620"),
            ("1800p", "3200×1800"),
            ("2160p", "3840×2160"),
        };

        private static readonly (string Value, string Label)[] FrameRateOptions =
        {
            ("30", "30"),
            ("45", "45"),
            ("60", "60"),
            ("90", "90"),
            ("120", "120"),
            ("0", Strings.T("不限")),
        };

        private static readonly (string Value, string Label)[] DlssQualityOptions =
        {
            ("0", Strings.T("自动")),
            ("1", "DLAA"),
            ("2", Strings.T("质量")),
            ("3", Strings.T("均衡")),
            ("4", Strings.T("性能")),
            ("5", Strings.T("极致性能")),
        };

        // ---- startup ----------------------------------------------------------------------

        private void MainWindow_Loaded(object sender, RoutedEventArgs e)
        {
            FitToScreen();
            ShowBrandIcon();

            // The language row: every language in its own script, the current one selected.
            _loading = true;
            try
            {
                foreach ((string value, string label) in LanguageOptions())
                    LanguageCombo.Items.Add(new ComboBoxItem { Content = label, Tag = value });
                Select(LanguageCombo, Strings.Current);
            }
            finally
            {
                _loading = false;
            }

            foreach ((string value, string label) in UpscalerOptions)
                UpscalerCombo.Items.Add(new ComboBoxItem { Content = label, Tag = value });
            foreach ((string value, string label) in ResolutionOptions)
                ResolutionCombo.Items.Add(new ComboBoxItem { Content = label, Tag = value });
            foreach ((string value, string label) in FrameRateOptions)
                FrameRateCombo.Items.Add(new ComboBoxItem { Content = label, Tag = value });
            foreach ((string value, string label) in DlssQualityOptions)
                DlssQualityCombo.Items.Add(new ComboBoxItem { Content = label, Tag = value });

            try
            {
                SourceBox.Text = _engine.Source ?? "";
                UpdateBox.Text = _engine.UpdateSource ?? "";
                KeysBox.Text = _engine.KeysPath ?? "";
                DestBox.Text = _engine.Destination ?? "";
                ShortcutCheck.IsChecked = _engine.Shortcut;

                LoadSettings();
                DataDirText.Text = _engine.DataDir ?? "";

                if (_engine.Installed)
                    ShowInstalled();
                else
                    ShowSetup();

                UpdateUpgradeState();
                ValidateSetup();
            }
            catch (Exception ex)
            {
                Report(ex);
            }
        }

        private void FitToScreen()
        {
            Rect area = SystemParameters.WorkArea;
            MaxWidth = area.Width;
            MaxHeight = area.Height;

            if (Width > area.Width) Width = Math.Max(MinWidth, area.Width - 24);
            if (Height > area.Height) Height = Math.Max(MinHeight, area.Height - 24);

            // The panel is fixed width; below its minimum the art gives way instead.
            if (Width < 980) Width = Math.Min(980, Math.Max(MinWidth, area.Width - 24));
            if (Height < 640) Height = Math.Min(640, Math.Max(MinHeight, area.Height - 24));
        }

        // ---- brand mark -------------------------------------------------------------------

        [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
        private static extern uint ExtractIconEx(string file, int index, IntPtr[] large, IntPtr[] small, uint count);

        [DllImport("user32.dll")]
        private static extern bool DestroyIcon(IntPtr icon);

        /// <summary>
        /// The mark at the left of the title bar is the program's own icon (the one Windows shows in the taskbar),
        /// clipped to a rounded square. If the icon cannot be read, the drawn diamond in the XAML stays.
        /// </summary>
        private void ShowBrandIcon()
        {
            IntPtr[] large = new IntPtr[1];
            IntPtr[] small = new IntPtr[1];
            try
            {
                string exe = Environment.ProcessPath;
                if (string.IsNullOrEmpty(exe)) return;
                if (ExtractIconEx(exe, 0, large, small, 1) == 0) return;

                IntPtr handle = large[0] != IntPtr.Zero ? large[0] : small[0];
                if (handle == IntPtr.Zero) return;

                BitmapSource source = Imaging.CreateBitmapSourceFromHIcon(handle, Int32Rect.Empty,
                    BitmapSizeOptions.FromWidthAndHeight(28, 28));
                source.Freeze();

                BrandIcon.Background = new ImageBrush(source) { Stretch = Stretch.UniformToFill };
                BrandIcon.Visibility = Visibility.Visible;
                BrandMark.Visibility = Visibility.Collapsed;
            }
            catch
            {
                // No readable icon: the diamond is the fallback.
            }
            finally
            {
                foreach (IntPtr handle in large)
                    if (handle != IntPtr.Zero) DestroyIcon(handle);
                foreach (IntPtr handle in small)
                    if (handle != IntPtr.Zero) DestroyIcon(handle);
            }
        }

        private void ShowSetup()
        {
            SetupView.Visibility = Visibility.Visible;
            InstalledView.Visibility = Visibility.Collapsed;
        }

        private void ShowInstalled()
        {
            SetupView.Visibility = Visibility.Collapsed;
            InstalledView.Visibility = Visibility.Visible;

            DlssNote.Visibility = _engine.DlssAvailable ? Visibility.Collapsed : Visibility.Visible;
            UpdateDlssPanel();
            UpdateSettingEnables();
        }

        // ---- settings binding -------------------------------------------------------------

        private void LoadSettings()
        {
            _loading = true;
            try
            {
                    Select(UpscalerCombo, _engine.Upscaler);
                Select(ResolutionCombo, _engine.Resolution);
                Select(FrameRateCombo, _engine.FrameRate.ToString());
                Select(DlssQualityCombo, _engine.DlssQuality.ToString());
            }
            finally
            {
                _loading = false;
            }
        }

        private static void Select(ComboBox box, string value)
        {
            foreach (object item in box.Items)
            {
                if (item is ComboBoxItem row && string.Equals(row.Tag as string, value, StringComparison.Ordinal))
                {
                    box.SelectedItem = row;
                    return;
                }
            }
            if (box.Items.Count > 0) box.SelectedIndex = 0;
        }

        private static string ValueOf(ComboBox box) =>
            (box.SelectedItem as ComboBoxItem)?.Tag as string ?? "";

        private void UpdateSettingEnables()
        {
            // Nothing is saved or launched while the game is running.
            bool on = !_busy;
            SaveButton.IsEnabled = on;
            PlayButton.IsEnabled = on;
            UpscalerCombo.IsEnabled = on;
            ResolutionCombo.IsEnabled = on;
            FrameRateCombo.IsEnabled = on;
            DlssQualityCombo.IsEnabled = on;
        }

        private void Setting_Changed(object sender, SelectionChangedEventArgs e)
        {
            if (_loading) return;
            SavedText.Visibility = Visibility.Collapsed;

            // DLSS with no support is still writable; the renderer falls back on its own.
            if (ReferenceEquals(sender, UpscalerCombo))
                DlssNote.Visibility = _engine.DlssAvailable ? Visibility.Collapsed : Visibility.Visible;
        }

        /// <summary>
        /// The player picked another language for the window: it is saved and the window is built again in it, since
        /// the XAML reads its text while it loads. The install's own state is untouched.
        /// </summary>
        private void Language_Changed(object sender, SelectionChangedEventArgs e)
        {
            if (_loading) return;
            string code = ValueOf(LanguageCombo);
            if (code.Length == 0 || string.Equals(code, Strings.Current, StringComparison.Ordinal)) return;
            if (_busy)
            {
                // An install, a download or a running game belongs to this window: the row goes back.
                _loading = true;
                try
                {
                    Select(LanguageCombo, Strings.Current);
                }
                finally
                {
                    _loading = false;
                }
                return;
            }

            UiPrefs.Save(code);
            Strings.Use(code);
            // The same choice for the game's own text and its in-game menu. The game's Language row may still change
            // it later; this writes the line once and never touches it again.
            if (_engine.Installed)
            {
                try
                {
                    _engine.SetGameLanguage(Strings.GameCodes[Strings.IndexOf(code)]);
                }
                catch (Exception ex)
                {
                    Report(ex);
                }
            }

            var again = new MainWindow(_engine);
            Application.Current.MainWindow = again;
            again.Show();
            Close();
        }

        // ---- setup actions ----------------------------------------------------------------

        private void BrowseSource_Click(object sender, RoutedEventArgs e)
        {
            string picked = PickFolder(Strings.T("选择游戏文件目录"), SourceBox.Text);
            if (picked != null)
            {
                SourceBox.Text = picked;
                _engine.Source = picked;
                _sourceChosen = true;
                UpdateUpgradeState();
                ClearValidation(SetupValidation);
                ValidateSetup();
            }
        }

        private void BrowsePackage_Click(object sender, RoutedEventArgs e)
        {
            string picked = PickFile(Strings.T("选择游戏文件（本体 NSP / XCI / NSZ）"), SourceBox.Text, PackageFilter);
            if (picked != null)
            {
                SourceBox.Text = picked;
                _engine.Source = picked;
                _sourceChosen = true;
                UpdateUpgradeState();
                ClearValidation(SetupValidation);
                ValidateSetup();
            }
        }

        private void BrowseUpdate_Click(object sender, RoutedEventArgs e)
        {
            string picked = PickFile(Strings.T("选择 1.1.0 更新包（NSP / NSZ）"), UpdateBox.Text, PackageFilter);
            if (picked != null)
            {
                UpdateBox.Text = picked;
                _engine.UpdateSource = picked;
                ClearValidation(SetupValidation);
                ValidateSetup();
            }
        }

        private void BrowseKeys_Click(object sender, RoutedEventArgs e)
        {
            string picked = PickFile(Strings.T("选择密钥文件（prod.keys）"), KeysBox.Text,
                                     Strings.T("密钥文件 (*.keys;*.dat;*.txt)|*.keys;*.dat;*.txt|所有文件 (*.*)|*.*"));
            if (picked != null)
            {
                KeysBox.Text = picked;
                _engine.KeysPath = picked;
                ClearValidation(SetupValidation);
                ValidateSetup();
            }
        }

        private void BrowseDestination_Click(object sender, RoutedEventArgs e)
        {
            string picked = PickFolder(Strings.T("选择安装位置"), DestBox.Text);
            if (picked != null)
            {
                DestBox.Text = picked;
                _engine.Destination = picked;
                UpdateUpgradeState();
                ClearValidation(SetupValidation);
                ValidateSetup();
            }
        }

        private static readonly string PackageFilter =
            Strings.T("Switch 游戏文件 (*.nsp;*.xci;*.nsz;*.xcz)|*.nsp;*.xci;*.nsz;*.xcz|所有文件 (*.*)|*.*");

        /// <summary>The update package and keys rows belong to a game package file; a folder is installed as it is.</summary>
        private void UpdateModeVisibility()
        {
            bool package = SwitchPackage.IsPackageFile(SourceBox.Text ?? "");
            PackagePanel.Visibility = package ? Visibility.Visible : Visibility.Collapsed;
        }

        /// <summary>
        /// An install folder that already holds Recho is an upgrade: its game files are reused and only the game code is
        /// built again, so the game file rows go away and the button says so. Choosing game files by hand cancels that:
        /// the player asked for those files, so they are installed as usual.
        /// </summary>
        private void UpdateUpgradeState()
        {
            _engine.Destination = DestBox.Text ?? "";
            _engine.Upgrade = !_sourceChosen && _engine.UpgradeAvailable;
            bool upgrade = _engine.Upgrade;

            SourcePanel.Visibility = upgrade ? Visibility.Collapsed : Visibility.Visible;
            if (upgrade) PackagePanel.Visibility = Visibility.Collapsed;
            else UpdateModeVisibility();

            InstallLabel.Text = upgrade ? Strings.T("开始升级") : Strings.T("开始安装");
            UpgradeNote.Visibility = upgrade ? Visibility.Visible : Visibility.Collapsed;
            if (upgrade)
            {
                string from = _engine.InstalledVersion;
                int plus = from.IndexOf('+');
                if (plus > 0) from = from.Substring(0, plus);
                string to = Engine.ThisVersion;
                int plusTo = to.IndexOf('+');
                if (plusTo > 0) to = to.Substring(0, plusTo);
                UpgradeTitle.Text = from.Length > 0
                    ? Strings.F("检测到已有安装 {0} → 升级到 {1}", from, to)
                    : Strings.F("检测到已有安装 → 升级到 {0}", to);
                UpgradeBody.Text = Strings.T("复用安装目录里已解包的游戏文件，只重新编译游戏代码。存档与设置不受影响。");
            }
        }

        private string PickFolder(string title, string start)
        {
            string folder = NativeFolder(start);
            var dialog = new OpenFolderDialog { Title = title, Multiselect = false };
            if (folder.Length > 0) dialog.InitialDirectory = folder;

            try
            {
                return dialog.ShowDialog(this) == true ? dialog.FolderName : null;
            }
            catch (ArgumentException) when (folder.Length > 0)
            {
                // A start folder the shell will not turn into an item must not cost the click: the dialog opens at its
                // own place instead of the window showing an error and doing nothing.
                dialog.InitialDirectory = "";
                return dialog.ShowDialog(this) == true ? dialog.FolderName : null;
            }
        }

        private string PickFile(string title, string start, string filter)
        {
            var dialog = new OpenFileDialog
            {
                Title = title,
                Filter = filter,
                CheckFileExists = true,
                Multiselect = false,
            };
            string folder = NativeFolder(start);
            if (folder.Length == 0) folder = NativeFolder(Path.GetDirectoryName(start ?? "") ?? "");
            if (folder.Length > 0) dialog.InitialDirectory = folder;

            try
            {
                return dialog.ShowDialog(this) == true ? dialog.FileName : null;
            }
            catch (ArgumentException) when (folder.Length > 0)
            {
                dialog.InitialDirectory = "";
                return dialog.ShowDialog(this) == true ? dialog.FileName : null;
            }
        }

        /// <summary>
        /// A folder in the form the shell's item lookup takes: a full path with backslashes, or "" when there is no such
        /// folder. A path written with forward slashes (the default source is one) makes
        /// SHCreateItemFromParsingName refuse the item, and the dialog reports that refusal as
        /// "Value does not fall within the expected range" without ever opening.
        /// </summary>
        private static string NativeFolder(string path)
        {
            try
            {
                string full = Path.GetFullPath((path ?? "").Trim());
                return Directory.Exists(full) ? full : "";
            }
            catch
            {
                return "";
            }
        }

        private bool ValidateSetup()
        {
            try
            {
                _engine.Source = SourceBox.Text ?? "";
                _engine.UpdateSource = UpdateBox.Text ?? "";
                _engine.KeysPath = KeysBox.Text ?? "";
                _engine.Destination = DestBox.Text ?? "";
                _engine.Upgrade = !_sourceChosen && _engine.UpgradeAvailable;
                _engine.Shortcut = ShortcutCheck.IsChecked == true;

                string error = _engine.Validate();
                if (string.IsNullOrEmpty(error))
                {
                    ClearValidation(SetupValidation);
                    InstallButton.IsEnabled = !_busy;
                    return true;
                }

                SetupValidation.Text = error;
                SetupValidation.Visibility = Visibility.Visible;
                InstallButton.IsEnabled = false;
                return false;
            }
            catch (Exception ex)
            {
                SetupValidation.Text = ex.Message;
                SetupValidation.Visibility = Visibility.Visible;
                InstallButton.IsEnabled = false;
                return false;
            }
        }

        private static void ClearValidation(TextBlock target)
        {
            target.Text = "";
            target.Visibility = Visibility.Collapsed;
        }

        private async void Install_Click(object sender, RoutedEventArgs e)
        {
            if (_busy) return;
            if (!ValidateSetup())
            {
                SetupValidation.Visibility = Visibility.Visible;
                return;
            }

            _busy = true;
            InstallButton.IsEnabled = false;
            InstallButton.Visibility = Visibility.Collapsed;
            ShortcutCheck.IsEnabled = false;
            FinishPanel.Visibility = Visibility.Collapsed;
            ProgressPanel.Visibility = Visibility.Visible;
            InstallBar.Value = 0;
            ProgressText.Text = Strings.T("准备中…");

            var progress = new Progress<InstallProgress>(p =>
            {
                int v = Math.Clamp(p.Percent, 0, 100);
                InstallBar.Value = v;
                string detail = string.IsNullOrWhiteSpace(p.Detail) ? Strings.T("正在安装…") : p.Detail;
                ProgressText.Text = v >= 100 ? detail : $"{detail}  {v}%";
            });

            try
            {
                await _engine.InstallAsync(progress);

                InstallBar.Value = 100;
                ProgressText.Text = Strings.T("安装完成");
                ProgressPanel.Visibility = Visibility.Collapsed;
                FinishPanel.Visibility = Visibility.Visible;
                InstallButton.Visibility = Visibility.Collapsed;
                ShortcutCheck.IsEnabled = false;
                ClearValidation(SetupValidation);
            }
            catch (Exception ex)
            {
                ProgressPanel.Visibility = Visibility.Collapsed;
                InstallBar.Value = 0;
                InstallButton.Visibility = Visibility.Visible;
                SetupValidation.Text = Strings.F("安装失败：{0}", ex.Message);
                SetupValidation.Visibility = Visibility.Visible;
            }
            finally
            {
                _busy = false;
                ShortcutCheck.IsEnabled = true;
                InstallButton.IsEnabled = true;
            }
        }

        private async void DownloadDlss_Click(object sender, RoutedEventArgs e)
        {
            if (_busy) return;
            _busy = true;
            DlssDownloadButton.IsEnabled = false;
            DlssBar.Value = 0;
            DlssBar.Visibility = Visibility.Visible;
            DlssStatusText.Text = Strings.T("正在准备下载…");
            var progress = new Progress<DlssProgress>(p =>
            {
                DlssBar.Value = Math.Clamp(p.Fraction * 100, 0, 100);
                DlssStatusText.Text = string.IsNullOrWhiteSpace(p.Detail) ? Strings.T("正在下载…") : p.Detail;
            });
            try
            {
                string version = await DlssDownload.FetchAsync(_engine.GameExePath, progress, CancellationToken.None);
                DlssStatusText.Text = Strings.F("已安装（{0}）", version);
                UpdateDlssPanel();
            }
            catch (Exception ex)
            {
                DlssStatusText.Text = Strings.F("下载失败：{0}", ex.Message);
            }
            finally
            {
                DlssBar.Visibility = Visibility.Collapsed;
                DlssDownloadButton.IsEnabled = true;
                _busy = false;
                UpdateSettingEnables();
            }
        }

        private void UpdateDlssPanel()
        {
            try
            {
                if (!_engine.Installed)
                {
                    DlssPanel.Visibility = Visibility.Collapsed;
                    return;
                }
                DlssPanel.Visibility = Visibility.Visible;
                if (DlssDownload.Installed(_engine.GameExePath))
                {
                    DlssDownloadButton.Content = Strings.T("重新下载");
                    if (!DlssStatusText.Text.StartsWith(Strings.T("已安装"), StringComparison.Ordinal) &&
                        !DlssStatusText.Text.StartsWith(Strings.T("下载失败"), StringComparison.Ordinal))
                        DlssStatusText.Text = Strings.T("已就绪");
                }
                else
                {
                    DlssDownloadButton.Content = Strings.T("下载");
                    DlssStatusText.Text = Strings.T("未下载：画面缩放选 DLSS 前需要它");
                }
            }
            catch
            {
                DlssPanel.Visibility = Visibility.Collapsed;
            }
        }

        private void OpenLauncher_Click(object sender, RoutedEventArgs e)
        {
            try
            {
                _engine.OpenLauncher();
                Close();
            }
            catch (Exception ex)
            {
                Report(ex);
            }
        }

        // ---- installed actions ------------------------------------------------------------

        private void Save_Click(object sender, RoutedEventArgs e)
        {
            try
            {
                    if (UpscalerCombo.SelectedItem != null) _engine.Upscaler = ValueOf(UpscalerCombo);
                if (ResolutionCombo.SelectedItem != null) _engine.Resolution = ValueOf(ResolutionCombo);
                if (FrameRateCombo.SelectedItem != null) _engine.FrameRate = int.Parse(ValueOf(FrameRateCombo));
                if (DlssQualityCombo.SelectedItem != null) _engine.DlssQuality = int.Parse(ValueOf(DlssQualityCombo));

                string error = _engine.Validate();
                if (!string.IsNullOrEmpty(error))
                {
                    InstalledValidation.Text = error;
                    InstalledValidation.Visibility = Visibility.Visible;
                    return;
                }

                _engine.Save();
                ClearValidation(InstalledValidation);
                SavedText.Visibility = Visibility.Visible;
            }
            catch (Exception ex)
            {
                Report(ex);
            }
        }

        private async void Play_Click(object sender, RoutedEventArgs e)
        {
            if (_busy) return;

            Process process;
            try
            {
                process = _engine.Play();
            }
            catch (Exception ex)
            {
                Report(ex);
                return;
            }

            _busy = true;
            PlayLabel.Text = Strings.T("游戏运行中…");
            UpdateSettingEnables();
            SavedText.Visibility = Visibility.Collapsed;

            try
            {
                await Task.Run(() =>
                {
                    try
                    {
                        process.WaitForExit();
                    }
                    finally
                    {
                        process.Dispose();
                    }
                });
            }
            catch (Exception ex)
            {
                Report(ex);
            }
            finally
            {
                _busy = false;
                PlayLabel.Text = Strings.T("开始游戏");
                UpdateSettingEnables();
                LoadSettings();
            }
        }

        private void OpenData_Click(object sender, RoutedEventArgs e)
        {
            try
            {
                string dir = _engine.DataDir;
                if (string.IsNullOrWhiteSpace(dir) || !Directory.Exists(dir))
                {
                    InstalledValidation.Text = Strings.T("数据目录尚不存在，请先开始一次游戏。");
                    InstalledValidation.Visibility = Visibility.Visible;
                    return;
                }

                Process.Start(new ProcessStartInfo
                {
                    FileName = "explorer.exe",
                    Arguments = "\"" + dir + "\"",
                    UseShellExecute = true,
                });
                ClearValidation(InstalledValidation);
            }
            catch (Exception ex)
            {
                Report(ex);
            }
        }

        private void TogglePathEditor_Click(object sender, RoutedEventArgs e)
        {
            bool opening = PathEditor.Visibility != Visibility.Visible;
            PathEditor.Visibility = opening ? Visibility.Visible : Visibility.Collapsed;
            if (opening)
            {
                InstalledSourceBox.Text = _engine.Source ?? "";
                ClearValidation(InstalledValidation);
                PanelScroll.ScrollToEnd();
            }
        }

        private void BrowseInstalledSource_Click(object sender, RoutedEventArgs e)
        {
            string picked = PickFolder(Strings.T("选择游戏文件目录"), InstalledSourceBox.Text);
            if (picked != null) InstalledSourceBox.Text = picked;
        }

        private void ApplyPath_Click(object sender, RoutedEventArgs e)
        {
            try
            {
                string previous = _engine.Source;
                _engine.Source = InstalledSourceBox.Text ?? "";

                string error = _engine.Validate();
                if (!string.IsNullOrEmpty(error))
                {
                    _engine.Source = previous;
                    InstalledValidation.Text = error;
                    InstalledValidation.Visibility = Visibility.Visible;
                    return;
                }

                _engine.Save();
                PathEditor.Visibility = Visibility.Collapsed;
                ClearValidation(InstalledValidation);
                SavedText.Visibility = Visibility.Visible;
            }
            catch (Exception ex)
            {
                Report(ex);
            }
        }

        private void Uninstall_Click(object sender, RoutedEventArgs e)
        {
            if (_busy)
            {
                MessageBox.Show(this, Strings.T("请先关闭正在运行的游戏。"), Strings.T("卸载"), MessageBoxButton.OK, MessageBoxImage.Information);
                return;
            }

            string message = _engine.SelfInstalledGame
                ? Strings.F("卸载将删除启动器、运行组件、快捷方式，以及安装器解包到安装目录的游戏文件（{0}）。\n存档和设置会保留。\n\n确定要卸载吗？", Path.Combine(_engine.Destination, "game"))
                : Strings.T("卸载将删除启动器、运行组件和快捷方式。\n游戏原文件、存档和设置会保留。\n\n确定要卸载吗？");
            MessageBoxResult answer = MessageBox.Show(this, message,
                Strings.T("卸载 Recho"), MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No);

            if (answer != MessageBoxResult.Yes) return;

            try
            {
                _engine.Uninstall();
                Close();
            }
            catch (Exception ex)
            {
                Report(ex);
            }
        }

        // ---- window chrome ----------------------------------------------------------------

        private void TitleBar_MouseDown(object sender, MouseButtonEventArgs e)
        {
            if (e.ChangedButton != MouseButton.Left) return;

            if (e.ClickCount == 2)
            {
                ToggleMaximize();
                return;
            }

            try
            {
                DragMove();
            }
            catch (InvalidOperationException)
            {
                // The button was released before the drag started; nothing to do.
            }
        }

        private void ToggleMaximize()
        {
            WindowState = WindowState == WindowState.Maximized ? WindowState.Normal : WindowState.Maximized;
        }

        private void MinButton_Click(object sender, RoutedEventArgs e) => WindowState = WindowState.Minimized;

        private void MaxButton_Click(object sender, RoutedEventArgs e) => ToggleMaximize();

        private void CloseButton_Click(object sender, RoutedEventArgs e) => Close();

        // ---- errors -----------------------------------------------------------------------

        private void Report(Exception ex)
        {
            MessageBox.Show(this, Strings.F("操作失败：{0}", ex.Message), "Recho", MessageBoxButton.OK, MessageBoxImage.Error);
        }
    }
}
