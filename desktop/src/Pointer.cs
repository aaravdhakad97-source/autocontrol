// Lumisk's own pointer: a small gold arrow that glides to whatever Lumisk is about to press, with its name beside it,
// and shows a tap. Clicks and typing go straight through it to your apps, it never takes the keyboard, and it's left out
// of pictures of the screen, so the AI models never see it. Your own mouse goes back where it was after a real click.
// Colours follow DESIGN.md; with Windows' animation effects off it jumps instead of gliding.
using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;
using Timer = System.Windows.Forms.Timer;

namespace Lumisk
{
    public static class Pointer
    {
        /// <summary>Settings: show it or not (it still presses things when it's off, just without showing where).</summary>
        public static volatile bool On = true;
        static Glider form; static Thread thread; static readonly object gate = new object();
        static readonly ManualResetEvent made = new ManualResetEvent(false);

        static Glider Form()
        {
            lock (gate)
                if (thread == null)
                {
                    thread = new Thread(() => { try { form = new Glider(); IntPtr h = form.Handle; } catch (Exception) { form = null; } made.Set(); Application.Run(); }) { IsBackground = true, Name = "Lumisk pointer" };
                    thread.SetApartmentState(ApartmentState.STA); thread.Start();
                }
            made.WaitOne(3000); return form;
        }

        /// <summary>Glide to this point on the screen, with a short label, and wait until it's there (never long).</summary>
        public static void To(int x, int y, string label = "")
        {
            if (!On) return; Glider f = Form(); if (f == null) return;
            var there = new ManualResetEvent(false);
            try { f.BeginInvoke((Action)(() => f.Go(new Point(x, y), label ?? "", there))); } catch (Exception) { return; }
            there.WaitOne(700);
        }

        /// <summary>The tap: a ring where it pressed.</summary>
        public static void Tap() { Glider f = form; if (!On || f == null) return; try { f.BeginInvoke((Action)(() => f.Tap())); } catch (Exception) { } }

        /// <summary>Is this window the pointer? (A click there lands on what's under it.)</summary>
        public static bool Is(IntPtr h) { Glider f = form; return f != null && h != IntPtr.Zero && h == f.Hwnd; }

        /// <summary>Where it is now, for the tests.</summary>
        public static Point At { get { Glider f = form; return f == null ? Point.Empty : f.Tip; } }
        public static bool Showing { get { Glider f = form; return f != null && f.Shown; } }

        /// <summary>One still picture of it, for the tests.</summary>
        public static Bitmap Picture(string label, double tap) { using (var g = new Glider()) return g.Draw(label, tap); }
    }

