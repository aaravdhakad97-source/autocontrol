// Hands and reading glasses for any window: what's on it (every button, link and box, by name and number), pressing
// them, filling them in, scrolling, reading a web page, and looking something up in your browser.
// It uses what Windows tells screen readers, so it presses the real button instead of guessing at pixels. Lumisk's own
// pointer (Pointer.cs) glides to each thing first and shows the tap, so you can follow what it does.
// The app uses it directly. Lumisk Link keeps a copy running (LumiskHands.exe) and talks to it in lines of JSON.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Automation;
using Microsoft.Win32;

namespace Lumisk
{
    /// <summary>One thing on a window that can be pressed, filled in or read.</summary>
    public class Thing
    {
        public int N; public string Kind = "", Name = "", Value = "", State = ""; public Rectangle At; public bool Disabled, Secret; public AutomationElement E;
        public override string ToString()
        {
            if (Kind == "text") return Name;
            return "[" + N + "] " + Kind + " \"" + Name + "\"" + (Secret ? " (password: only the user types here)" : Value != "" ? (Kind == "link" ? " -> " : " = \"") + Value + (Kind == "link" ? "" : "\"") : "") + (State != "" ? " (" + State + ")" : "") + (Disabled ? " (greyed out)" : "");
        }
    }

    public class Found { public string Title = "", Url = ""; public int Times; public Rectangle At; }

    /// <summary>It can't be undone, or it spends money: a person has to say yes first.</summary>
    public class NeedsOk : Exception { public NeedsOk(string what) : base(what) { } }

    public static class Hands
    {
        static readonly object one = new object();
        static List<Thing> seen = new List<Thing>(); static IntPtr seenIn;

        // ------------------------------------------------------------------ seeing
        static readonly Dictionary<ControlType, string> Kinds = new Dictionary<ControlType, string> {
            {ControlType.Button,"button"},{ControlType.SplitButton,"button"},{ControlType.Hyperlink,"link"},{ControlType.Edit,"box"},{ControlType.Document,"box"},{ControlType.CheckBox,"checkbox"},
            {ControlType.RadioButton,"option"},{ControlType.ComboBox,"list box"},{ControlType.ListItem,"item"},{ControlType.DataItem,"item"},{ControlType.TreeItem,"item"},{ControlType.MenuItem,"menu"},{ControlType.TabItem,"tab"},{ControlType.Slider,"slider"},{ControlType.Text,"text"} };
        static readonly Condition Wanted = new OrCondition(Kinds.Keys.Select(k => (Condition)new PropertyCondition(AutomationElement.ControlTypeProperty, k)).ToArray());
        static readonly Condition OnScreen = new PropertyCondition(AutomationElement.IsOffscreenProperty, false);

        /// <summary>Windows asks the other program for this, and a stuck program never answers: give up instead of hanging.</summary>
        static bool Within(int ms, Action what)
        {
            Exception wrong = null; var t = new Thread(() => { try { what(); } catch (Exception e) { wrong = e; } }) { IsBackground = true };
            t.SetApartmentState(ApartmentState.MTA); t.Start(); if (!t.Join(ms)) return false;
            if (wrong is NeedsOk || wrong is Problem) throw wrong; return wrong == null;
        }

        static string Tidy(string s, int most) { s = Regex.Replace(s ?? "", @"[\s\u200b\ufeff\u00a0\ue000-\uf8ff]+", " ").Trim(); return s.Length > most ? s.Substring(0, most - 1) + "…" : s; }

        static readonly Regex Clutter = new Regex("^(?:Small|Large|Page|Line)(?:Decrement|Increment|Up|Down|Left|Right)$|^(?:UpButton|DownButton|SystemMenuBar|Minimize|Maximize|Minimize-Restore|Maximize-Restore)$");   // scroll bar arrows and window buttons

        static List<Thing> Scan(IntPtr h, bool hidden, params ControlType[] only)
        {
            var list = new List<Thing>(); var c = new CacheRequest { TreeFilter = Automation.ControlViewCondition };
            foreach (AutomationProperty p in new[] { AutomationElement.NameProperty, AutomationElement.ControlTypeProperty, AutomationElement.BoundingRectangleProperty, AutomationElement.IsEnabledProperty, AutomationElement.IsPasswordProperty,
                AutomationElement.HelpTextProperty, AutomationElement.AutomationIdProperty, ValuePattern.ValueProperty, ValuePattern.IsReadOnlyProperty, TogglePattern.ToggleStateProperty, SelectionItemPattern.IsSelectedProperty, ExpandCollapsePattern.ExpandCollapseStateProperty }) c.Add(p);
            Condition what = only.Length == 0 ? Wanted : only.Length == 1 ? new PropertyCondition(AutomationElement.ControlTypeProperty, only[0]) : (Condition)new OrCondition(only.Select(k => (Condition)new PropertyCondition(AutomationElement.ControlTypeProperty, k)).ToArray());
            AutomationElementCollection all; using (c.Activate()) all = AutomationElement.FromHandle(h).FindAll(TreeScope.Descendants, hidden ? what : new AndCondition(OnScreen, what));
            foreach (AutomationElement e in all)
            {
                try
                {
                    var t = new Thing { E = e, Name = Tidy(e.Cached.Name, 160), Kind = Kinds[e.Cached.ControlType], Disabled = !e.Cached.IsEnabled, Secret = e.Cached.IsPassword };
                    System.Windows.Rect r = e.Cached.BoundingRectangle; if (!r.IsEmpty && !double.IsInfinity(r.Width)) t.At = new Rectangle((int)r.X, (int)r.Y, (int)r.Width, (int)r.Height);
                    if (t.Name == "") t.Name = Tidy(e.Cached.HelpText, 100);
                    if (!t.Secret && t.Kind != "text") t.Value = Tidy(e.GetCachedPropertyValue(ValuePattern.ValueProperty, true) as string, t.Kind == "link" ? 2000 : 120);
                    if (e.Cached.ControlType == ControlType.Document && !Equals(e.GetCachedPropertyValue(ValuePattern.IsReadOnlyProperty, true), false)) continue;   // a page you read, not a box
                    object on = e.GetCachedPropertyValue(TogglePattern.ToggleStateProperty, true), picked = e.GetCachedPropertyValue(SelectionItemPattern.IsSelectedProperty, true), open = e.GetCachedPropertyValue(ExpandCollapsePattern.ExpandCollapseStateProperty, true);
                    t.State = on is ToggleState && t.Kind != "button" ? ((ToggleState)on == ToggleState.On ? "on" : "off") : picked is bool && (bool)picked ? "selected" : open is ExpandCollapseState && (ExpandCollapseState)open == ExpandCollapseState.Expanded ? "open" : "";
                    if (t.Value == t.Name) t.Value = "";
                    if ((t.Name != "" || t.Kind == "box") && !Clutter.IsMatch(e.Cached.AutomationId ?? "") && !(t.Kind == "menu" && t.Name == "System")) list.Add(t);
                }
                catch (ElementNotAvailableException) { }
            }
            return list;
        }

