// Looking: one picture of the screen, or from the camera, only when you ask. The camera opens for about a second,
// its own light is on, the panel shows what it sees, and then it's closed again. Nothing is saved on this computer.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;
using Windows.Devices.Enumeration;
using Windows.Foundation;
using Windows.Media.Capture;
using Windows.Media.MediaProperties;
using Windows.Storage.Streams;

namespace Lumisk
{
    public static class Eyes
    {
        const int Widest = 1600;   // enough to read small text, small enough to send quickly

        public static byte[] Jpeg(Bitmap b, int widest = Widest, long quality = 82)
        {
            double k = Math.Min(1, widest / (double)Math.Max(b.Width, b.Height));
            using (var small = new Bitmap((int)(b.Width * k), (int)(b.Height * k), PixelFormat.Format24bppRgb))
            using (Graphics g = Graphics.FromImage(small)) using (var ms = new MemoryStream()) using (var p = new EncoderParameters(1))
            {
                g.InterpolationMode = InterpolationMode.HighQualityBicubic; g.PixelOffsetMode = PixelOffsetMode.HighQuality; g.DrawImage(b, 0, 0, small.Width, small.Height);
                p.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, quality);
                small.Save(ms, ImageCodecInfo.GetImageEncoders().First(c => c.FormatID == ImageFormat.Jpeg.Guid), p); return ms.ToArray();
            }
        }

        /// <summary>A small copy for the panel.</summary>
        public static Bitmap Thumb(Bitmap b, int height = 190) { var t = new Bitmap(Math.Max(1, b.Width * height / b.Height), height, PixelFormat.Format24bppRgb); using (Graphics g = Graphics.FromImage(t)) { g.InterpolationMode = InterpolationMode.HighQualityBilinear; g.DrawImage(b, 0, 0, t.Width, t.Height); } return t; }

        /// <summary>The screen that has the window you're using.</summary>
        public static Bitmap Screen() { return Grab(System.Windows.Forms.Screen.FromHandle(Pc.GetForegroundWindow()).Bounds); }

        /// <summary>That part of the screen. Windows refuses now and then while windows change, so it's tried three times.</summary>
        public static Bitmap Grab(Rectangle r)
        {
            for (int left = 2; ; left--)
            {
                Bitmap b = null;
                try { b = new Bitmap(r.Width, r.Height, PixelFormat.Format24bppRgb); using (Graphics g = Graphics.FromImage(b)) g.CopyFromScreen(r.Location, Point.Empty, r.Size); return b; }
                catch (Exception) { if (b != null) b.Dispose(); if (left == 0) throw new Problem("Windows didn't let me see the screen. It may be locked, or showing a permission window."); }
                Thread.Sleep(400);
            }
        }

        // ---- Windows' camera interface is asynchronous; these wait for it
        internal static void Wait(IAsyncInfo i, int ms, string late)
        {
            for (int t = 0; i.Status == AsyncStatus.Started; t += 15) { if (t > ms) { i.Cancel(); throw new Problem(late); } Thread.Sleep(15); }
            if (i.Status == AsyncStatus.Error) throw i.ErrorCode;
        }
        internal static T Get<T>(IAsyncOperation<T> o, int ms, string late) { Wait(o, ms, late); return o.GetResults(); }

        public static List<string> Cameras() { return Get(DeviceInformation.FindAllAsync(DeviceClass.VideoCapture), 6000, "Windows didn't answer about the camera.").Where(d => d.IsEnabled).Select(d => d.Name).ToList(); }

        /// <summary>One picture from the camera. seen gets each frame while it adjusts to the light.</summary>
        public static Bitmap Camera(Action<Bitmap> seen)
        {
            if (Cameras().Count == 0) throw new Problem("I can't find a camera on this laptop.");
            const string late = "The camera didn't answer. Another app may be using it.";
            Bitmap last = null;
            try
            {
                using (var camera = new MediaCapture())
                {
                    Wait(camera.InitializeAsync(new MediaCaptureInitializationSettings { StreamingCaptureMode = StreamingCaptureMode.Video }), 12000, late);
                    for (int i = 0; i < 4; i++)   // the first ones are dark until it adjusts
                        using (var s = new InMemoryRandomAccessStream())
                        {
                            Wait(camera.CapturePhotoToStreamAsync(ImageEncodingProperties.CreateJpeg(), s), 9000, late);
                            var bytes = new byte[(int)s.Size];
                            using (var r = new DataReader(s.GetInputStreamAt(0))) { Get(r.LoadAsync((uint)bytes.Length), 5000, late); r.ReadBytes(bytes); }
                            if (last != null) last.Dispose();
                            using (var ms = new MemoryStream(bytes)) using (var raw = new Bitmap(ms)) last = new Bitmap(raw);
                            seen(Thumb(last));
                        }
                }
                return last;
            }
            catch (UnauthorizedAccessException) { throw new Problem("Windows doesn't let me use the camera. Turn it on in Windows Settings, Privacy and security, Camera, including for desktop apps."); }
            catch (Problem) { if (last != null) return last; throw; }
            catch (Exception) { if (last != null) return last; throw new Problem(late); }
        }
    }
}
