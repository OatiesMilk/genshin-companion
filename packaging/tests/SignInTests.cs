using System;
using System.Collections.Generic;
using System.IO.Pipes;
using System.Linq;
using System.Windows.Forms;
using Microsoft.Web.WebView2.WinForms;

internal static class SignInTests
{
    static void Check(bool result)
    {
        if (!result) throw new Exception("Sign-in assertion failed.");
    }

    [STAThread]
    static int Main(string[] args)
    {
        Check(CompanionSignIn.Trusted("https://www.hoyolab.com/home"));
        Check(CompanionSignIn.Trusted("https://account.hoyoverse.com/"));
        foreach (string host in new [] {
            "http://www.hoyolab.com/", "https://www.hoyolab.com.example.org/",
            "https://example.org@www.hoyolab.com/", "https://www.hoyolab.com:444/",
            "file:///local", "data:text/html,example", "https://localhost/"
        }) Check(!CompanionSignIn.Trusted(host));

        var test = new Dictionary<string, string> {
            {"ltuid_v2", "123456"}, {"ltoken", "legacy-test-value"}, {"unused", "unrelated"}
        };
        Check(CompanionSignIn.SelectSession(test) == null);
        test.Add("ltuid", "654321");
        Check(CompanionSignIn.SelectSession(test) == "ltuid=654321; ltoken=legacy-test-value");
        test.Add("ltoken_v2", "synthetic-test-value");
        Check(CompanionSignIn.SelectSession(test) == "ltuid_v2=123456; ltoken_v2=synthetic-test-value");
        if (args.Length == 0) return 0;

        // Optional smoke test opens the real public page in an empty InPrivate profile.
        using (var pipe = new AnonymousPipeClientStream(PipeDirection.Out, args[0]))
        using (var window = new CompanionSignIn(pipe, args[1]))
        using (var timer = new Timer { Interval = 200 })
        {
            var view = window.Controls.OfType<WebView2>().Single();
            var connect = window.Controls.OfType<Panel>().Single().Controls.OfType<Button>().Single();
            int ticks = 0;
            int result = 3;
            timer.Tick += (sender, e) => {
                if (++ticks > 150) { window.Close(); return; }
                if (!connect.Enabled || view.CoreWebView2 == null) return;
                var core = view.CoreWebView2;
                if (core.DocumentTitle.IndexOf("HoYoLAB", StringComparison.OrdinalIgnoreCase) < 0)
                    return;
                Check(CompanionSignIn.Trusted(core.Source) && core.Profile.IsInPrivateModeEnabled);
                Check(!core.Settings.IsPasswordAutosaveEnabled && !core.Settings.IsWebMessageEnabled);
                Check(!core.Settings.AreHostObjectsAllowed && !core.Settings.IsGeneralAutofillEnabled);
                window.Submit(new Dictionary<string, string>());
                Check(connect.Enabled && window.Visible);
                window.Submit(test);
                result = window.Result;
            };
            timer.Start();
            Application.Run(window);
            return result;
        }
    }
}
