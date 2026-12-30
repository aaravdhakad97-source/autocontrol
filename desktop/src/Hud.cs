// What you see: a small plain panel at the bottom of the screen while Lumisk listens, thinks, speaks or asks. Five bars
// move with the real sound (your voice, then Lumisk's), next to the words. Longer work gets a short list of steps at the
// side. It never takes the keyboard focus, so typing still goes to your app.
// Colours follow DESIGN.md ("Lamplight"); with Windows' animation effects off, nothing moves by itself.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Timer = System.Windows.Forms.Timer;

namespace Lumisk
{
    public enum Mood { Hidden, Listening, Thinking, Speaking, Asking, Looking, Working }

    public static class Look
    {
        public static readonly Color Panel = ColorTranslator.FromHtml("#161615"), Raised = ColorTranslator.FromHtml("#292826"), Line = ColorTranslator.FromHtml("#45433f");
        public static readonly Color Paper = ColorTranslator.FromHtml("#edebe5"), Muted = ColorTranslator.FromHtml("#9b9993"), Gold = ColorTranslator.FromHtml("#e9b44c"), Ink = ColorTranslator.FromHtml("#111110");

        /// <summary>Lumisk's mark: five rounded bars, like the ones in the panel.</summary>
        public static void Mark(Graphics g, RectangleF r, Color c)
        {
            g.SmoothingMode = SmoothingMode.AntiAlias; float w = r.Width, cx = r.X + w / 2, cy = r.Y + r.Height / 2; float[] tall = { 0.16f, 0.32f, 0.44f, 0.32f, 0.16f };
            using (var p = new Pen(c, w * 0.12f) { StartCap = LineCap.Round, EndCap = LineCap.Round }) for (int i = 0; i < 5; i++) { float x = cx + (i - 2) * w * 0.21f, h = tall[i] * w * 0.86f; g.DrawLine(p, x, cy - h, x, cy + h); }
        }

        public static Icon TrayIcon(bool on)
        {
            using (var b = new Bitmap(32, 32)) { using (Graphics g = Graphics.FromImage(b)) Mark(g, new RectangleF(1, 1, 30, 30), on ? Gold : Muted); return Icon.FromHandle(b.GetHicon()); }
        }
    }

    public class Hud : Form
    {
        class Word { public string Text; public double Born; public float X, W; public int Line; }

        Mood mood = Mood.Hidden;
        string label = "", chip = "", job = "";
        List<Word> words = new List<Word>(); int lines; string said = "";
        // A long answer: the panel shows `lines` of its `total` lines from `first`. It starts at the top, follows the voice
        // as it reads, and the mouse wheel scrolls it. Live speech (streaming) keeps its newest words in view instead.
        int first, total, reading; bool streaming; double scrolledAt = -99;
        readonly float[] wave = new float[8];  // how loud it was, newest first
        float level, target, open, spin; double lastWave;
        int dots, dotsOf; Bitmap picture; bool live;
        Mission mission; int missionSeen = -1; double missionAt; bool folded;
        readonly float s;                      // 1.25 on a 125% screen
        readonly bool still;                   // Windows' "Animation effects" is off
        readonly Stopwatch time = Stopwatch.StartNew();
        readonly Timer clock = new Timer { Interval = 30 }, hide = new Timer();
        readonly Font small, body, strong;
        readonly Meter voice = new Meter();
        Rectangle yes, no; bool overYes, overNo; string yesText = "Yes, do it", noText = "No";
        IntPtr screen, memory, dib; Bitmap canvas, back; Graphics g; bool wasDocked;
        public event Action<bool> Clicked;     // Allow / No
        public event Action Dismissed;         // clicked anywhere else