        [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr h, int what);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int max);
        [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out Box r);
        [StructLayout(LayoutKind.Sequential)] struct Box { public int L, T, R, B; }
        static string Class(IntPtr h) { var s = new StringBuilder(100); GetClassName(h, s, 100); return s.ToString(); }

        /// <summary>Everything you could press or read on a window (and the menus it has open), numbered.</summary>
        public static List<Thing> Look(IntPtr h, string find = "")
        {
            var all = new List<Thing>(); Window w = Pc.Describe(h);
            bool ok = Within(9000, () =>
            {
                foreach (Window x in Pc.Windows(true).Where(x => x.Handle != h && x.Pid == w.Pid && (GetWindow(x.Handle, 4) == h || Class(x.Handle) == "#32768")).Take(3)) all.AddRange(Scan(x.Handle, false));
                List<Thing> main = Scan(h, false);
                // A browser only starts describing its page once someone asks: ask again in a moment.
                for (int i = 0; i < 5 && IsBrowser(w.Process) && !main.Any(t => t.Kind == "link" || t.Kind == "text"); i++) { Thread.Sleep(450); main = Scan(h, false); }
                all.AddRange(main);
            });
            if (!ok && all.Count == 0) throw new Problem("That window isn't answering, so I can't see what's on it.");
            var kept = new List<Thing>(); string last = ""; var links = new HashSet<string>();
            foreach (Thing t in all)
            {
                if (t.Kind == "text" && (t.Name == last || t.Name.Length < 2)) continue;             // a button's own label, said twice
                if (t.Kind == "link" && !links.Add(t.Name + t.Value)) continue;
                kept.Add(t); last = t.Name;
            }
            string[] words = Regex.Split((find ?? "").ToLowerInvariant(), @"\W+").Where(x => x.Length > 1).ToArray();
            int n = 0; foreach (Thing t in kept) if (t.Kind != "text") t.N = ++n;
            seen = kept.Where(t => t.N > 0).ToList(); seenIn = h;
            return words.Length == 0 ? kept : kept.Where(t => words.Any(x => (t.Name + " " + t.Value).ToLowerInvariant().Contains(x))).ToList();
        }

        /// <summary>The same as words, short enough for a model to read quickly.</summary>
        public static string Tell(IntPtr h, string find = "")
        {
            Window w = Pc.Describe(h); if (h == IntPtr.Zero || w.Title == "" && w.Process == "") return "No window is in front.";
            List<Thing> things = Look(h, find); var s = new StringBuilder("Window: \"" + Tidy(w.Title, 120) + "\" (" + w.Process + ")\n"); int shown = 0, text = 0, left = 0;
            foreach (Thing t in things)
            {
                if (t.Kind == "text") { if (text < 2600) { string line = Tidy(t.Name, 220); s.Append("  " + line + "\n"); text += line.Length; } continue; }
                if (shown >= 90) { left++; continue; }
                s.Append(t + "\n"); shown++;
            }
            if (things.Count == 0) s.Append(find != "" ? "Nothing on it matches \"" + find + "\".\n" : "It doesn't describe what's on it: take a screenshot to see it.\n");
            if (left > 0) s.Append("(" + left + " more: scroll, or use find=\"word\")\n");
            string others = string.Join("; ", Pc.Windows().Where(x => x.Handle != h).Select(x => Tidy(x.Title, 50)).Distinct().Take(8)); if (others != "") s.Append("Other open windows: " + others);
            return s.ToString().TrimEnd();
        }

        // ------------------------------------------------------------------ what needs a yes
        static readonly Regex Costly = new Regex(@"^(?:.{0,30}\b)?(?:pay(?: now| ₹.*| \$.*| rs.*)?|proceed to pay.*|buy(?: now| it now)?|purchase|place (?:your |my |the )?order|order now|confirm (?:and pay|payment|purchase|order|booking|transfer)|complete (?:purchase|order|payment)|transfer(?: money| now)?|send money|withdraw|donate|subscribe(?: now)?|place bid|sell(?: now)?)$", RegexOptions.IgnoreCase);
        // Granting another app access to an account, or agreeing to terms: the person decides that themselves.
        static readonly Regex Consent = new Regex(@"^(?:authori[sz]e(?: app| access| it)?|grant(?: access| permission)?|allow access|allow and continue|i agree|agree(?: and continue)?|i accept|accept(?: all| and continue| terms)?)$", RegexOptions.IgnoreCase);
        static readonly Regex Final = new Regex(@"^(?:delete\b.*|erase\b.*|permanently .*|uninstall\b.*|format(?: disk| drive)?|reset (?:this pc|pc|all|to factory).*|factory reset.*|empty (?:recycle bin|trash|bin).*|don'?t save|discard(?: changes| draft)?|remove (?:account|everything|all).*|close account|deactivate\b.*|clear (?:all|data|history|browsing data).*|shut ?down|restart(?: now)?|sign out|log ?out)$", RegexOptions.IgnoreCase);
        public static bool Risky(string name) { name = Tidy(name, 80).TrimEnd('.', '…', '!'); return Costly.IsMatch(name) || Final.IsMatch(name) || Consent.IsMatch(name); }