    class Glider : Form
    {
        [StructLayout(LayoutKind.Sequential)] struct Pt { public int X, Y; public Pt(int x, int y) { X = x; Y = y; } }
        [StructLayout(LayoutKind.Sequential, Pack = 1)] struct Blend { public byte Op, Flags, Alpha, Format; }
        [DllImport("user32.dll")] static extern bool UpdateLayeredWindow(IntPtr h, IntPtr dst, ref Pt at, ref Pt size, IntPtr src, ref Pt from, int key, ref Blend b, int flags);
        [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr h);
        [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr h, IntPtr dc);
        [DllImport("user32.dll")] static extern bool SetWindowDisplayAffinity(IntPtr h, int how);
        [DllImport("user32.dll")] static extern bool SystemParametersInfo(int action, int p, out bool value, int f);
        [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
        [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
        [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr o);
        [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr o);

        readonly float s; readonly bool still; readonly Font font;
        readonly Timer clock = new Timer { Interval = 15 };
        readonly Stopwatch time = Stopwatch.StartNew();
        PointF from, to, now; double began, length, tapAt = -9, seenAt = -9; float alpha; string label = "";
        ManualResetEvent arrived; bool moving;
        public IntPtr Hwnd; public bool Shown;
        public Point Tip { get { return Point.Round(now); } }

        // At 100%: room around the tip for the tap ring (the window covers the point it presses: clicks go through it).
        const int Ring = 22, Wide = 240, Tall = 64;
        const double Linger = 1.6, FadeOut = 0.25;

        public Glider()
        {
            FormBorderStyle = FormBorderStyle.None; ShowInTaskbar = false; TopMost = true; StartPosition = FormStartPosition.Manual; Text = "";
            using (Graphics x = CreateGraphics()) s = x.DpiX / 96f;
            bool on; still = SystemParametersInfo(0x1042, 0, out on, 0) && !on;
            font = new Font("Segoe UI Semibold", 8.5f);
            Size = new Size(P(Ring + Wide), P(Ring + Tall));
            clock.Tick += (o, e) => Frame();
        }

        int P(float px) { return (int)Math.Round(px * s); }
        double T { get { return time.Elapsed.TotalSeconds; } }
        protected override bool ShowWithoutActivation { get { return true; } }
        // Layered, see-through for the mouse (clicks land on what's under it), never focused, not in Alt+Tab, on top.
        protected override CreateParams CreateParams { get { CreateParams c = base.CreateParams; c.ExStyle |= 0x80000 | 0x20 | 0x80 | 0x08000000 | 0x8; return c; } }
        protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); Hwnd = Handle; SetWindowDisplayAffinity(Handle, 0x11); }   // not in screenshots

        public void Go(Point target, string what, ManualResetEvent done)
        {
            if (arrived != null) arrived.Set();
            label = Short(what); arrived = done;
            bool fresh = !Shown || T - seenAt > Linger + FadeOut + 2;
            from = fresh ? new PointF(target.X + P(46), target.Y + P(34)) : now;   // a new start comes in from just below-right
            to = target; began = T; moving = true;
            double far = Math.Sqrt(Math.Pow(to.X - from.X, 2) + Math.Pow(to.Y - from.Y, 2)) / s;
            length = still ? 0 : Math.Min(0.38, 0.14 + far * 0.00045);
            if (fresh) { now = from; alpha = still ? 1 : 0; }
            tapAt = -9; seenAt = T;
            if (!Shown) { Shown = true; Show(); }
            clock.Start(); Frame();
        }

        public void Tap() { tapAt = T; seenAt = T; if (!Shown) return; clock.Start(); }

        static string Short(string s) { s = System.Text.RegularExpressions.Regex.Replace(s ?? "", @"\s+", " ").Trim(); return s.Length > 30 ? s.Substring(0, 29).TrimEnd() + "…" : s; }

        void Frame()
        {
            double t = T;
            if (moving)
            {
                double k = length <= 0 ? 1 : Math.Min(1, (t - began) / length), e = 1 - Math.Pow(1 - k, 3);   // ease out
                now = new PointF((float)(from.X + (to.X - from.X) * e), (float)(from.Y + (to.Y - from.Y) * e));
                if (k >= 1) { moving = false; now = to; if (arrived != null) { arrived.Set(); arrived = null; } }
                seenAt = t;
            }
            double idle = t - seenAt;
            float want = idle < Linger ? 1 : (float)Math.Max(0, 1 - (idle - Linger) / FadeOut);
            alpha += (want - alpha) * (still ? 1 : 0.35f); if (Math.Abs(want - alpha) < 0.02f) alpha = want;
            if (want <= 0 && alpha <= 0.02f) { clock.Stop(); Shown = false; Hide(); return; }
            using (Bitmap b = Draw(label, t - tapAt)) Put(b, new Point((int)now.X - P(Ring), (int)now.Y - P(Ring)), (byte)(255 * Math.Max(0, Math.Min(1, alpha))));
        }