        [StructLayout(LayoutKind.Sequential)] struct Pt { public int X, Y; public Pt(int x, int y) { X = x; Y = y; } }
        [StructLayout(LayoutKind.Sequential, Pack = 1)] struct Blend { public byte Op, Flags, Alpha, Format; }
        [StructLayout(LayoutKind.Sequential)] struct Info { public int Size, Width, Height; public short Planes, Bits; public int Compression, ImageSize, X, Y, Used, Important; }
        [DllImport("user32.dll")] static extern bool UpdateLayeredWindow(IntPtr h, IntPtr dst, ref Pt at, ref Pt size, IntPtr src, ref Pt from, int key, ref Blend b, int flags);
        [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr h);
        [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr h, IntPtr dc);
        [DllImport("user32.dll")] static extern bool SetWindowDisplayAffinity(IntPtr h, int how);
        [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
        [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
        [DllImport("gdi32.dll")] static extern IntPtr CreateDIBSection(IntPtr dc, ref Info i, int usage, out IntPtr bits, IntPtr section, int offset);
        [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr o);
        [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr o);
        [DllImport("user32.dll")] static extern bool SystemParametersInfo(int action, int p, out bool value, int f);

        public Hud()
        {
            FormBorderStyle = FormBorderStyle.None; ShowInTaskbar = false; TopMost = true; StartPosition = FormStartPosition.Manual;
            Text = "Lumisk"; AccessibleName = "Lumisk"; AccessibleRole = AccessibleRole.Alert;
            using (Graphics x = CreateGraphics()) s = x.DpiX / 96f;
            bool on; still = SystemParametersInfo(0x1042, 0, out on, 0) && !on;
            small = new Font("Segoe UI", 9f); body = new Font("Segoe UI", 12f); strong = new Font("Segoe UI Semibold", 9.75f);
            clock.Tick += (o, e) => Frame();
            hide.Tick += (o, e) => { hide.Stop(); Put(Mood.Hidden, "", ""); };
        }

        int P(float px) { return (int)Math.Round(px * s); }
        double T { get { return time.Elapsed.TotalSeconds; } }
        protected override bool ShowWithoutActivation { get { return true; } }
        protected override CreateParams CreateParams { get { CreateParams c = base.CreateParams; c.ExStyle |= 0x08000000 | 0x80 | 0x8 | 0x80000; return c; } }  // never focused, not in Alt+Tab, on top, see-through

        public Mood Now { get { return mood; } }
        /// <summary>The two buttons while it asks (null: "Yes, do it" and "No").</summary>
        public void Answers(string yesLabel, string noLabel) { yesText = yesLabel ?? "Yes, do it"; noText = noLabel ?? "No"; }
        public string Caption { get { return said; } }
        /// <summary>How loud the microphone is right now (0 to 1): the bars follow it.</summary>
        public void Loudness(float l) { if (mood == Mood.Listening) target = Math.Max(target, l); }
        /// <summary>A small note at the top right: "Your voice", "Screen", "Camera on".</summary>
        public void Chip(string text) { chip = text ?? ""; }
        /// <summary>Teaching: how many times it has been said.</summary>
        public void Progress(int done, int of) { dots = done; dotsOf = of; }
        /// <summary>What it's doing in the background: a line under the panel, or a panel of its own at the side.</summary>
        public void Job(string text) { bool was = job != ""; job = text ?? ""; if (job == "") mission = null; if (mood == Mood.Hidden || mood == Mood.Working) Put(Mood.Hidden, "", ""); else if (was != (job != "")) Arrange(); }
        /// <summary>The steps and pages of the work that's going on, for that side panel.</summary>
        public void Follow(Mission m) { mission = m; missionSeen = -1; folded = false; }
        /// <summary>What it's looking at. live: straight from the camera.</summary>
        public void Picture(Bitmap b, bool isLive = false) { if (picture != null) picture.Dispose(); picture = b; live = isLive; if (mood != Mood.Hidden) Arrange(); }
        /// <summary>Leave the panel out of pictures of the screen.</summary>
        public bool Unseen(bool on) { return SetWindowDisplayAffinity(Handle, on ? 0x11 : 0); }

        /// <summary>Change what the panel shows. hideAfter: seconds until it goes away by itself (0 = stays). arriving: more words are coming.</summary>
        public void Put(Mood m, string status, string text, double hideAfter = 0, bool arriving = false)
        {
            hide.Stop();
            if (m == Mood.Hidden && job != "") { m = Mood.Working; status = "Working"; text = job; }
            bool changed = mood != m; mood = m;
            if (m == Mood.Hidden) { clock.Interval = 15; return; }   // Frame fades it out
            label = status ?? "";
            if (changed) { dotsOf = m == Mood.Listening ? dotsOf : 0; if (m != Mood.Listening) target = 0; if (m == Mood.Listening || m == Mood.Working) { chip = ""; Picture(null); } }
            streaming = arriving && m == Mood.Listening;
            Words(text ?? ""); AccessibleDescription = text;
            Arrange();
            if (!Visible) { open = 0; Show(); }
            clock.Interval = m == Mood.Working ? 90 : 30; clock.Start();   // the side panel may stay for minutes: let the work have the processor
            if (hideAfter > 0) { hide.Interval = (int)(hideAfter * 1000); hide.Start(); }
        }

        /// <summary>Keep the words already shown, and let only the new ones appear.</summary>
        void Words(string text)
        {
            if (text == said) return; said = text;
            string[] parts = Regex.Replace(text, @"[ \t]*\n\s*", " \n ").Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
            if (parts.Length > (streaming ? 90 : 1500)) parts = streaming ? parts.Skip(parts.Length - 90).ToArray() : parts.Take(1500).ToArray();
            var next = new List<Word>(); int same = 0; double born = T;
            while (same < parts.Length && same < words.Count && Commands.Key(parts[same]) == Commands.Key(words[same].Text)) same++;
            for (int i = 0; i < parts.Length; i++) next.Add(new Word { Text = parts[i], Born = i < same ? words[i].Born : born + Math.Min(0.6, (i - same) * 0.035) });
            if (same < words.Count || same == 0) { first = 0; reading = 0; scrolledAt = -99; }   // something new: from its top
            words = next;
        }

        public string Scroll { get { return first + "/" + total + "/" + lines; } }   // for the tests
        bool Scrolls { get { return !Docked && mood != Mood.Asking && !streaming && total > lines; } }

        /// <summary>Where the voice is: the words it has just said. The panel scrolls along unless you scrolled it yourself.</summary>
        public void Reading(string spoken)
        {
            if (!Scrolls || T - scrolledAt < 6) return;
            string[] last = Regex.Split(spoken ?? "", @"\s+").Where(x => Commands.Key(x) != "").Select(x => Commands.Key(x)).ToArray();
            if (last.Length == 0) return; last = last.Skip(Math.Max(0, last.Length - 3)).ToArray();
            for (int i = reading; i + last.Length <= words.Count; i++)   // only forward: the voice never goes back
            {
                int k = 0, j = i; while (k < last.Length && j < words.Count) { if (words[j].Text == "\n") { j++; continue; } if (Commands.Key(words[j].Text) != last[k]) break; k++; j++; }
                if (k < last.Length) continue;
                reading = i; int want = Math.Max(0, Math.Min(total - lines, words[i].Line - 1));
                if (want != first) { first = want; clock.Start(); }
                return;
            }
        }

        protected override void OnMouseWheel(MouseEventArgs e)
        {
            if (!Scrolls) return;
            first = Math.Max(0, Math.Min(total - lines, first - Math.Sign(e.Delta) * 2)); scrolledAt = T; clock.Start();
        }

        // Sizes at 100%: room for the shadow, space inside the panel, where the words start, and how tall a line is.
        const int Edge = 22, Pad = 20, Left0 = 70, Tall = 25, Shot = 150, MostRows = 7;
        bool Docked { get { return mood == Mood.Working; } }
        bool Full { get { return Docked && mission != null && !folded && (mission.Count > 0 || mission.HasSites); } }

        void Arrange()
        {
            bool docked = Docked, full = Full; int width = P(docked ? 340 : 480), room = docked ? width - P(64) : width - P(Left0 + Pad), most = mood == Mood.Asking ? 8 : docked ? 1 : streaming ? 4 : 8;
            float space = 0, x = 0; int line = 0; Font font = docked ? small : body;
            using (var one = new Bitmap(1, 1)) using (Graphics m = Graphics.FromImage(one))
            {
                m.TextRenderingHint = TextRenderingHint.AntiAliasGridFit; space = font.Size * s * 0.36f;
                foreach (Word w in words)
                {
                    if (w.Text == "\n") { line++; x = 0; w.W = 0; w.Line = line; continue; }
                    w.W = m.MeasureString(w.Text, font, 9999, StringFormat.GenericTypographic).Width;
                    if (x > 0 && x + w.W > room) { line++; x = 0; }
                    w.X = x; w.Line = line; x += w.W + space;
                }
            }
            lines = total = words.Count == 0 ? 0 : line + 1;
            bool cutShort = mood == Mood.Asking && lines > most; if (cutShort) chip = "Shortened"; else if (chip == "Shortened") chip = "";   // you should know there's more to it
            if (lines > most) { first = docked || mood == Mood.Asking ? 0 : streaming ? lines - most : Math.Max(0, Math.Min(lines - most, first)); lines = most; }   // live speech: its newest words; an answer: from the top
            else first = 0;
            int height = full ? P(48) + Math.Min(MostRows, mission.Count) * P(24) + (mission.HasSites ? P(24) : 0) + P(10)
                : docked ? P(46) : P(16) + (lines == 0 ? P(30) : P(20) + lines * P(Tall)) + P(16) + (picture != null ? P(Shot + 12) : 0) + (mood == Mood.Asking ? P(48) : 0) + (job != "" ? P(24) : 0);
            Rectangle area = Screen.PrimaryScreen.WorkingArea; int e = P(Edge);
            var to = new Rectangle(docked ? area.Right - width - P(16) - e : area.Left + (area.Width - width) / 2 - e, area.Bottom - height - P(20) - e, width + 2 * e, height + 2 * e);
            if (canvas == null || to.Size != canvas.Size || docked != wasDocked) { wasDocked = docked; Canvas(to.Size); }
            Bounds = to;
            int y = e + height - P(16 + 36) - (job != "" ? P(24) : 0), left = e + P(Left0);
            yes = new Rectangle(left, y, P(104), P(36)); no = new Rectangle(left + P(112), y, P(72), P(36));
        }

        void Canvas(Size size)
        {
            Free();
            screen = GetDC(IntPtr.Zero); memory = CreateCompatibleDC(screen); IntPtr bits;
            var i = new Info { Size = 40, Width = size.Width, Height = -size.Height, Planes = 1, Bits = 32 };
            dib = CreateDIBSection(memory, ref i, 0, out bits, IntPtr.Zero, 0); SelectObject(memory, dib);
            canvas = new Bitmap(size.Width, size.Height, size.Width * 4, PixelFormat.Format32bppPArgb, bits); g = Graphics.FromImage(canvas);
            back = Back(size);
        }

        void Free() { if (canvas == null) return; g.Dispose(); canvas.Dispose(); back.Dispose(); DeleteDC(memory); DeleteObject(dib); ReleaseDC(IntPtr.Zero, screen); canvas = null; }
        protected override void Dispose(bool all) { clock.Stop(); Free(); base.Dispose(all); }

        static GraphicsPath Round(RectangleF r, float radius)
        {
            var p = new GraphicsPath(); float d = Math.Min(radius * 2, Math.Min(r.Width, r.Height));
            p.AddArc(r.X, r.Y, d, d, 180, 90); p.AddArc(r.Right - d, r.Y, d, d, 270, 90); p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90); p.AddArc(r.X, r.Bottom - d, d, d, 90, 90); p.CloseFigure();
            return p;
        }

        /// <summary>Everything that never moves, drawn once per size: a soft shadow and a plain rounded panel.</summary>
        Bitmap Back(Size size)
        {
            var b = new Bitmap(size.Width, size.Height, PixelFormat.Format32bppPArgb); int e = P(Edge); float round = P(wasDocked ? 14 : 20);
            using (Graphics x = Graphics.FromImage(b))
            {
                x.SmoothingMode = SmoothingMode.AntiAlias; var r = new RectangleF(e, e, size.Width - 2 * e - 1, size.Height - 2 * e - 1);
                for (int i = e - 2; i > 0; i -= 2) using (var p = Round(RectangleF.Inflate(new RectangleF(r.X, r.Y + P(4), r.Width, r.Height), i, i), round + i)) using (var f = new SolidBrush(Color.FromArgb((int)(1 + 6 * Math.Pow(1 - i / (float)e, 2)), 0, 0, 0))) x.FillPath(f, p);
                using (var p = Round(r, round)) { using (var f = new SolidBrush(Look.Panel)) x.FillPath(f, p); using (var line = new Pen(Look.Raised, Math.Max(1, s))) x.DrawPath(line, p); }
            }
            return b;
        }

        // ------------------------------------------------------------------ every frame
        void Frame()
        {
            bool gone = mood == Mood.Hidden; open += ((gone ? 0 : 1) - open) * (still ? 1 : gone ? 0.42f : 0.3f);
            if (gone && open < 0.03f) { clock.Stop(); open = 0; if (Visible) Hide(); words.Clear(); said = ""; Picture(null); chip = ""; dotsOf = 0; return; }
            if (canvas == null) return;
            if (Docked && mission != null && mission.Version != missionSeen && T - missionAt > 0.25) { missionSeen = mission.Version; missionAt = T; Arrange(); }
            if (mood == Mood.Speaking) target = Math.Max(target, Math.Min(1, voice.Now * 2.2f));
            level += (target - level) * 0.42f; target *= 0.8f;
            if (T - lastWave > 0.045) { lastWave = T; Array.Copy(wave, 0, wave, 1, wave.Length - 1); wave[0] = level; }
            if (!still) spin += 11;
            Draw(g);
            var at = new Pt(Left, Top + (int)((1 - open) * P(8))); var size = new Pt(canvas.Width, canvas.Height); var zero = new Pt(0, 0);
            var blend = new Blend { Alpha = (byte)(255 * Math.Min(1, open)), Format = 1 }; g.Flush(FlushIntention.Sync);
            UpdateLayeredWindow(Handle, screen, ref at, ref size, memory, ref zero, 0, ref blend, 2);
        }

        static Color Fade(Color c, double a) { return Color.FromArgb((int)(255 * Math.Max(0, Math.Min(1, a))), c); }
        static readonly Color Alert = Color.FromArgb(236, 112, 84);

        void Say(Graphics g, string text, Font font, Color c, float x, float y) { using (var b = new SolidBrush(c)) g.DrawString(text, font, b, x, y, StringFormat.GenericTypographic); }
        float Wide(Graphics g, string text, Font font) { return g.MeasureString(text, font, 9999, StringFormat.GenericTypographic).Width; }
        void Fit(Graphics g, string text, Font font, Color c, RectangleF r) { using (var b = new SolidBrush(c)) using (var f = new StringFormat(StringFormat.GenericTypographic) { Trimming = StringTrimming.EllipsisCharacter, FormatFlags = StringFormatFlags.NoWrap }) g.DrawString(text, font, b, r, f); }

        public void Draw(Graphics g)
        {
            g.CompositingMode = CompositingMode.SourceCopy; g.DrawImageUnscaled(back, 0, 0); g.CompositingMode = CompositingMode.SourceOver;
            g.SmoothingMode = SmoothingMode.AntiAlias; g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            int e = P(Edge), w = canvas.Width - 2 * e, h = canvas.Height - 2 * e;
            if (Docked)
            {
                if (Full) Follow(g, e, w); else { Tick(g, Mission.State.Going, e + P(24), e + h / 2f); Lines(g, e + P(44), e + P(15), small, P(17)); }
                return;
            }
            float left = e + P(Left0), y = e + P(16), right = e + w - P(Pad); bool bare = lines == 0;
            Bars(g, e + P(Pad + 16), bare ? y + P(15) : y + P(20 + Tall * Math.Min(lines, 2) * 0.5f));
            if (bare) Say(g, label, body, Look.Muted, left, y + P(4)); else Say(g, label, small, Look.Muted, left, y);
            float note = y + (bare ? P(7) : 0);
            if (dotsOf > 0) for (int i = 0; i < dotsOf; i++) using (var b = new SolidBrush(i < dots ? Look.Gold : Look.Line)) g.FillEllipse(b, right - (dotsOf - i) * P(12) + P(5), note + P(5), P(7), P(7));
            else if (chip == "" && Scrolls) { string more = first + lines < total ? "Scroll for more" : "Scroll up to reread"; Say(g, first + lines < total || first > 0 ? more : "", small, Look.Muted, right - Wide(g, more, small), note); }
            else if (chip != "")
            {
                float x = right - Wide(g, chip, small); bool rec = live && picture != null || chip == "Camera on"; Say(g, chip, small, rec ? Look.Paper : Look.Muted, x, note);
                if (rec) using (var b = new SolidBrush(Alert)) g.FillEllipse(b, x - P(13), note + P(5), P(7), P(7));   // the camera is on: always shown, never hidden by an animation
            }
            y += bare ? P(30) : P(20);
            if (!bare) { Lines(g, left, y, body, P(Tall)); y += lines * P(Tall); }
            if (picture != null) See(g, new RectangleF(left, y + P(10), right - left, P(Shot)));
            if (job != "") Fit(g, job, small, Look.Muted, new RectangleF(left, e + h - P(16 + 17), right - left, P(18)));
            if (mood != Mood.Asking) return;
            Button(g, yes, yesText, overYes ? Color.White : Look.Paper, Look.Ink); Button(g, no, noText, overNo ? Look.Line : Look.Raised, Look.Paper);
        }

        /// <summary>Five bars that move with the sound: gold for your voice, white for Lumisk's. A slow ripple means it's working.</summary>
        void Bars(Graphics g, float cx, float cy)
        {
            bool sound = mood == Mood.Listening || mood == Mood.Speaking, busy = mood == Mood.Thinking || mood == Mood.Looking;
            using (var p = new Pen(mood == Mood.Speaking ? Look.Paper : Look.Gold, 4 * s) { StartCap = LineCap.Round, EndCap = LineCap.Round })
                for (int i = 0; i < 5; i++)
                {
                    int far = Math.Abs(i - 2); float v = sound ? wave[far * 2] * (1 - far * 0.2f) : busy ? still ? 0.3f : 0.2f + 0.2f * (float)Math.Sin(T * 5 - i * 0.9) : 0.12f, half = P(1) + Math.Min(1, v) * P(12), x = cx + (i - 2) * 7.5f * s;
                    g.DrawLine(p, x, cy - half, x, cy + half);
                }
        }

        // ------------------------------------------------------------------ the side panel for longer work
        void Follow(Graphics g, int e, int w)
        {
            Mission m = mission; float x = e + P(24), text = e + P(44), y = e + P(14), right = e + w - P(18); var going = DateTime.UtcNow - m.Began; string clockText = (int)going.TotalMinutes + ":" + going.Seconds.ToString("00");
            float cw = Wide(g, clockText, small); Fit(g, m.Title, strong, Look.Paper, new RectangleF(e + P(18), y, right - cw - P(12) - e - P(18), P(20))); Say(g, clockText, small, Look.Muted, right - cw, y + P(1)); y += P(32);
            foreach (Mission.Row r in m.Rows(MostRows)) { Tick(g, r.Now, x, y + P(9)); Fit(g, r.Text, small, r.Now == Mission.State.Going ? Look.Paper : Look.Muted, new RectangleF(text, y, right - text, P(18))); y += P(24); }
            if (!m.HasSites) return;
            List<Mission.Site> sites = m.Sites(); int read = sites.Count(q => q.Now == Mission.State.Done);
            Fit(g, "Read " + read + " of " + sites.Count + (sites.Count == 1 ? " page" : " pages"), small, Look.Muted, new RectangleF(text, y, right - text, P(18)));
        }

        /// <summary>One step's mark: a tick, a cross, a turning arc, or a quiet dot for what's still to come.</summary>
        void Tick(Graphics g, Mission.State now, float cx, float cy)
        {
            float n = P(4.5f);
            if (now == Mission.State.Waiting) { using (var b = new SolidBrush(Look.Line)) g.FillEllipse(b, cx - P(2.5f), cy - P(2.5f), P(5), P(5)); return; }
            using (var p = new Pen(now == Mission.State.Failed ? Alert : Look.Gold, 1.7f * s) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round })
                if (now == Mission.State.Done) g.DrawLines(p, new[] { new PointF(cx - n, cy), new PointF(cx - n * 0.2f, cy + n * 0.8f), new PointF(cx + n * 1.1f, cy - n * 0.8f) });
                else if (now == Mission.State.Failed) { g.DrawLine(p, cx - n * 0.8f, cy - n * 0.8f, cx + n * 0.8f, cy + n * 0.8f); g.DrawLine(p, cx - n * 0.8f, cy + n * 0.8f, cx + n * 0.8f, cy - n * 0.8f); }
                else g.DrawArc(p, cx - n, cy - n, n * 2, n * 2, spin * 2, 250);
        }

