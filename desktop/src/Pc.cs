// What Lumisk does on this computer by itself: open apps, type, press keys, sound, screen, power, and how it's doing.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Management;
using System.Net.NetworkInformation;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Automation;
using System.Windows.Forms;

namespace Lumisk
{
    public class App { public string Name; public string Id; }

    public class Window { public IntPtr Handle; public string Title; public string Process; public int Pid; }

    /// <summary>A problem worth saying out loud, in plain words.</summary>
    public class Problem : Exception { public Problem(string message) : base(message) { } }

    public static class Pc
    {
        // ------------------------------------------------------------------ apps
        static List<App> apps;
        static DateTime appsAt;

        /// <summary>Everything in the Start menu (name and launch id), read once every ten minutes.</summary>
        public static List<App> Apps()
        {
            if (apps != null && DateTime.UtcNow - appsAt < TimeSpan.FromMinutes(10)) return apps;
            var found = new List<App>(); bool whole = false;
            var t = new Thread(() =>
            {
                try
                {
                    dynamic shell = Activator.CreateInstance(System.Type.GetTypeFromProgID("Shell.Application"));
                    foreach (dynamic item in shell.NameSpace("shell:AppsFolder").Items())
                        { var a = new App { Name = (string)item.Name, Id = (string)item.Path }; lock (found) found.Add(a); }
                    whole = true;
                }
                catch (Exception) { /* websites and folders still open */ }
            });
            t.SetApartmentState(ApartmentState.STA); t.IsBackground = true; t.Start(); t.Join(15000);
            // A busy computer (just signed in) can be too slow for the whole list: use what there is, and look again next time.
            lock (found) { if (apps == null || whole || found.Count > apps.Count) apps = found.ToList(); if (whole && apps.Count > 0) appsAt = DateTime.UtcNow; }
            return apps;
        }

        static readonly Dictionary<string, string> Aliases = new Dictionary<string, string> {
            {"cloud","claude"},{"clod","claude"},{"claud","claude"},{"clawed","claude"},{"cloudapp","claude"},{"clods","claude"},{"clot","claude"},
            {"vscode","visualstudiocode"},{"code","visualstudiocode"},{"edge","microsoftedge"},{"chrome","googlechrome"},{"browser","microsoftedge"},
            {"calc","calculator"},{"calculate","calculator"},{"notes","notepad"},{"chatgbt","chatgpt"},{"chargpt","chatgpt"},{"whatsup","whatsapp"},{"watsapp","whatsapp"} };

        static readonly Dictionary<string, string> System32 = new Dictionary<string, string> {
            {"fileexplorer","explorer.exe"},{"explorer","explorer.exe"},{"files","explorer.exe"},{"thispc","explorer.exe"},{"taskmanager","taskmgr.exe"},
            {"settings","ms-settings:"},{"wifisettings","ms-settings:network-wifi"},{"wifi","ms-settings:network-wifi"},{"bluetooth","ms-settings:bluetooth"},{"bluetoothsettings","ms-settings:bluetooth"},
            {"nightlight","ms-settings:nightlight"},{"nightlightsettings","ms-settings:nightlight"},{"batterysaver","ms-settings:batterysaver"},{"batterysettings","ms-settings:batterysaver"},
            {"powersettings","ms-settings:powersleep"},{"notificationsettings","ms-settings:notifications"},{"notifications","ms-settings:notifications"},{"appsettings","ms-settings:appsfeatures"},
            {"installedapps","ms-settings:appsfeatures"},{"storagesettings","ms-settings:storagesense"},{"privacysettings","ms-settings:privacy"},{"touchpadsettings","ms-settings:devices-touchpad"},
            {"mousesettings","ms-settings:mousetouchpad"},{"keyboardsettings","ms-settings:typing"},{"dateandtimesettings","ms-settings:dateandtime"},{"timesettings","ms-settings:dateandtime"},
            {"backgroundsettings","ms-settings:personalization-background"},{"wallpapersettings","ms-settings:personalization-background"},{"themesettings","ms-settings:themes"},
            {"colorsettings","ms-settings:personalization-colors"},{"defaultapps","ms-settings:defaultapps"},{"camerasettings","ms-settings:privacy-webcam"},{"microphonesettings","ms-settings:privacy-microphone"},
            {"printersettings","ms-settings:printers"},{"printers","ms-settings:printers"},{"vpnsettings","ms-settings:network-vpn"},{"hotspot","ms-settings:network-mobilehotspot"},{"mobilehotspot","ms-settings:network-mobilehotspot"},
            {"accountsettings","ms-settings:yourinfo"},{"languagesettings","ms-settings:regionlanguage"},{"focusassist","ms-settings:quiethours"},{"donotdisturb","ms-settings:notifications"},
            {"displaysettings","ms-settings:display"},{"soundsettings","ms-settings:sound"},{"windowsupdate","ms-settings:windowsupdate"},
            {"controlpanel","control.exe"},{"commandprompt","cmd.exe"},{"cmd","cmd.exe"},{"powershell","powershell.exe"},{"terminal","wt.exe"},{"recyclebin","shell:RecycleBinFolder"} };