        static readonly Regex Shells = new Regex(@"^(?:WindowsTerminal|cmd|powershell|pwsh|conhost|OpenConsole|wsl|bash|mintty|powershell_ise|regedit)$", RegexOptions.IgnoreCase);

        /// <summary>Pressing Enter in a terminal (or the Run box) runs a command, and on a button it presses that button. What would happen, or null.</summary>
        public static string EnterDoes()
        {
            Window w = Pc.Describe(Pc.GetForegroundWindow()); string what = null;
            if (Shells.IsMatch(w.Process)) return "Run what's typed in " + w.Process;
            if (w.Process == "explorer" && Class(w.Handle) == "#32770") return "Run what's typed in the Run box";
            Within(1500, () =>
            {
                AutomationElement f = AutomationElement.FocusedElement; if (f == null) return; var i = f.Current;
                if (i.ClassName.Contains("xterm") || Regex.IsMatch(i.Name ?? "", @"^terminal\b", RegexOptions.IgnoreCase)) what = "Run what's typed in the terminal in " + w.Process;
                else if (i.ControlType != ControlType.Edit && i.ControlType != ControlType.Document && Risky(i.Name)) what = "Press \"" + Tidy(i.Name, 60) + "\" in " + w.Process;
            });
            return what;
        }

        static void Check(string name, string process, bool sure) { if (!sure && Risky(name)) throw new NeedsOk("Press \"" + Tidy(name, 60) + "\" in " + process); }

        // ------------------------------------------------------------------ finding
        /// <summary>The thing with this number, or the one whose name fits best. Null when nothing fits well enough.</summary>
        public static Thing Pick(List<Thing> things, string what)
        {
            int n; string said = (what ?? "").Trim(); if (int.TryParse(said.Trim('[', ']', '#'), out n)) return things.FirstOrDefault(t => t.N == n);
            string kind = ""; Match m = Regex.Match(said, @"^(?:the )?(.+?)(?: (button|link|tab|checkbox|check box|box|field|menu|option|icon|item|video|result))$", RegexOptions.IgnoreCase);
            if (m.Success) { said = m.Groups[1].Value; kind = m.Groups[2].Value.ToLowerInvariant().Replace("check box", "checkbox").Replace("field", "box").Replace("video", "link").Replace("result", "link").Replace("icon", ""); }
            string key = Commands.Key(said); if (key == "") return null; string[] words = Words(said);
            Thing best = null; double top = 0;
            foreach (Thing t in things)
            {
                if (t.Kind == "text") continue; string name = Commands.Key(t.Name); if (name == "") continue; double score = 0;
                if (name == key) score = 100; else if (name.StartsWith(key)) score = 82 - Math.Min(20, (name.Length - key.Length) * 0.25); else if (key.Length >= 4 && name.Contains(key)) score = 66 - Math.Min(18, (name.Length - key.Length) * 0.15);
                else { string[] have = Words(t.Name); int hit = words.Count(x => have.Any(y => y == x || (x.Length >= 5 && y.StartsWith(x.Substring(0, x.Length - 1))) || Near(x, y))); if (words.Length > 0 && hit == words.Length) score = 58; else if (words.Length >= 3 && hit >= words.Length - 1) score = 45; }
                if (score == 0) continue;
                if (kind != "") score += kind == t.Kind ? 12 : -6; else if (t.Kind == "button" || t.Kind == "link") score += 3;
                if (t.Disabled) score -= 25; if (t.At.Width < 2 || t.At.Height < 2) score -= 30;
                if (score > top) { top = score; best = t; }
            }
            return top >= 40 ? best : null;
        }
        /// <summary>The same word, heard or spelt a little wrong ("subscrib", "setings").</summary>
        static bool Near(string a, string b) { return a.Length >= 5 && b.Length >= 5 && Math.Abs(a.Length - b.Length) <= 1 && (Pc.Distance(a, b) <= (a.Length >= 8 ? 2 : 1) || Swapped(a, b)); }
        /// <summary>Two letters next to each other the wrong way round ("radoi").</summary>
        static bool Swapped(string a, string b)
        {
            if (a.Length != b.Length) return false; int i = 0; while (i < a.Length && a[i] == b[i]) i++;
            return i < a.Length - 1 && a[i] == b[i + 1] && a[i + 1] == b[i] && a.Substring(i + 2) == b.Substring(i + 2);
        }
        static string[] Words(string s) { return Regex.Split(s.ToLowerInvariant(), @"[^\p{L}\p{N}]+").Where(x => x.Length > 1 && x != "the" && x != "on" && x != "to").ToArray(); }

        static Thing Need(string what, IntPtr h)
        {
            int n; bool number = int.TryParse((what ?? "").Trim('[', ']', '#', ' '), out n); Thing t = null;
            if (seenIn == h || number) t = Pick(seen, what);
            if (t == null && !number) { Look(h); t = Pick(seen, what); }
            if (t != null) return t;
            throw new Problem(number ? "There's no number " + n + " on it any more. Look again." : "I can't see \"" + what + "\" on " + Tidy(Pc.Describe(h).Title, 60) + ".");
        }