        /// <summary>The pointer with its tip at (Ring, Ring). tap: seconds since it pressed.</summary>
        public Bitmap Draw(string what, double tap)
        {
            var b = new Bitmap(Width, Height, PixelFormat.Format32bppArgb);
            using (Graphics g = Graphics.FromImage(b))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias; g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
                float x = P(Ring), y = P(Ring);
                if (tap >= 0 && tap < 0.45)   // the ring where it pressed, widening and fading
                {
                    double k = tap / 0.45; float r = (float)(P(5) + k * P(17));
                    using (var pen = new Pen(Color.FromArgb((int)(220 * (1 - k)), Look.Gold), 2.2f * s)) g.DrawEllipse(pen, x - r, y - r, r * 2, r * 2);
                }
                float pressed = tap >= 0 && tap < 0.16 ? 0.88f : 1f;   // it dips a little as it taps
                var arrow = new[] { new PointF(0, 0), new PointF(0, 17), new PointF(4.4f, 13.1f), new PointF(7.4f, 19.6f), new PointF(10.2f, 18.4f), new PointF(7.3f, 12.1f), new PointF(12.6f, 12.1f) };
                for (int i = 0; i < arrow.Length; i++) arrow[i] = new PointF(x + arrow[i].X * s * 1.15f * pressed, y + arrow[i].Y * s * 1.15f * pressed);
                using (var shade = new GraphicsPath()) { shade.AddPolygon(arrow); using (var m = new Matrix()) { m.Translate(1.2f * s, 1.8f * s); shade.Transform(m); } using (var f = new SolidBrush(Color.FromArgb(70, 0, 0, 0))) g.FillPath(f, shade); }
                using (var f = new SolidBrush(Look.Gold)) g.FillPolygon(f, arrow);
                using (var line = new Pen(Look.Ink, 1.4f * s) { LineJoin = LineJoin.Round }) g.DrawPolygon(line, arrow);
                if (what != "")
                {
                    SizeF size = g.MeasureString(what, font, 9999, StringFormat.GenericTypographic);
                    var pill = new RectangleF(x + P(16), y + P(20), size.Width + P(16), P(22));
                    using (var p = Round(pill, P(11))) { using (var f = new SolidBrush(Color.FromArgb(240, Look.Panel))) g.FillPath(f, p); using (var line = new Pen(Look.Line, Math.Max(1, s))) g.DrawPath(line, p); }
                    using (var ink = new SolidBrush(Look.Paper)) g.DrawString(what, font, ink, pill.X + P(8), pill.Y + (pill.Height - size.Height) / 2, StringFormat.GenericTypographic);
                }
            }
            return b;
        }

        static GraphicsPath Round(RectangleF r, float radius)
        {
            var p = new GraphicsPath(); float d = Math.Min(radius * 2, Math.Min(r.Width, r.Height));
            p.AddArc(r.X, r.Y, d, d, 180, 90); p.AddArc(r.Right - d, r.Y, d, d, 270, 90); p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90); p.AddArc(r.X, r.Bottom - d, d, d, 90, 90); p.CloseFigure();
            return p;
        }

        void Put(Bitmap b, Point at, byte opacity)
        {
            IntPtr screen = GetDC(IntPtr.Zero), memory = CreateCompatibleDC(screen), bits = IntPtr.Zero, old = IntPtr.Zero;
            try
            {
                bits = b.GetHbitmap(Color.FromArgb(0)); old = SelectObject(memory, bits);
                var where = new Pt(at.X, at.Y); var size = new Pt(b.Width, b.Height); var zero = new Pt(0, 0);
                var blend = new Blend { Alpha = opacity, Format = 1 };
                UpdateLayeredWindow(Handle, screen, ref where, ref size, memory, ref zero, 0, ref blend, 2);
            }
            finally { if (old != IntPtr.Zero) SelectObject(memory, old); if (bits != IntPtr.Zero) DeleteObject(bits); DeleteDC(memory); ReleaseDC(IntPtr.Zero, screen); }
        }

        protected override void Dispose(bool all) { clock.Stop(); if (all) font.Dispose(); base.Dispose(all); }
    }
}