        static string Folder(string key)
        {
            string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            switch (key.Replace("folder", ""))
            {
                case "documents": case "mydocuments": return Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
                case "downloads": case "mydownloads": return Path.Combine(home, "Downloads");
                case "desktop": return Environment.GetFolderPath(Environment.SpecialFolder.Desktop);
                case "pictures": case "photosfolder": case "mypictures": return Environment.GetFolderPath(Environment.SpecialFolder.MyPictures);
                case "music": return Environment.GetFolderPath(Environment.SpecialFolder.MyMusic);
                case "videos": return Environment.GetFolderPath(Environment.SpecialFolder.MyVideos);
                default: return null;
            }
        }

        /// <summary>The installed app that best fits what was said, or null.</summary>
        public static App FindApp(string said, IEnumerable<App> among = null)
        {
            string key = Commands.Key(said), alias;
            if (Aliases.TryGetValue(key, out alias)) key = alias;
            if (key.Length == 0) return null;
            App best = null; double top = 0;
            foreach (App a in among ?? Apps())
            {
                string name = Commands.Key(a.Name);
                double score = 0;
                if (name == key) score = 100;
                else if (name.EndsWith(key) && Regex.IsMatch(a.Name, @"\b" + Regex.Escape(said.Trim()) + "$", RegexOptions.IgnoreCase)) score = 80;  // "edge" -> Microsoft Edge
                else if (key.Length >= 3 && name.StartsWith(key)) score = 75;
                else if (key.Length >= 4 && Regex.IsMatch(a.Name, @"\b" + Regex.Escape(said.Trim()) + @"\b", RegexOptions.IgnoreCase)) score = 60;
                else if (key.Length >= 5 && Math.Abs(name.Length - key.Length) <= 2 && Distance(name, key) <= (key.Length >= 8 ? 2 : 1)) score = 55;
                if (score == 0) continue;
                if (Regex.IsMatch(a.Name, @"uninstall|help|readme|website|manual", RegexOptions.IgnoreCase)) score -= 50;
                if (a.Id.StartsWith("Chrome._crx") || a.Id.StartsWith("MSEdge._")) score -= 5;  // the real app before a web shortcut of the same name
                score -= a.Name.Length * 0.01;
                if (score > top) { top = score; best = a; }
            }
            return top >= 40 ? best : null;
        }

        public static int Distance(string a, string b)
        {
            var d = new int[a.Length + 1, b.Length + 1];
            for (int i = 0; i <= a.Length; i++) d[i, 0] = i;
            for (int j = 0; j <= b.Length; j++) d[0, j] = j;
            for (int i = 1; i <= a.Length; i++) for (int j = 1; j <= b.Length; j++)
                d[i, j] = Math.Min(Math.Min(d[i - 1, j] + 1, d[i, j - 1] + 1), d[i - 1, j - 1] + (a[i - 1] == b[j - 1] ? 0 : 1));
            return d[a.Length, b.Length];
        }