        // ------------------------------------------------------------------ doing
        /// <summary>Press a button, link, tab, checkbox… by number or name. Returns what was pressed.</summary>
        public static string Press(string what, IntPtr h, bool sure, bool twice = false, bool right = false)
        {
            Thing t = Need(what, h); Window w = Pc.Describe(h); if (t.Disabled) throw new Problem("\"" + t.Name + "\" is greyed out right now.");
            Aim(t, t.Name);   // the pointer goes there first, also when it then has to ask: you see what it's asking about
            Check(t.Name, w.Process, sure);
            bool done = false; string error = null;
            if (!twice && !right && t.Kind == "item" && StepOnto(t, h)) { Pointer.Tap(); return t.Name; }
            if (!twice && !right) Within(2500, () => { try { done = Activate(t); } catch (ElementNotAvailableException) { error = "gone"; } catch (Exception) { } });
            if (done) Pointer.Tap();
            if (error != null) throw new Problem("\"" + t.Name + "\" isn't there any more. Look again.");
            if (!done)
            {
                Rectangle r = t.At; Within(1200, () => { System.Windows.Rect now = t.E.Current.BoundingRectangle; if (!now.IsEmpty && now.Width > 0) r = new Rectangle((int)now.X, (int)now.Y, (int)now.Width, (int)now.Height); });
                if (r.Width < 1 || r.Height < 1) throw new Problem("I found \"" + t.Name + "\", but it isn't on the screen. Scroll to it first.");
                Pc.Front(h); Thread.Sleep(90); int x = r.X + r.Width / 2, y = r.Y + r.Height / 2;
                bool there = Under(x, y, h);
                // A program that isn't made for this screen's scaling reports places slightly off: make sure it's the right row.
                if (there && t.Kind == "item") Within(800, () => { AutomationElement hit = AutomationElement.FromPoint(new System.Windows.Point(x, y)); if (hit.Current.ControlType == ControlType.ListItem && hit.Current.Name != t.E.Current.Name) there = false; });
                if (there) ClickAt(x, y, right, twice, true);
                else if (twice || right || !Within(1500, () => { object p; if (!t.E.TryGetCurrentPattern(SelectionItemPattern.Pattern, out p)) throw new InvalidOperationException(); ((SelectionItemPattern)p).Select(); })) throw new Problem("Another window is in front of \"" + t.Name + "\", so I didn't click.");
            }
            return t.Name == "" ? "the " + t.Kind : t.Name;
        }

        /// <summary>Lumisk's pointer goes to the middle of it, with its name beside it.</summary>
        static void Aim(Thing t, string label) { if (t.At.Width > 1 && t.At.Height > 1) Pointer.To(t.At.X + t.At.Width / 2, t.At.Y + t.At.Height / 2, label); }

        [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point p);
        [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h, int what);
        /// <summary>Is this window (or a menu of the same program) what a click here would land on?</summary>
        static bool Under(int x, int y, IntPtr h) { IntPtr w = TopAt(x, y); return w == h || (w != IntPtr.Zero && Pc.Describe(w).Pid == Pc.Describe(h).Pid); }

        [DllImport("user32.dll")] static extern IntPtr ChildWindowFromPointEx(IntPtr parent, Point p, uint flags);
        [DllImport("user32.dll")] static extern IntPtr GetDesktopWindow();
        /// <summary>The window a click here lands on. Lumisk's pointer lets clicks through, so it never counts.</summary>
        public static IntPtr TopAt(int x, int y)
        {
            IntPtr w = GetAncestor(WindowFromPoint(new Point(x, y)), 2);
            return Pointer.Is(w) ? ChildWindowFromPointEx(GetDesktopWindow(), new Point(x, y), 0x1 | 0x4) : w;   // skip hidden and see-through windows
        }

        /// <summary>A row in a classic list. Selecting it from outside doesn't tell the program, so select the row next to it and move onto it with an arrow key, like a person.</summary>
        static bool StepOnto(Thing t, IntPtr h)
        {
            bool done = false; string key = null; SelectionItemPattern it = null;
            Within(2500, () =>
            {
                object p; if (!Regex.IsMatch(t.E.Current.FrameworkId ?? "", "^(?:WinForm|Win32)$") || !t.E.TryGetCurrentPattern(SelectionItemPattern.Pattern, out p)) return;
                it = (SelectionItemPattern)p; AutomationElement near = TreeWalker.ControlViewWalker.GetPreviousSibling(t.E); key = "down";
                if (near == null || near.Current.ControlType != t.E.Current.ControlType) { near = TreeWalker.ControlViewWalker.GetNextSibling(t.E); key = "up"; }
                Pc.Front(h); if (near == null || near.Current.ControlType != t.E.Current.ControlType) { it.Select(); done = true; return; }
                AutomationElement list = it.Current.SelectionContainer; if (list != null) list.SetFocus(); ((SelectionItemPattern)near.GetCurrentPattern(SelectionItemPattern.Pattern)).Select(); done = true;
            });
            if (!done || key == null || Pc.GetForegroundWindow() != h) return done;
            Thread.Sleep(60); Pc.Press(key); Thread.Sleep(80); Within(1500, () => { if (!it.Current.IsSelected) it.Select(); }); return true;
        }

        static bool Activate(Thing t)
        {
            object p; AutomationElement e = t.E;
            if (t.Kind == "box") { e.SetFocus(); return true; }
            if (e.TryGetCurrentPattern(InvokePattern.Pattern, out p)) { ((InvokePattern)p).Invoke(); return true; }
            if (e.TryGetCurrentPattern(TogglePattern.Pattern, out p)) { ((TogglePattern)p).Toggle(); return true; }
            // Web and modern list items often open only on a real click. Classic lists do nothing more than select, and report their rows' places slightly off.
            if (t.Kind != "item" && e.TryGetCurrentPattern(SelectionItemPattern.Pattern, out p)) { ((SelectionItemPattern)p).Select(); return true; }
            if (e.TryGetCurrentPattern(ExpandCollapsePattern.Pattern, out p)) { var x = (ExpandCollapsePattern)p; if (x.Current.ExpandCollapseState == ExpandCollapseState.Expanded) x.Collapse(); else x.Expand(); return true; }
            return false;
        }

        /// <summary>Put text in a box (replacing what's there), by number or name. enter: press Enter after it.</summary>
        public static string Fill(string what, string text, IntPtr h, bool enter, bool sure)
        {
            Thing t = Need(what, h); if (t.Secret) throw new Problem("That's a password box. Only you should type there."); if (t.Kind != "box" && t.Kind != "list box") throw new Problem("\"" + t.Name + "\" isn't a box I can write in.");
            Aim(t, "Typing"); Pointer.Tap();
            Pc.Front(h); Thread.Sleep(80); bool focused = false; Within(2000, () => { t.E.SetFocus(); focused = true; });
            if (!focused && t.At.Width > 0 && Under(t.At.X + t.At.Width / 2, t.At.Y + t.At.Height / 2, h)) ClickAt(t.At.X + t.At.Width / 2, t.At.Y + t.At.Height / 2, false, false, true);
            Thread.Sleep(80); if (Pc.GetForegroundWindow() != h) throw new Problem("Another window came to the front, so I didn't type anything.");
            if (!sure && (text.Contains("\n") || enter)) { string does = EnterDoes(); if (does != null) throw new NeedsOk(does + ": " + Tidy(text, 200)); }
            Pc.Press("ctrl+a"); Pc.TypeText(text); if (enter) { Thread.Sleep(120); Pc.Press("enter"); }
            return t.Name == "" ? "the box" : t.Name;
        }