        /// <summary>What it's looking at.</summary>
        void See(Graphics g, RectangleF r)
        {
            float k = Math.Min(r.Width / picture.Width, r.Height / picture.Height); var at = new RectangleF(r.X, r.Y, picture.Width * k, picture.Height * k); GraphicsState was = g.Save();
            using (var p = Round(at, P(10))) { g.SetClip(p); g.InterpolationMode = InterpolationMode.Low; g.DrawImage(picture, at); g.Restore(was); using (var line = new Pen(Look.Line, Math.Max(1, s))) g.DrawPath(line, p); }
        }

        void Lines(Graphics g, float left, float top, Font font, float tall)
        {
            Color tone = mood == Mood.Working ? Look.Muted : Look.Paper;
            foreach (Word w in words)
            {
                int row = w.Line - first;
                if (row < 0 || row >= Math.Max(1, lines) || w.Text == "\n") continue;
                double age = still ? 1 : Math.Min(1, (T - w.Born) / 0.2); if (age <= 0) continue;
                using (var b = new SolidBrush(Fade(tone, age))) g.DrawString(w.Text, font, b, left + w.X, top + row * tall, StringFormat.GenericTypographic);
            }
        }

        void Button(Graphics g, Rectangle r, string text, Color fill, Color ink)
        {
            using (var p = Round(r, P(10))) using (var b = new SolidBrush(fill)) g.FillPath(b, p);
            using (var b = new SolidBrush(ink)) using (var f = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center }) g.DrawString(text, strong, b, r, f);
        }