        static void Shell(string file, string args = "")
        {
            try { Process.Start(new ProcessStartInfo(file, args) { UseShellExecute = true }); }
            catch (Exception) { throw new Problem("Windows wouldn't open that."); }
        }

        public static void OpenUrl(string url)
        {
            if (!Regex.IsMatch(url, "^https?://", RegexOptions.IgnoreCase)) throw new Problem("That isn't a web address.");
            Shell(url);
        }

        /// <summary>A file, folder or Windows address (ms-settings:...) exactly as given.</summary>
        public static void OpenExact(string target) { Shell(target); }

        /// <summary>Open an app, website, folder or Windows tool by name. Returns what was opened, or null if nothing fits.</summary>
        public static string Open(string said)
        {
            string key = Commands.Key(said), special, folder = Folder(key);
            if (folder != null) { Shell("explorer.exe", "\"" + folder + "\""); return Path.GetFileName(folder); }
            if (System32.TryGetValue(key, out special)) { if (special.Contains(":")) Shell("explorer.exe", special); else Shell(special); return said; }
            App app = FindApp(said);
            if (app != null) { Shell("explorer.exe", "shell:AppsFolder\\" + app.Id); return app.Name; }
            string url = Sites.Url(said);
            if (url != null) { OpenUrl(url); return said; }
            return null;
        }

