// Things said and done at once, on this computer: sums, dark or light mode, Wi-Fi and Bluetooth, free space.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using Microsoft.Win32;
using Windows.Devices.Radios;

namespace Lumisk
{
    /// <summary>"what's 15 percent of 2400", "23 times 47", "square root of 144": worked out here, at once.</summary>
    public static class Calc
    {
        const RegexOptions IC = RegexOptions.IgnoreCase;
        static readonly CultureInfo En = CultureInfo.InvariantCulture;

        /// <summary>The spoken answer, or null when this isn't a sum.</summary>
        public static string Answer(string text)
        {
            string t = Regex.Replace((text ?? "").ToLowerInvariant().Trim().TrimEnd('?', '.', '!'), @"^(?:hey lumisk[, ]*)?(?:please |quickly )?(?:(?:what(?:'s| is)|how much is|calculate|work out|compute|tell me|solve)\s+)+", "");
            Match pc = Regex.Match(t, @"^([\d.,]+)\s*(?:%|percent|per cent) of ([\d.,]+)$", IC);
            if (pc.Success)
            {
                double a, b; if (!Num(pc.Groups[1].Value, out a) || !Num(pc.Groups[2].Value, out b)) return null;
                return Say(pc.Groups[1].Value) + " percent of " + Say(pc.Groups[2].Value) + " is " + Show(a * b / 100) + ".";
            }
            string e = Words(t); if (e == null) return null;
            double v; if (!Try(e, out v)) return null;
            return double.IsNaN(v) || double.IsInfinity(v) ? "That can't be worked out." : "That's " + Show(v) + ".";
        }

        /// <summary>The sum in symbols, or null. Needs at least one number and one operation, and nothing else.</summary>
        static string Words(string t)
        {
            string e = " " + t + " ";
            string[][] swap = {
                new[] { @" (?:the )?square root of ", " sqrt " }, new[] { @" (?:to the power of|raised to(?: the power of)?|to the) ", " ^ " },
                new[] { @" squared ", " ^ 2 " }, new[] { @" cubed ", " ^ 3 " }, new[] { @" (?:plus|added to|and) ", " + " }, new[] { @" (?:minus|less|take away) ", " - " },
                new[] { @" (?:times|multiplied by|into|x) ", " * " }, new[] { @" (?:divided by|over|by) ", " / " }, new[] { @" mod(?:ulo)? ", " % " } };
            foreach (string[] s in swap) e = Regex.Replace(e, s[0], s[1], IC);
            e = Regex.Replace(e, @"(?<=\d),(?=\d{3}\b)", "").Trim();
            if (!Regex.IsMatch(e, @"^[\d.\s+\-*/^%()]*(?:sqrt[\d.\s+\-*/^%()]*)*$") || !Regex.IsMatch(e, @"\d")) return null;
            if (!Regex.IsMatch(e, @"[+\-*/^%]|sqrt") || Regex.IsMatch(e, @"^-?\s*[\d.]+$")) return null;
            return e;
        }

        static bool Num(string s, out double v) { return double.TryParse(s.Replace(",", ""), NumberStyles.Float, En, out v); }
        static string Say(string n) { double v; return Num(n, out v) ? Show(v) : n; }

        public static string Show(double v)
        {
            if (Math.Abs(v - Math.Round(v)) < 1e-9 && Math.Abs(v) < 1e15) return Math.Round(v).ToString("#,0", En);
            return Math.Round(v, Math.Abs(v) >= 100 ? 2 : 4).ToString("#,0.####", En);
        }