        /// <summary>One still frame, for the tests.</summary>
        public Bitmap Snapshot(int frames) { for (int i = 0; i < frames; i++) { Application.DoEvents(); System.Threading.Thread.Sleep(15); } return new Bitmap(canvas); }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            bool a = mood == Mood.Asking && yes.Contains(e.Location), b = mood == Mood.Asking && no.Contains(e.Location);
            overYes = a; overNo = b; Cursor = a || b ? Cursors.Hand : Cursors.Default;
        }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            if (mood == Mood.Asking) { if (yes.Contains(e.Location)) Raise(true); else if (no.Contains(e.Location)) Raise(false); }
            else if (mood == Mood.Working) { folded = !folded; Arrange(); }   // the side panel folds up when it's in the way
            else if (Dismissed != null) Dismissed();
        }

        void Raise(bool answer) { if (Clicked != null) Clicked(answer); }

        // ---- the talk (Ctrl+Alt+L) and type (Ctrl+Alt+K) shortcuts live on this window
        [DllImport("user32.dll")] static extern bool RegisterHotKey(IntPtr h, int id, int mods, int vk);
        public event Action<int> HotKey;
        public void Shortcuts() { IntPtr h = Handle; RegisterHotKey(h, 1, 3, 'L'); RegisterHotKey(h, 2, 3, 'K'); }
        protected override void WndProc(ref Message m) { if (m.Msg == 0x0312 && HotKey != null) HotKey(m.WParam.ToInt32()); base.WndProc(ref m); }
    }

    /// <summary>How loud the speaker is right now, so the wave follows Lumisk's real voice.</summary>
    public class Meter
    {
        [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class Devices { }
        [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] interface IDevices { int All(); [PreserveSig] int Default(int flow, int role, out IDevice d); }
        [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] interface IDevice { [PreserveSig] int Activate(ref Guid id, int context, IntPtr p, [MarshalAs(UnmanagedType.IUnknown)] out object o); }
        [ComImport, Guid("C02216F6-8C67-4B5B-9D00-D008E73E0064"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] interface IPeak { [PreserveSig] int Get(out float v); }
        IPeak peak; DateTime opened;

        public float Now
        {
            get
            {
                try
                {
                    if (peak == null || DateTime.UtcNow - opened > TimeSpan.FromSeconds(30))
                    { IDevice d; object o; Guid id = typeof(IPeak).GUID; opened = DateTime.UtcNow; if (((IDevices)new Devices()).Default(0, 1, out d) != 0 || d.Activate(ref id, 1, IntPtr.Zero, out o) != 0) return 0; peak = (IPeak)o; }
                    float v; return peak.Get(out v) == 0 ? v : 0;
                }
                catch (Exception) { return 0; }
            }
        }
    }
    /// <summary>For when talking isn't an option: the same commands, typed.</summary>
    public class TypeBox : Form
    {
        readonly TextBox box;
        public event Action<string> Entered;
        [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr h, int attr, ref int value, int size);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr SendMessage(IntPtr h, int m, IntPtr w, string l);

        public TypeBox()
        {
            float s; using (Graphics g = CreateGraphics()) s = g.DpiX / 96f;
            Text = "Type to Lumisk"; FormBorderStyle = FormBorderStyle.None; ShowInTaskbar = false; TopMost = true; StartPosition = FormStartPosition.Manual; BackColor = Look.Panel;
            Rectangle a = Screen.PrimaryScreen.WorkingArea;
            Size = new Size((int)(460 * s), (int)(56 * s)); Location = new Point(a.Left + (a.Width - Width) / 2, a.Bottom - Height - (int)(24 * s));
            box = new TextBox { BorderStyle = BorderStyle.None, BackColor = Look.Panel, ForeColor = Look.Paper, Font = new Font("Segoe UI", 12f), AccessibleName = "Type a command for Lumisk" };
            box.SetBounds((int)(18 * s), (int)(16 * s), Width - (int)(36 * s), (int)(26 * s));
            Controls.Add(box);
            box.HandleCreated += (o, e) => SendMessage(box.Handle, 0x1501, (IntPtr)1, "Type a command, like “open Claude and type hi”");
            box.KeyDown += (o, e) =>
            {
                if (e.KeyCode == Keys.Escape) { e.SuppressKeyPress = true; Hide(); }
                if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; string t = box.Text.Trim(); Hide(); box.Clear(); if (t != "" && Entered != null) Entered(t); }
            };
            Deactivate += (o, e) => Hide();
        }

        protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); int round = 2; DwmSetWindowAttribute(Handle, 33, ref round, 4); int line = ColorTranslator.ToWin32(Look.Line); DwmSetWindowAttribute(Handle, 34, ref line, 4); }
        public void Open() { Show(); Pc.Front(Handle); Activate(); box.Focus(); }
    }
}