        /// <summary>Type where the cursor is. In a terminal, a new line would run it, so that needs a yes.</summary>
        public static void Type(string text, bool sure)
        {
            bool secret = false; Within(1500, () => { AutomationElement f = AutomationElement.FocusedElement; secret = f != null && f.Current.IsPassword; });
            if (secret) throw new Problem("That's a password box. Only you should type there.");
            if (!sure && text.Contains("\n")) { string does = EnterDoes(); if (does != null) throw new NeedsOk(does + ": " + Tidy(text, 200)); }
            Pc.TypeText(text);
        }

        public static void Keys(string combos, bool sure)
        {
            foreach (string combo in combos.ToLowerInvariant().Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries).Take(12))
            {
                if (!sure && Regex.IsMatch(combo, @"^(?:enter|space)$")) { string does = EnterDoes(); if (does != null && (combo == "enter" || does.StartsWith("Press"))) throw new NeedsOk(does); }
                if (!sure && combo == "shift+delete") throw new NeedsOk("Delete what's selected for good (Shift+Delete)");
                Pc.Press(combo); Thread.Sleep(60);
            }
        }

        [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
        [DllImport("user32.dll")] static extern bool GetCursorPos(out Point p);
        [DllImport("user32.dll")] static extern void mouse_event(uint flags, int x, int y, int data, UIntPtr extra);
        [DllImport("user32.dll")] static extern int GetSystemMetrics(int what);

        public static void ClickAt(int x, int y, bool right, bool twice, bool sure)
        {
            if (!sure) { string name = "", process = ""; Within(1500, () => { AutomationElement e = AutomationElement.FromPoint(new System.Windows.Point(x, y)); name = e.Current.Name; process = Pc.NameOf(e.Current.ProcessId); }); Check(name, process, false); }
            Pointer.To(x, y);
            // Windows has one mouse: borrow it for the click, then put yours back where it was.
            Point was; bool had = GetCursorPos(out was);
            // Each press and release carries its own place on the screen, so your hand on the touchpad can't push it off.
            int vx = GetSystemMetrics(76), vy = GetSystemMetrics(77), vw = Math.Max(2, GetSystemMetrics(78)), vh = Math.Max(2, GetSystemMetrics(79));
            int nx = (int)Math.Round((x - vx) * 65535.0 / (vw - 1)), ny = (int)Math.Round((y - vy) * 65535.0 / (vh - 1));
            const uint At = 0x0001 | 0x8000 | 0x4000;   // move, absolute, whole desktop
            uint down = right ? 8u : 2u, up = right ? 16u : 4u;
            SetCursorPos(x, y); mouse_event(At, nx, ny, 0, UIntPtr.Zero); Thread.Sleep(40);
            for (int i = 0; i < (twice ? 2 : 1); i++) { mouse_event(At | down, nx, ny, 0, UIntPtr.Zero); Thread.Sleep(20); mouse_event(At | up, nx, ny, 0, UIntPtr.Zero); Thread.Sleep(60); }
            Pointer.Tap();
            if (had && !right) { Thread.Sleep(40); SetCursorPos(was.X, was.Y); }   // a menu that opened stays open: leave the mouse on it
        }

        /// <summary>up, down, top or bottom. pages: how far.</summary>
        public static void Scroll(IntPtr h, string way, double pages)
        {
            bool done = false; way = (way ?? "").ToLowerInvariant(); bool up = way == "up" || way == "top", end = way == "top" || way == "bottom";
            Within(3000, () =>
            {
                AutomationElement best = null; double area = 0;
                foreach (AutomationElement e in AutomationElement.FromHandle(h).FindAll(TreeScope.Subtree, new AndCondition(OnScreen, new PropertyCondition(AutomationElement.IsScrollPatternAvailableProperty, true))))
                { var s = (ScrollPattern)e.GetCurrentPattern(ScrollPattern.Pattern); if (!s.Current.VerticallyScrollable) continue; System.Windows.Rect r = e.Current.BoundingRectangle; if (r.Width * r.Height > area) { area = r.Width * r.Height; best = e; } }
                if (best == null) return; var p = (ScrollPattern)best.GetCurrentPattern(ScrollPattern.Pattern);
                double step = p.Current.VerticalViewSize * 0.85 * Math.Max(0.2, pages) * 100 / Math.Max(1, 100 - p.Current.VerticalViewSize), at = p.Current.VerticalScrollPercent;
                double to = end ? (up ? 0 : 100) : Math.Max(0, Math.Min(100, at + (up ? -step : step))); p.SetScrollPercent(ScrollPattern.NoScroll, to); done = true;
            });
            if (done) return;
            Box b; Point was; GetWindowRect(h, out b); GetCursorPos(out was); Pc.Front(h); SetCursorPos((b.L + b.R) / 2, (b.T + b.B) / 2);
            for (int i = 0; i < (end ? 40 : (int)Math.Ceiling(5 * pages)); i++) { mouse_event(0x0800, 0, 0, up ? 120 : -120, UIntPtr.Zero); Thread.Sleep(12); }
            SetCursorPos(was.X, was.Y);
        }

        /// <summary>Wait until what was just done has had its effect: the window in front stops changing.</summary>
        public static void Settle(int most = 3500)
        {
            var w = Stopwatch.StartNew(); Thread.Sleep(160); string last = ""; int calm = 0;
            while (w.ElapsedMilliseconds < most)
            {
                Window f = Pc.Describe(Pc.GetForegroundWindow()); string now = f.Handle + f.Title; bool web = IsBrowser(f.Process);
                calm = now == last ? calm + 1 : 0; last = now; if (calm >= (web ? 4 : 2)) return; Thread.Sleep(web ? 120 : 80);
            }
        }

        // ------------------------------------------------------------------ the browser
        public static bool IsBrowser(string process) { return Regex.IsMatch(process ?? "", @"^(?:msedge|chrome|brave|firefox|opera|vivaldi|arc)$", RegexOptions.IgnoreCase); }

        /// <summary>The browser window you're using, or the one used last.</summary>
        public static Window Browser() { IntPtr f = Pc.GetForegroundWindow(); List<Window> all = Pc.Windows(); return all.FirstOrDefault(w => w.Handle == f && IsBrowser(w.Process)) ?? all.FirstOrDefault(w => IsBrowser(w.Process)); }

        /// <summary>The words on the web page (or document) in a window.</summary>
        public static string Page(IntPtr h, int most = 14000)
        {
            string text = "", url = "";
            Within(9000, () =>
            {
                AutomationElement root = AutomationElement.FromHandle(h); object p;
                for (int i = 0; i < 6 && text.Trim().Length < 40; i++)
                {
                    if (i > 0) Thread.Sleep(450);
                    foreach (AutomationElement d in root.FindAll(TreeScope.Descendants, new AndCondition(OnScreen, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Document))))
                    {
                        if (d.TryGetCurrentPattern(TextPattern.Pattern, out p)) { string t = ((TextPattern)p).DocumentRange.GetText(most * 2); if (t.Length > text.Length) text = t; }
                        if (url == "" && d.TryGetCurrentPattern(ValuePattern.Pattern, out p)) { string v = ((ValuePattern)p).Current.Value ?? ""; if (v.StartsWith("http")) url = v; }
                    }
                }
            });
            if (text.Trim().Length < 40) Within(6000, () => { text = string.Join("\n", Scan(h, true, ControlType.Text).Select(t => t.Name)); });
            text = Regex.Replace(Regex.Replace(text.Replace('\uFFFC', ' '), @"[ \t\u00a0]+", " "), @"\s*\n\s*", "\n").Trim();
            return "Title: " + Tidy(Pc.Describe(h).Title, 160) + (url == "" ? "" : "\nAddress: " + Tidy(url, 400)) + "\n\n" + (text.Length > most ? text.Substring(0, most) + "\n[The page goes on.]" : text);
        }

        /// <summary>The page's links that lead somewhere else, in order, once each.</summary>
        public static List<Found> Links(IntPtr h, bool away)
        {
            var list = new List<Found>(); List<Thing> links = null; Within(9000, () => links = Scan(h, true, ControlType.Hyperlink)); if (links == null) return list;
            string here = ""; Within(2000, () => here = Host(Address(h)));
            foreach (Thing t in links)
            {
                string url = Direct(t.Value), host = Host(url); if (host == "" || url.Length >= 2000 || (away && (Same(host, here) || Same(host, "duckduckgo.com") || Same(host, "bing.com") || Same(host, "google.com") && url.Contains("/search")))) continue;
                Found old = list.FirstOrDefault(f => f.Url.Split('#')[0].TrimEnd('/') == url.Split('#')[0].TrimEnd('/'));
                bool named = !Regex.IsMatch(t.Name, @"^(?:https?://|www\.)|\s[›>]\s|^\S+\.\w{2,}(?:/\S*)?$");
                if (old != null) old.Times++; if (old == null) list.Add(new Found { Url = url, Title = t.Name, Times = 1, At = t.At }); else if (named && (Regex.IsMatch(old.Title, @"^(?:https?://|www\.)|\s[›>]\s|^\S+\.\w{2,}(?:/\S*)?$") || t.Name.Length > old.Title.Length && old.Title.Length < 25)) old.Title = t.Name;
            }
            return list;
        }

        static bool Same(string a, string b) { Func<string, string> top = x => { string[] p = x.Split('.'); return p.Length <= 2 ? x : string.Join(".", p.Skip(p.Length - 2)); }; return a != "" && b != "" && (a == b || a.EndsWith("." + b) || b.EndsWith("." + a) || top(a) == top(b) && top(a).Length > 6); }
        public static string Host(string url) { Uri u; return Uri.TryCreate(url, UriKind.Absolute, out u) && (u.Scheme == "http" || u.Scheme == "https") ? u.Host.ToLowerInvariant().Replace("www.", "") : ""; }

        /// <summary>Search pages wrap their links in an address of their own: the real one.</summary>
        public static string Direct(string url)
        {
            Match m = Regex.Match(url ?? "", @"[?&](?:uddg|url|q)=(https?%3A[^&]+)", RegexOptions.IgnoreCase); if (m.Success) return Uri.UnescapeDataString(m.Groups[1].Value);
            m = Regex.Match(url ?? "", @"bing\.com/ck/a\?.*[?&]u=a1([\w-]+)");
            if (m.Success) try { string b = m.Groups[1].Value.Replace('-', '+').Replace('_', '/'); return Encoding.UTF8.GetString(Convert.FromBase64String(b.PadRight((b.Length + 3) / 4 * 4, '='))); } catch (FormatException) { }
            return url ?? "";
        }

        static string Address(IntPtr h)
        {
            object p; foreach (AutomationElement d in AutomationElement.FromHandle(h).FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Document)))
                if (d.TryGetCurrentPattern(ValuePattern.Pattern, out p)) { string v = ((ValuePattern)p).Current.Value ?? ""; if (v.StartsWith("http")) return v; }
            return "";
        }

        /// <summary>The program that opens websites on this computer.</summary>
        public static string BrowserExe()
        {
            try
            {
                string id = Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice", "ProgId", null) as string;
                string cmd = Registry.GetValue(@"HKEY_CLASSES_ROOT\" + id + @"\shell\open\command", "", null) as string; Match m = Regex.Match(cmd ?? "", "^\"?([^\"]+?\\.exe)", RegexOptions.IgnoreCase);
                return m.Success && File.Exists(m.Groups[1].Value) ? m.Groups[1].Value : null;
            }
            catch (Exception) { return null; }
        }

        static IntPtr mine; static string mineTitle = "";
        /// <summary>Extra words for the browser (tests use their own empty profile).</summary>
        public static string BrowserArgs = Environment.GetEnvironmentVariable("LUMISK_BROWSER_ARGS") ?? "";   // for tests: a profile of its own

        /// <summary>Lumisk's own browser: a profile of its own, so your tabs, history and sign-ins are never touched.
        /// Edge opens it InPrivate (a new Edge profile would sign itself in to your Microsoft account), so nothing is kept.</summary>
        public static string OwnArgs(string browser)
        {
            if (BrowserArgs != "") return BrowserArgs;
            string name = (browser ?? "").ToLowerInvariant(); if (name != "msedge" && name != "chrome" && name != "brave" && name != "vivaldi") return "";
            string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Lumisk", "Browser");
            try { Directory.CreateDirectory(dir); } catch (Exception) { return ""; }
            return "--user-data-dir=\"" + dir + "\" --no-first-run --no-default-browser-check --disable-sync" + (name == "msedge" ? " --inprivate" : "");
        }

        /// <summary>"open your browser": Lumisk's own window, at a page if one is given.</summary>
        public static void OpenOwn(string url)
        {
            string exe = BrowserExe(); string name = exe == null ? "" : Path.GetFileNameWithoutExtension(exe);
            if (exe == null || !IsBrowser(name)) { Pc.OpenUrl(url); return; }
            Process.Start(new ProcessStartInfo(exe, OwnArgs(name) + (name == "firefox" ? " -new-window" : " --new-window") + " \"" + url + "\"") { UseShellExecute = true });
        }

        /// <summary>Open an address in a browser window of its own, so none of your tabs are touched. The last one is closed, unless you've used it since.</summary>
        public static IntPtr OpenWindow(string url, Func<IntPtr, bool> ready, int seconds = 15)
        {
            if (!Regex.IsMatch(url, @"^https?://[^\s""]+$", RegexOptions.IgnoreCase)) throw new Problem("That isn't a web address.");
            string exe = BrowserExe(); if (exe == null || !IsBrowser(Path.GetFileNameWithoutExtension(exe))) { Pc.OpenUrl(url); Settle(6000); Window b = Browser(); return b == null ? IntPtr.Zero : b.Handle; }
            string name = Path.GetFileNameWithoutExtension(exe); IntPtr old = mine != IntPtr.Zero && mineTitle != "" && Pc.Describe(mine).Title == mineTitle ? mine : IntPtr.Zero;
            var before = new HashSet<IntPtr>(Pc.Windows().Select(w => w.Handle));
            Process.Start(new ProcessStartInfo(exe, OwnArgs(name) + (name == "firefox" ? " -new-window" : " --new-window") + " \"" + url + "\"") { UseShellExecute = true });   // through Windows, so it doesn't inherit Link's hidden window and pipes
            IntPtr h = IntPtr.Zero; bool seen = false; DateTime there = DateTime.UtcNow;
            for (DateTime until = DateTime.UtcNow.AddSeconds(seconds); DateTime.UtcNow < until; Thread.Sleep(200))
            {
                // While it starts, a browser can show one window and then replace it with another: look at every new one.
                List<IntPtr> fresh = Pc.Windows().Where(w => !before.Contains(w.Handle) && w.Process.Equals(name, StringComparison.OrdinalIgnoreCase)).Select(w => w.Handle).ToList();
                if (fresh.Count == 0) { if (seen && DateTime.UtcNow > there.AddSeconds(4)) { mine = IntPtr.Zero; throw new Problem("The browser window was closed."); } continue; }   // you closed it: that's a no
                there = DateTime.UtcNow;
                if (!fresh.Contains(h)) h = fresh[0];
                if (!seen) { seen = true; if (old != IntPtr.Zero) Pc.Ask(old); DateTime atLeast = DateTime.UtcNow.AddSeconds(seconds / 2); if (until < atLeast) until = atLeast; }   // the old one goes once the new one is there, so the browser itself never stops
                IntPtr done = fresh.FirstOrDefault(ready); if (done != IntPtr.Zero) { h = done; break; }
            }
            mine = h; mineTitle = h == IntPtr.Zero ? "" : Pc.Describe(h).Title; return h;
        }

        /// <summary>Can this computer reach that site right now? Behind a proxy it can't be told from here, so that counts as yes.</summary>
        static bool Online(string host)
        {
            var site = new Uri("https://" + host + "/");
            try { if (!System.Net.WebRequest.GetSystemWebProxy().IsBypassed(site)) return true; } catch (Exception) { return true; }
            for (int i = 0; i < 2; i++)
            {
                try { using (var c = new System.Net.Sockets.TcpClient()) if (c.ConnectAsync(host, 443).Wait(4000)) return true; }
                catch (Exception) { Thread.Sleep(1500); }   // a Wi-Fi that is just coming back gets a second look
            }
            return false;
        }

        /// <summary>Look something up in your own browser, where you can watch, and read what came up.</summary>
        public static List<Found> Search(string query, out string page)
        {
            // A result is there twice, as its title and as its address. Links that are there once are the search page's own menu.
            List<Found> all = new List<Found>(), found = all;
            if (!Online("duckduckgo.com")) throw new Problem("There's no internet connection right now.");
            IntPtr h = OpenWindow("https://duckduckgo.com/?q=" + Uri.EscapeDataString(query) + "&ia=web", x => { all = Links(x, true); found = all.Where(f => f.Times > 1).ToList(); return found.Count >= 5; }, 36);   // a browser that was closed can take its time to start
            if (h == IntPtr.Zero) throw new Problem("The browser didn't open.");
            if (found.Count == 0 && all.Count > 8) found = all;
            page = Page(h, 5000); return found.Take(12).ToList();
        }

        // ------------------------------------------------------------------ for Lumisk Link: one JSON line in, one out
        static double scale = 1; static Point corner;

        static object Shot()
        {
            Rectangle r = System.Windows.Forms.Screen.FromHandle(Pc.GetForegroundWindow()).Bounds; scale = Math.Min(1, 1280.0 / r.Width); corner = r.Location;
            using (Bitmap b = Eyes.Grab(r)) return new { mime = "image/jpeg", data = Convert.ToBase64String(Eyes.Jpeg(b, 1280, 74)), width = (int)(r.Width * scale), height = (int)(r.Height * scale) };
        }

        static IntPtr Target(IDictionary<string, object> a)
        {
            string name = Json.Str(a, "window"); if (name == "") return Pc.GetForegroundWindow();
            Window w = Pc.FindWindow(name) ?? Pc.Windows().FirstOrDefault(x => x.Title.IndexOf(name, StringComparison.OrdinalIgnoreCase) >= 0); if (w == null) throw new Problem("No window called \"" + name + "\" is open."); return w.Handle;
        }

        static Dictionary<string, object> Do(IDictionary<string, object> a)
        {
            string what = Json.Str(a, "do"), on = Json.Str(a, "on"), text = Json.Str(a, "text"), said = ""; bool sure = Json.Str(a, "sure") == "True", look = false; object image = null; IntPtr h = IntPtr.Zero;
            var more = new Dictionary<string, object>();
            switch (what)
            {
                case "ping": said = "ready"; break;
                case "see": said = Tell(Target(a), Json.Str(a, "find")); break;
                case "page": h = Target(a); if (Json.Str(a, "window") == "" && !IsBrowser(Pc.Describe(h).Process)) { Window b = Browser(); if (b != null) h = b.Handle; } said = Page(h); break;
                case "press": h = Target(a); said = "Pressed \"" + Press(on, h, sure, Json.Str(a, "double") == "true", Json.Str(a, "button") == "right") + "\"."; look = true; break;
                case "fill": h = Target(a); said = "Filled in \"" + Fill(on, text, h, Json.Str(a, "enter") == "true", sure) + "\"" + (Json.Str(a, "enter") == "true" ? " and pressed Enter." : "."); look = true; break;
                case "type": Type(text, sure); if (Json.Str(a, "enter") == "true") { Thread.Sleep(120); Keys("enter", sure); } said = "Typed " + text.Length + " characters."; look = Json.Str(a, "enter") == "true"; break;
                case "keys": Keys(text, sure); said = "Pressed " + text + "."; look = true; break;
                case "scroll": double pages; if (!double.TryParse(Json.Str(a, "pages"), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out pages)) pages = 1; Scroll(Target(a), Json.Str(a, "to"), Math.Min(20, pages)); said = "Scrolled."; look = true; break;
                case "click":
                    int x = (int)(corner.X + Convert.ToDouble(a["x"]) / scale), y = (int)(corner.Y + Convert.ToDouble(a["y"]) / scale);
                    ClickAt(x, y, Json.Str(a, "button") == "right", Json.Str(a, "double") == "true", sure); said = "Clicked."; look = true; break;
                case "screen": image = Shot(); said = "Screenshot taken. Click positions refer to this image."; break;
                case "windows": said = string.Join("\n", Pc.Windows().Select(w => w.Process + ": " + w.Title)); if (said == "") said = "No open windows."; break;
                case "focus": h = Target(new Dictionary<string, object> { { "window", Json.Str(a, "title") } }); Pc.Front(h); said = "It's in front."; look = true; break;
                case "open":
                    string target = Json.Str(a, "target"); IntPtr was = Pc.GetForegroundWindow(); string name = target;
                    if (Regex.IsMatch(target, "^https?://", RegexOptions.IgnoreCase)) Pc.OpenUrl(target); else if (Json.Str(a, "exact") == "True") Pc.OpenExact(target); else { name = Pc.Open(target); if (name == null) throw new Problem("I couldn't find an app or site called \"" + target + "\"."); }
                    for (int i = 0; i < 40 && Pc.GetForegroundWindow() == was; i++) Thread.Sleep(150);
                    said = "Opened " + name + "."; look = true; break;
                case "search":
                    string page; List<Found> found = Search(text, out page); more["results"] = found.Select(f => new { title = f.Title, url = f.Url }).ToArray(); more["page"] = page; said = found.Count + " results."; break;
                default: throw new Problem("I don't know how to " + what + ".");
            }
            if (look) { Settle(what == "open" ? 7000 : 3500); try { said += "\n\nNow on the screen:\n" + Tell(Pc.GetForegroundWindow()); } catch (Problem p) { said += " " + p.Message; } }
            more["ok"] = true; more["output"] = said; if (image != null) more["image"] = image; return more;
        }

        static DateTime settingsAt;

        public static string Answer(string line)
        {
            if (DateTime.UtcNow - settingsAt > TimeSpan.FromSeconds(10)) { settingsAt = DateTime.UtcNow; Pointer.On = Store.Load().Pointer; }   // turned off in the app's menu
            IDictionary<string, object> a = Json.Read(line), r;
            lock (one)
                try { r = Do(a); }
                catch (NeedsOk n) { r = new Dictionary<string, object> { { "ok", false }, { "needs_ok", n.Message }, { "output", "Not done yet: it needs a yes." } }; }
                catch (Problem p) { r = new Dictionary<string, object> { { "ok", false }, { "output", p.Message } }; }
                catch (Exception e) { r = new Dictionary<string, object> { { "ok", false }, { "output", "That didn't work (" + e.GetType().Name + ")." } }; }
            r["id"] = Json.Str(a, "id"); return Json.Write(r);
        }
    }

    static class HandsProgram
    {
        [DllImport("user32.dll")] internal static extern bool SetProcessDPIAware();

        [MTAThread]
        static void Main()
        {
            SetProcessDPIAware(); var utf8 = new UTF8Encoding(false);
            using (var input = new StreamReader(Console.OpenStandardInput(), utf8)) using (var output = new StreamWriter(Console.OpenStandardOutput(), utf8) { AutoFlush = true })
            { string line; while ((line = input.ReadLine()) != null) if (line.Trim() != "") output.WriteLine(Hands.Answer(line)); }
        }
    }
}