        // ------------------------------------------------------------------ windows
        delegate bool EnumProc(IntPtr h, IntPtr p);
        [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr p);
        [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int max);
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out int pid);
        [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
        [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
        [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
        [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h, int msg, IntPtr w, IntPtr l);
        [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr h, int attr, out int value, int size);
        [DllImport("user32.dll")] static extern bool LockWorkStation();

        [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(int access, bool inherit, int pid);
        [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern bool QueryFullProcessImageName(IntPtr h, int flags, StringBuilder s, ref int size);
        /// <summary>A program's name. Asked for every window, many times a second, so it uses the quick way.</summary>
        public static string NameOf(int pid)
        {
            IntPtr p = OpenProcess(0x1000, false, pid); if (p == IntPtr.Zero) return "";
            try { var s = new StringBuilder(1024); int n = s.Capacity; return QueryFullProcessImageName(p, 0, s, ref n) ? Path.GetFileNameWithoutExtension(s.ToString()) : ""; } finally { CloseHandle(p); }
        }
        /// <summary>A polite close: unsaved work still asks.</summary>
        public static void Ask(IntPtr h) { PostMessage(h, 0x0010, IntPtr.Zero, IntPtr.Zero); }

        public static Window Describe(IntPtr h)
        {
            var sb = new StringBuilder(400);
            GetWindowText(h, sb, sb.Capacity);
            int pid; GetWindowThreadProcessId(h, out pid);
            return new Window { Handle = h, Title = sb.ToString(), Process = NameOf(pid), Pid = pid };
        }

        /// <summary>nameless: also menus and other small windows without a title.</summary>
        public static List<Window> Windows(bool nameless = false)
        {
            var list = new List<Window>();
            int me = Process.GetCurrentProcess().Id;
            EnumWindows((h, p) =>
            {
                int cloaked;
                if (!IsWindowVisible(h) || (DwmGetWindowAttribute(h, 14, out cloaked, 4) == 0 && cloaked != 0)) return true;
                Window w = Describe(h);
                if ((nameless || w.Title.Length > 0) && w.Pid != me && w.Process != "TextInputHost") list.Add(w);
                return true;
            }, IntPtr.Zero);
            return list;
        }

        /// <summary>Does this window belong to what was opened? By program name or window title.</summary>
        public static bool Belongs(Window w, string name)
        {
            string key = Commands.Key(name), alias;
            if (Aliases.TryGetValue(key, out alias)) key = alias;
            if (key.Length < 2) return false;
            string title = Commands.Key(w.Title), process = Commands.Key(w.Process);
            if (process.Length >= 3 && (process == key || key.EndsWith(process) || (key.Length >= 4 && process.StartsWith(key)))) return true;
            return title.EndsWith(key) || title.StartsWith(key) || (key.Length >= 5 && title.Contains(key));
        }

        public static Window FindWindow(string name)
        {
            List<Window> all = Windows();
            string key = Commands.Key(name);
            return all.FirstOrDefault(w => Commands.Key(w.Process) == key) ?? all.FirstOrDefault(w => Belongs(w, name));
        }

        public static void Front(IntPtr h)
        {
            if (IsIconic(h)) ShowWindow(h, 9);
            if (GetForegroundWindow() == h) return;
            Tap(0x12);  // Windows only lets a program change the front window right after a key press
            SetForegroundWindow(h);
        }

        /// <summary>Wait until what was just opened is the window in front (typing goes there), or null.</summary>
        public static Window WaitInFront(string name, int seconds)
        {
            DateTime until = DateTime.UtcNow.AddSeconds(seconds);
            int tries = 0;
            while (DateTime.UtcNow < until)
            {
                Window front = Describe(GetForegroundWindow());
                if (Belongs(front, name)) { Thread.Sleep(tries < 4 ? 400 : 1200); return front; }  // a window that just appeared needs a moment
                if (++tries % 6 == 0) { Window w = FindWindow(name); if (w != null) Front(w.Handle); }
                Thread.Sleep(250);
            }
            return null;
        }

        /// <summary>Put the cursor in a text box of this window if it isn't in one. True when a text box has the focus.</summary>
        public static bool FocusTextBox(Window w)
        {
            bool ok = false;
            var t = new Thread(() =>
            {
                try
                {
                    AutomationElement now = AutomationElement.FocusedElement;
                    if (now != null && now.Current.ProcessId == w.Pid && Editable(now)) { ok = true; return; }
                    var boxes = AutomationElement.FromHandle(w.Handle).FindAll(TreeScope.Descendants, new AndCondition(
                        new OrCondition(new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit),
                                        new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Document)),
                        new PropertyCondition(AutomationElement.IsEnabledProperty, true),
                        new PropertyCondition(AutomationElement.IsKeyboardFocusableProperty, true),
                        new PropertyCondition(AutomationElement.IsOffscreenProperty, false)));
                    // Message boxes sit at the bottom of a chat window, so the lowest one wins over a search box at the top.
                    AutomationElement box = boxes.Cast<AutomationElement>().Where(Editable).OrderByDescending(e => e.Current.BoundingRectangle.Bottom).FirstOrDefault();
                    if (box != null) { box.SetFocus(); ok = true; }
                }
                catch (Exception) { /* some programs don't describe themselves: the keys still go to their window */ }
            });
            t.IsBackground = true; t.Start(); t.Join(5000);
            Thread.Sleep(150);
            return ok;
        }

        /// <summary>What is already written in the text box that has the focus, or null when the program doesn't say.</summary>
        public static string FocusedText(int pid)
        {
            string text = null;
            var t = new Thread(() =>
            {
                try
                {
                    AutomationElement now = AutomationElement.FocusedElement; object p;
                    if (now == null || now.Current.ProcessId != pid) return;
                    if (now.TryGetCurrentPattern(TextPattern.Pattern, out p)) text = ((TextPattern)p).DocumentRange.GetText(200);
                    else if (now.TryGetCurrentPattern(ValuePattern.Pattern, out p)) text = ((ValuePattern)p).Current.Value;
                }
                catch (Exception) { }
            });
            t.IsBackground = true; t.Start(); t.Join(4000);
            return text;
        }

        static bool Editable(AutomationElement e)
        {
            try
            {
                ControlType type = e.Current.ControlType;
                if (type != ControlType.Edit && type != ControlType.Document) return false;
                object v;
                if (e.TryGetCurrentPattern(ValuePattern.Pattern, out v)) return !((ValuePattern)v).Current.IsReadOnly;
                return type == ControlType.Edit || e.Current.ClassName.Contains("Edit");
            }
            catch (Exception) { return false; }
        }

        public static string Close(string name)
        {
            List<Window> found = Windows().Where(w => Belongs(w, name) && w.Process != "explorer").ToList();
            if (found.Count == 0) return null;
            foreach (Window w in found) PostMessage(w.Handle, 0x0010, IntPtr.Zero, IntPtr.Zero);  // a polite close: unsaved work still asks
            return name;
        }

        public static void WindowDo(string what)
        {
            IntPtr h = GetForegroundWindow();
            if (what == "close") PostMessage(h, 0x0010, IntPtr.Zero, IntPtr.Zero); else ShowWindow(h, what == "minimize" ? 6 : 3);
        }

        // ------------------------------------------------------------------ keyboard
        [StructLayout(LayoutKind.Sequential)] struct KEYBDINPUT { public ushort Vk; public ushort Scan; public uint Flags; public uint Time; public IntPtr Extra; }
        [StructLayout(LayoutKind.Sequential)] struct MOUSEINPUT { public int X, Y; public uint Data, Flags, Time; public IntPtr Extra; }
        [StructLayout(LayoutKind.Explicit)] struct UNION { [FieldOffset(0)] public MOUSEINPUT M; [FieldOffset(0)] public KEYBDINPUT K; }
        [StructLayout(LayoutKind.Sequential)] struct INPUT { public uint Type; public UNION U; }
        [DllImport("user32.dll", SetLastError = true)] static extern uint SendInput(uint n, INPUT[] inputs, int size);

        static INPUT Key(ushort vk, ushort scan, uint flags) { var i = new INPUT { Type = 1 }; i.U.K = new KEYBDINPUT { Vk = vk, Scan = scan, Flags = flags }; return i; }

        static void Send(params INPUT[] inputs) { SendInput((uint)inputs.Length, inputs, Marshal.SizeOf(typeof(INPUT))); }

        static void Tap(ushort vk) { Send(Key(vk, 0, 0), Key(vk, 0, 2)); }

        /// <summary>Type text into whatever has the focus (any language, no keyboard layout surprises).</summary>
        public static void TypeText(string text)
        {
            foreach (char c in text.Replace("\r", ""))
            {
                if (c == '\n') Send(Key(0x10, 0, 0), Key(0x0D, 0, 0), Key(0x0D, 0, 2), Key(0x10, 0, 2));  // Shift+Enter: a new line, never "send"
                else Send(Key(0, c, 4), Key(0, c, 4 | 2));
                Thread.Sleep(text.Length > 400 ? 2 : 8);
            }
        }

        static readonly Dictionary<string, ushort> Vk = new Dictionary<string, ushort> {
            {"ctrl",0x11},{"alt",0x12},{"shift",0x10},{"win",0x5B},{"enter",0x0D},{"tab",0x09},{"esc",0x1B},{"space",0x20},{"backspace",0x08},{"delete",0x2E},
            {"up",0x26},{"down",0x28},{"left",0x25},{"right",0x27},{"home",0x24},{"end",0x23},{"pageup",0x21},{"pagedown",0x22},
            {"playpause",0xB3},{"next",0xB0},{"previous",0xB1},
            {"control",0x11},{"windows",0x5B},{"cmd",0x5B},{"meta",0x5B},{"return",0x0D},{"escape",0x1B},{"del",0x2E},{"insert",0x2D},{"printscreen",0x2C},{"plus",0xBB},{"minus",0xBD},{"comma",0xBC},{"period",0xBE},{"slash",0xBF},
            {"volumeup",0xAF},{"volumedown",0xAE},{"mute",0xAD},{"play",0xB3},{"pause",0xB3},{"nexttrack",0xB0},{"prevtrack",0xB1} };

        public static void Press(string combo)
        {
            var codes = new List<ushort>();
            foreach (string k in combo.Split('+'))
                if (Vk.ContainsKey(k)) codes.Add(Vk[k]); else if (Regex.IsMatch(k, "^f(?:[1-9]|1[0-2])$")) codes.Add((ushort)(0x6F + int.Parse(k.Substring(1)))); else if (Regex.IsMatch(k, "^[a-z0-9]$")) codes.Add((ushort)char.ToUpperInvariant(k[0])); else throw new Problem("I don't know a key called \"" + k + "\".");
            foreach (ushort c in codes) Send(Key(c, 0, 0));
            Thread.Sleep(40);
            codes.Reverse();
            foreach (ushort c in codes) Send(Key(c, 0, 2));
            Thread.Sleep(60);
        }

        /// <summary>The text selected in the front window (copied, then the clipboard is put back). Call on the UI thread.</summary>
        public static string Selection()
        {
            string old = null;
            try { if (Clipboard.ContainsText()) old = Clipboard.GetText(); Clipboard.Clear(); } catch (Exception) { }
            Press("ctrl+c");
            string text = "";
            for (int i = 0; i < 10 && text == ""; i++) { Thread.Sleep(80); try { text = Clipboard.GetText(); } catch (Exception) { } }
            try { if (old != null) Clipboard.SetText(old); } catch (Exception) { }
            return text.Trim();
        }

        // ------------------------------------------------------------------ sound and light
        [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class DeviceEnumerator { }
        [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IDeviceEnumerator { int NotUsed(); [PreserveSig] int GetDefaultAudioEndpoint(int flow, int role, out IDevice device); }
        [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IDevice { [PreserveSig] int Activate(ref Guid id, int ctx, IntPtr p, [MarshalAs(UnmanagedType.IUnknown)] out object o); }
        [ComImport, Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IVolume
        {
            int A(IntPtr p); int B(IntPtr p); int C(out int n); int D(float v, ref Guid g);
            int SetLevel(float level, ref Guid ctx); int E(out float v); int GetLevel(out float level); int F(int ch, float v, ref Guid g); int G(int ch, float v, ref Guid g);
            int H(int ch, out float v); int I(int ch, out float v); int SetMute([MarshalAs(UnmanagedType.Bool)] bool mute, ref Guid ctx); int GetMute([MarshalAs(UnmanagedType.Bool)] out bool mute);
        }

        static IVolume Speaker()
        {
            IDevice d; object o;
            Guid id = typeof(IVolume).GUID;
            var e = (IDeviceEnumerator)new DeviceEnumerator();
            if (e.GetDefaultAudioEndpoint(0, 1, out d) != 0 || d.Activate(ref id, 23, IntPtr.Zero, out o) != 0) throw new Problem("I can't find a speaker.");
            return (IVolume)o;
        }

        public static int GetVolume() { float v; Speaker().GetLevel(out v); return (int)Math.Round(v * 100); }

        public static int SetVolume(string how, int to)
        {
            IVolume s = Speaker(); Guid g = Guid.Empty; float v; s.GetLevel(out v);
            if (how == "mute" || how == "unmute") { s.SetMute(how == "mute", ref g); return (int)Math.Round(v * 100); }
            float next = how == "set" ? to / 100f : Math.Max(0, Math.Min(1, v + (how == "up" ? 0.1f : -0.1f)));
            s.SetMute(false, ref g); s.SetLevel(next, ref g);
            return (int)Math.Round(next * 100);
        }

        public static int SetBrightness(string how, int to)
        {
            try
            {
                int now = 50;
                using (var q = new ManagementObjectSearcher("root\\wmi", "SELECT CurrentBrightness FROM WmiMonitorBrightness"))
                    foreach (ManagementObject o in q.Get()) now = Convert.ToInt32(o["CurrentBrightness"]);
                int next = how == "set" ? to : Math.Max(5, Math.Min(100, now + (how == "up" ? 15 : -15)));
                using (var q = new ManagementObjectSearcher("root\\wmi", "SELECT * FROM WmiMonitorBrightnessMethods"))
                    foreach (ManagementObject o in q.Get()) o.InvokeMethod("WmiSetBrightness", new object[] { (uint)1, (byte)next });
                return next;
            }
            catch (Exception) { throw new Problem("This screen doesn't let me change its brightness."); }
        }

        // ------------------------------------------------------------------ screen and power
        public static string Screenshot()
        {
            string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyPictures), "Screenshots");
            Directory.CreateDirectory(dir);
            string file = Path.Combine(dir, "Lumisk " + DateTime.Now.ToString("yyyy-MM-dd HH-mm-ss") + ".png");
            Rectangle b = SystemInformation.VirtualScreen;
            using (var bmp = new Bitmap(b.Width, b.Height)) using (Graphics g = Graphics.FromImage(bmp)) { g.CopyFromScreen(b.Location, Point.Empty, b.Size); bmp.Save(file, ImageFormat.Png); }
            return file;
        }

        public static void Lock() { LockWorkStation(); }
        public static void Sleep() { Application.SetSuspendState(PowerState.Suspend, false, false); }
        public static void Power(string what)
        {
            string args = what == "shutdown" ? "/s /t 15" : what == "restart" ? "/r /t 15" : "/a";
            Process.Start(new ProcessStartInfo("shutdown.exe", args) { CreateNoWindow = true, UseShellExecute = false });
        }

        // ------------------------------------------------------------------ how the computer is doing
        [StructLayout(LayoutKind.Sequential)] class MEMORYSTATUSEX
        {
            public uint Length = 64; public uint Load; public ulong Total, Free, TotalPage, FreePage, TotalVirtual, FreeVirtual, Extended;
        }
        [DllImport("kernel32.dll")] static extern bool GlobalMemoryStatusEx([In, Out] MEMORYSTATUSEX m);

        public static int MemoryUsed() { var m = new MEMORYSTATUSEX(); GlobalMemoryStatusEx(m); return (int)m.Load; }

        public static int Battery(out bool charging)
        {
            PowerStatus p = SystemInformation.PowerStatus;
            charging = p.PowerLineStatus == PowerLineStatus.Online;
            return p.BatteryChargeStatus.HasFlag(BatteryChargeStatus.NoSystemBattery) || p.BatteryLifePercent > 1 ? -1 : (int)Math.Round(p.BatteryLifePercent * 100);
        }

        public static string BatteryText()
        {
            bool charging; int b = Battery(out charging);
            return b < 0 ? "This computer has no battery." : "The battery is at " + b + " percent" + (charging ? ", and it's plugged in." : ".");
        }

        public static string StatusText()
        {
            int cpu = -1;
            try { using (var c = new PerformanceCounter("Processor", "% Processor Time", "_Total")) { c.NextValue(); Thread.Sleep(700); cpu = (int)c.NextValue(); } } catch (Exception) { }
            int mem = MemoryUsed();
            var drive = new DriveInfo(Path.GetPathRoot(Environment.SystemDirectory));
            long freeGb = drive.AvailableFreeSpace / 1073741824;
            var heavy = Process.GetProcesses().GroupBy(p => p.ProcessName).Select(g => new { g.Key, Mb = g.Sum(p => { try { return p.PrivateMemorySize64; } catch (Exception) { return 0; } }) / 1048576 })
                .OrderByDescending(x => x.Mb).First();
            var s = new StringBuilder();
            if (cpu >= 0) s.Append("Processor at " + cpu + " percent. ");
            s.Append("Memory is " + mem + " percent full" + (mem >= 85 ? ", which will make things slow. " + Nice(heavy.Key) + " uses the most, about " + Size(heavy.Mb) + ". " : ". "));
            s.Append(freeGb + " gigabytes free on the main drive. " + BatteryText());
            s.Append(NetworkInterface.GetIsNetworkAvailable() ? " You're online." : " There's no internet connection.");
            return s.ToString();
        }

        static string Nice(string process) { return process.Length == 0 ? "One program" : char.ToUpperInvariant(process[0]) + process.Substring(1); }
        static string Size(long mb) { return mb >= 1024 ? (mb / 1024.0).ToString("0.0") + " gigabytes" : mb + " megabytes"; }
    }
}
