using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO.Pipes;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class CompanionSignIn : Form
{
    const string HoYoLabUrl = "https://www.hoyolab.com/";
    readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
    readonly Button connect = new Button { Text = "Connect", Enabled = false, Width = 112, Height = 36 };
    readonly Label status = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };
    readonly AnonymousPipeClientStream session;
    internal int Result = 1;

    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length != 2 || !Console.IsInputRedirected) return 2;
        try
        {
            Application.EnableVisualStyles();
            using (var pipe = new AnonymousPipeClientStream(PipeDirection.Out, args[0]))
            using (var window = new CompanionSignIn(pipe, args[1]))
            {
                Application.Run(window);
                return window.Result;
            }
        }
        catch { return 2; }
    }

    internal CompanionSignIn(AnonymousPipeClientStream pipe, string folder)
    {
        session = pipe;
        Text = "HoYoLAB sign-in | Genshin Companion";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Font = new Font("Segoe UI", 10);
        StartPosition = FormStartPosition.CenterScreen;
        MinimumSize = new Size(700, 510);
        ClientSize = new Size(1040, 740);
        var bar = new Panel { Dock = DockStyle.Top, Height = 66, Padding = new Padding(16, 12, 16, 12),
                              BackColor = Color.FromArgb(25, 29, 39), ForeColor = Color.White };
        status.Text = "Opening a private HoYoLAB window...";
        connect.Dock = DockStyle.Right;
        connect.BackColor = Color.FromArgb(238, 209, 161);
        connect.ForeColor = bar.BackColor;
        connect.FlatStyle = FlatStyle.Flat;
        connect.Click += Connect;
        bar.Controls.Add(status);
        bar.Controls.Add(connect);
        Controls.Add(view);
        Controls.Add(bar);
        view.CreationProperties = new CoreWebView2CreationProperties {
            UserDataFolder = folder, IsInPrivateModeEnabled = true
        };
        Shown += Initialize;
    }

    internal static bool Trusted(string url)
    {
        Uri uri;
        return Uri.TryCreate(url, UriKind.Absolute, out uri) && uri.Scheme == "https"
            && uri.IsDefaultPort && uri.UserInfo == ""
            && (uri.Host == "www.hoyolab.com" || uri.Host == "hoyolab.com"
                || uri.Host == "account.hoyoverse.com" || uri.Host == "account.hoyolab.com");
    }

    async void Initialize(object sender, EventArgs args)
    {
        try
        {
            WatchParent();
            await view.EnsureCoreWebView2Async();
            if (IsDisposed) return;
            var core = view.CoreWebView2;
            if (!core.Profile.IsInPrivateModeEnabled) throw new InvalidOperationException();
            core.Settings.IsPasswordAutosaveEnabled = false;
            core.Settings.IsGeneralAutofillEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.IsWebMessageEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.NavigationStarting += (s, e) => {
                if (!Trusted(e.Uri)) { e.Cancel = true; Unsupported(); return; }
                connect.Enabled = false;
                status.Text = "Opening " + new Uri(e.Uri).Host + "...";
            };
            core.NavigationCompleted += (s, e) => {
                if (!e.IsSuccess || !Trusted(core.Source)) {
                    if (e.WebErrorStatus != CoreWebView2WebErrorStatus.OperationCanceled)
                        status.Text = "Page unavailable. Close this window and try again or use Firefox.";
                    return;
                }
                connect.Enabled = true;
                status.Text = new Uri(core.Source).Host + "   |   Log in, then select Connect to use this session in Companion.";
            };
            core.NewWindowRequested += (s, e) => { e.Handled = true; Unsupported(); };
            core.PermissionRequested += (s, e) => e.State = CoreWebView2PermissionState.Deny;
            core.DownloadStarting += (s, e) => e.Cancel = true;
            core.ProcessFailed += (s, e) => {
                if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited)
                    Fail();
            };
            core.Navigate(HoYoLabUrl);
        }
        catch { Fail(); }
    }

    async void WatchParent()
    {
        try { await Task.Run(() => Console.OpenStandardInput().ReadByte()); }
        catch { }
        if (!IsDisposed) Close();
    }

    void Unsupported()
    {
        status.Text = "External sign-in windows are blocked. Use your HoYoverse email or try Firefox.";
    }

    void Fail()
    {
        if (IsDisposed) return;
        Result = 2;
        Close();
    }

    internal static string SelectSession(Dictionary<string, string> values)
    {
        if (values.ContainsKey("ltuid_v2") && values.ContainsKey("ltoken_v2"))
            return "ltuid_v2=" + values["ltuid_v2"] + "; ltoken_v2=" + values["ltoken_v2"]
                + (values.ContainsKey("ltmid_v2") ? "; ltmid_v2=" + values["ltmid_v2"] : "");
        if (values.ContainsKey("ltuid") && values.ContainsKey("ltoken"))
            return "ltuid=" + values["ltuid"] + "; ltoken=" + values["ltoken"];
        return null;
    }

    async void Connect(object sender, EventArgs args)
    {
        connect.Enabled = false;
        try
        {
            var core = view.CoreWebView2;
            if (!Trusted(core.Source)) return;
            var values = new Dictionary<string, string>();
            foreach (var item in await core.CookieManager.GetCookiesAsync(HoYoLabUrl))
            {
                if (item.Domain.TrimStart('.') != "hoyolab.com" && item.Domain != "www.hoyolab.com")
                    continue;
                if (String.IsNullOrWhiteSpace(item.Value) || item.Value.IndexOfAny(new [] {';', '\r', '\n'}) >= 0)
                    continue;
                if (!values.ContainsKey(item.Name)) values.Add(item.Name, item.Value);
            }
            if (IsDisposed || !Trusted(core.Source)) return;
            Submit(values);
        }
        catch { Fail(); }
    }

    internal void Submit(Dictionary<string, string> values)
    {
        string header = SelectSession(values);
        if (header == null) {
            status.Text = "Sign in on HoYoLAB first, then select Connect again. Close this window to cancel.";
            connect.Enabled = true;
            return;
        }
        byte[] bytes = Encoding.UTF8.GetBytes(header);
        if (bytes.Length > 4096) throw new InvalidOperationException();
        session.Write(bytes, 0, bytes.Length);
        Result = 0;
        Close();
    }
}