        // A small parser: + - * / % ^ sqrt and brackets, nothing else is ever run.
        public static bool Try(string e, out double v)
        {
            v = 0; var tokens = Regex.Matches(e, @"\d+(?:\.\d+)?|\.\d+|sqrt|[+\-*/^%()]").Cast<Match>().Select(m => m.Value).ToList();
            if (tokens.Count == 0 || tokens.Count > 60) return false;
            int at = 0;
            try { v = Sum(tokens, ref at); return at == tokens.Count; } catch (FormatException) { return false; } catch (ArgumentOutOfRangeException) { return false; }
        }
        static double Sum(List<string> k, ref int at) { double v = Product(k, ref at); while (at < k.Count && (k[at] == "+" || k[at] == "-")) { string op = k[at++]; double r = Product(k, ref at); v = op == "+" ? v + r : v - r; } return v; }
        static double Product(List<string> k, ref int at)
        {
            double v = Power(k, ref at);
            while (at < k.Count && (k[at] == "*" || k[at] == "/" || k[at] == "%")) { string op = k[at++]; double r = Power(k, ref at); v = op == "*" ? v * r : op == "/" ? v / r : v % r; }
            return v;
        }
        static double Power(List<string> k, ref int at) { double b = Unary(k, ref at); if (at < k.Count && k[at] == "^") { at++; return Math.Pow(b, Power(k, ref at)); } return b; }
        static double Unary(List<string> k, ref int at)
        {
            if (k[at] == "-") { at++; return -Unary(k, ref at); }
            if (k[at] == "+") { at++; return Unary(k, ref at); }
            if (k[at] == "sqrt") { at++; return Math.Sqrt(Unary(k, ref at)); }
            if (k[at] == "(") { at++; double v = Sum(k, ref at); if (at >= k.Count || k[at] != ")") throw new FormatException(); at++; return v; }
            double n; if (!double.TryParse(k[at], NumberStyles.Float, En, out n)) throw new FormatException(); at++; return n;
        }
    }

    public static class Switches
    {
        // ---------------------------------------------------------------- dark or light mode
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint msg, IntPtr wParam, string lParam, uint flags, uint timeout, out IntPtr result);

        /// <summary>Windows and apps in dark (true) or light colours, as in Settings, Personalisation, Colours.</summary>
        public static string Theme(bool dark)
        {
            const string key = @"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize";
            object apps = Registry.GetValue(key, "AppsUseLightTheme", 1);
            if (apps is int && (int)apps == (dark ? 0 : 1)) return dark ? "It's already in dark mode." : "It's already in light mode.";
            Registry.SetValue(key, "AppsUseLightTheme", dark ? 0 : 1, RegistryValueKind.DWord);
            Registry.SetValue(key, "SystemUsesLightTheme", dark ? 0 : 1, RegistryValueKind.DWord);
            IntPtr unused; SendMessageTimeout((IntPtr)0xffff, 0x001A, IntPtr.Zero, "ImmersiveColorSet", 0x0002, 1000, out unused);   // tell open windows
            return dark ? "Dark mode is on." : "Light mode is on.";
        }

        // ---------------------------------------------------------------- Wi-Fi and Bluetooth
        /// <summary>Turns the Wi-Fi or Bluetooth radio on or off. Null when Windows wouldn't let us: then its settings page opens instead.</summary>
        public static string Radio(string kind, bool on)
        {
            string name = kind == "wifi" ? "Wi-Fi" : "Bluetooth";
            try
            {
                if (Eyes.Get(Windows.Devices.Radios.Radio.RequestAccessAsync(), 5000, "Windows didn't answer.") != RadioAccessStatus.Allowed) return null;
                RadioKind want = kind == "wifi" ? RadioKind.WiFi : RadioKind.Bluetooth;
                Windows.Devices.Radios.Radio r = Eyes.Get(Windows.Devices.Radios.Radio.GetRadiosAsync(), 5000, "Windows didn't answer.").FirstOrDefault(x => x.Kind == want);
                if (r == null) return "This computer has no " + name + ".";
                if ((r.State == RadioState.On) == on) return name + " is already " + (on ? "on." : "off.");
                if (Eyes.Get(r.SetStateAsync(on ? RadioState.On : RadioState.Off), 8000, "Windows didn't answer.") != RadioAccessStatus.Allowed) return null;
                return name + " is " + (on ? "on." : "off.");
            }
            catch (Exception) { return null; }
        }

        // ---------------------------------------------------------------- free space
        public static string Space()
        {
            var drives = DriveInfo.GetDrives().Where(d => d.DriveType == DriveType.Fixed && d.IsReady).ToList();
            if (drives.Count == 0) return "I couldn't read the drives.";
            return string.Join(" ", drives.Take(3).Select(d =>
            {
                double free = d.AvailableFreeSpace / 1073741824.0, all = d.TotalSize / 1073741824.0;
                string letter = d.Name.TrimEnd('\\', ':');
                return "Drive " + letter + " has " + Math.Round(free) + " gigabytes free of " + Math.Round(all) + (free / all < 0.1 ? ". That's nearly full." : ".");
            }));
        }
    }
}
