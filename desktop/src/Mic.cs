// The microphone: one stream of sound for the wave on the screen, the voice match and Windows' recogniser.
// It keeps the last few seconds in memory only, so a sentence said right after "hey Lumisk" isn't cut off.
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

namespace Lumisk
{
    public class Mic : IDisposable
    {
        public const int Rate = 16000, BlockSize = 320;   // 20 ms
        const int Keep = Rate * 4;
        public event Action<short[], long> Block;          // sound, and the position of its first sample (on the microphone's own thread)
        public event Action Lost;

        [StructLayout(LayoutKind.Sequential)] struct Format { public short Tag, Channels; public int Rate, BytesPerSecond; public short Align, Bits, Extra; }
        [StructLayout(LayoutKind.Sequential)] struct Header { public IntPtr Data; public int Length, Recorded; public IntPtr User; public int Flags, Loops; public IntPtr Next, Reserved; }
        [DllImport("winmm.dll")] static extern int waveInOpen(out IntPtr h, int device, ref Format f, SafeHandle done, IntPtr i, int flags);
        [DllImport("winmm.dll")] static extern int waveInPrepareHeader(IntPtr h, IntPtr header, int size);
        [DllImport("winmm.dll")] static extern int waveInUnprepareHeader(IntPtr h, IntPtr header, int size);
        [DllImport("winmm.dll")] static extern int waveInAddBuffer(IntPtr h, IntPtr header, int size);
        [DllImport("winmm.dll")] static extern int waveInStart(IntPtr h);
        [DllImport("winmm.dll")] static extern int waveInReset(IntPtr h);
        [DllImport("winmm.dll")] static extern int waveInClose(IntPtr h);

        readonly short[] ring = new short[Keep];
        readonly object gate = new object();
        long total;                                        // samples heard since it was opened
        volatile bool closing;
        Thread thread;

        /// <summary>Open the default microphone. False when there isn't one, or Windows doesn't allow it.</summary>
        public bool Open()
        {
            var ready = new ManualResetEvent(false); bool ok = false;
            thread = new Thread(() => Run(works => { ok = works; ready.Set(); })) { IsBackground = true, Priority = ThreadPriority.AboveNormal };
            thread.Start(); ready.WaitOne(5000);
            return ok;
        }

        void Run(Action<bool> opened)
        {
            var f = new Format { Tag = 1, Channels = 1, Rate = Rate, BytesPerSecond = Rate * 2, Align = 2, Bits = 16 };
            IntPtr h; var done = new AutoResetEvent(false); int size = Marshal.SizeOf(typeof(Header));
            if (waveInOpen(out h, -1, ref f, done.SafeWaitHandle, IntPtr.Zero, 0x50000) != 0) { opened(false); return; }
            var headers = new IntPtr[12];
            for (int i = 0; i < headers.Length; i++)
            {
                headers[i] = Marshal.AllocHGlobal(size);
                Marshal.StructureToPtr(new Header { Data = Marshal.AllocHGlobal(BlockSize * 2), Length = BlockSize * 2 }, headers[i], false);
                waveInPrepareHeader(h, headers[i], size); waveInAddBuffer(h, headers[i], size);
            }
            bool works = waveInStart(h) == 0, lost = false; opened(works);
            for (int next = 0; works && !closing && !lost;)
            {
                if (!done.WaitOne(3000)) { lost = !closing; break; }   // unplugged, or taken away
                for (; !closing; next = (next + 1) % headers.Length)
                {
                    var hd = (Header)Marshal.PtrToStructure(headers[next], typeof(Header));
                    if ((hd.Flags & 1) == 0) break;
                    var s = new short[hd.Recorded / 2]; Marshal.Copy(hd.Data, s, 0, s.Length);
                    hd.Flags &= ~1; hd.Recorded = 0; Marshal.StructureToPtr(hd, headers[next], false);
                    if (waveInAddBuffer(h, headers[next], size) != 0) { lost = true; break; }
                    if (s.Length > 0) Feed(s);
                }
            }
            waveInReset(h);
            foreach (IntPtr p in headers) { waveInUnprepareHeader(h, p, size); Marshal.FreeHGlobal(((Header)Marshal.PtrToStructure(p, typeof(Header))).Data); Marshal.FreeHGlobal(p); }
            waveInClose(h);
            lock (gate) { closing = true; Monitor.PulseAll(gate); }
            if (lost && Lost != null) Lost();
        }

        /// <summary>New sound (tests feed recordings in here).</summary>
        public void Feed(short[] s)
        {
            long at;
            lock (gate) { at = total; for (int i = 0; i < s.Length; i++) ring[(int)((total + i) % Keep)] = s[i]; total += s.Length; Monitor.PulseAll(gate); }
            if (Block != null) Block(s, at);
        }

        public long Position { get { lock (gate) return total; } }

        /// <summary>The sound between two positions, as far back as it's still kept.</summary>
        public short[] Since(long from, long to = long.MaxValue)
        {
            lock (gate)
            {
                to = Math.Min(to, total); from = Math.Max(Math.Max(0, from), total - Keep); if (from >= to) return new short[0];
                var s = new short[to - from]; for (int i = 0; i < s.Length; i++) s[i] = ring[(int)((from + i) % Keep)];
                return s;
            }
        }

        /// <summary>The live sound as a stream, for Windows' recogniser. It can start a moment ago.</summary>
        public Stream Live(long from) { return new LiveStream(this, from); }

        class LiveStream : Stream
        {
            readonly Mic mic; long at; bool closed;
            public LiveStream(Mic m, long from) { mic = m; at = Math.Max(0, from); }
            public override int Read(byte[] buffer, int offset, int count)
            {
                int done = 0;
                lock (mic.gate)
                    while (done + 1 < count)
                    {
                        if (closed || mic.closing) return done;
                        if (at >= mic.total) { Monitor.Wait(mic.gate, 500); continue; }
                        if (mic.total - at > Keep) at = mic.total - Keep;
                        short v = mic.ring[(int)(at++ % Keep)]; buffer[offset + done++] = (byte)v; buffer[offset + done++] = (byte)(v >> 8);
                    }
                return done;
            }
            protected override void Dispose(bool all) { lock (mic.gate) { closed = true; Monitor.PulseAll(mic.gate); } base.Dispose(all); }
            public override bool CanRead { get { return true; } }
            public override bool CanSeek { get { return false; } }
            public override bool CanWrite { get { return false; } }
            public override long Length { get { return -1; } }
            public override long Position { get { return 0; } set { } }
            public override long Seek(long o, SeekOrigin from) { return 0; }
            public override void SetLength(long v) { }
            public override void Flush() { }
            public override void Write(byte[] b, int o, int c) { }
        }

        public void Dispose() { lock (gate) { closing = true; Monitor.PulseAll(gate); } }
    }

    /// <summary>From sound to 0…1 for the eye: silent rooms sit near 0, a normal voice near the top, however sensitive the microphone is.</summary>
    public class Gauge
    {
        double floor = 20, top = 48;
        public float Of(short[] s)
        {
            double db = 20 * Math.Log10(Sound.Loudness(s) + 1);
            floor = db < floor ? floor * 0.9 + db * 0.1 : Math.Min(floor + 0.01, 60); top = Math.Max(Math.Max(floor + 24, 40), db > top ? db : top - 0.01);
            return (float)Math.Max(0, Math.Min(1, (db - floor - 6) / (top - floor - 6)));
        }
    }

    public static class Sound
    {
        public static double Loudness(short[] s) { double sum = 0; foreach (short v in s) sum += (double)v * v; return s.Length == 0 ? 0 : Math.Sqrt(sum / s.Length); }

        /// <summary>As a WAV file, raised to a normal speaking level: laptop microphones are often very quiet.</summary>
        public static byte[] Wav(short[] s)
        {
            int peak = 1; foreach (short v in s) peak = Math.Max(peak, Math.Abs((int)v));
            double gain = Math.Max(1, Math.Min(20, 20000.0 / peak));
            using (var ms = new MemoryStream()) using (var w = new BinaryWriter(ms))
            {
                Action<string> tag = t => { foreach (char c in t) w.Write((byte)c); };
                tag("RIFF"); w.Write(36 + s.Length * 2); tag("WAVEfmt "); w.Write(16); w.Write((short)1); w.Write((short)1); w.Write(Mic.Rate); w.Write(Mic.Rate * 2); w.Write((short)2); w.Write((short)16); tag("data"); w.Write(s.Length * 2);
                foreach (short v in s) w.Write((short)Math.Max(-32768, Math.Min(32767, v * gain)));
                w.Flush(); return ms.ToArray();
            }
        }

        static byte[] Tones(params double[] notes)
        {
            const int each = Mic.Rate * 85 / 1000, tail = Mic.Rate * 160 / 1000; var s = new short[each * notes.Length + tail];
            for (int n = 0; n < notes.Length; n++)
                for (int i = 0; i < each + tail && n * each + i < s.Length; i++)
                {
                    double t = i / (double)Mic.Rate, fade = Math.Min(1, i / 80.0) * Math.Exp(-t * 16);
                    s[n * each + i] = (short)Math.Max(-32768, Math.Min(32767, s[n * each + i] + 5200 * fade * (Math.Sin(2 * Math.PI * notes[n] * t) + 0.25 * Math.Sin(4 * Math.PI * notes[n] * t))));
                }
            using (var ms = new MemoryStream()) using (var w = new BinaryWriter(ms))
            {
                Action<string> tag = t => { foreach (char c in t) w.Write((byte)c); };
                tag("RIFF"); w.Write(36 + s.Length * 2); tag("WAVEfmt "); w.Write(16); w.Write((short)1); w.Write((short)1); w.Write(Mic.Rate); w.Write(Mic.Rate * 2); w.Write((short)2); w.Write((short)16); tag("data"); w.Write(s.Length * 2);
                foreach (short v in s) w.Write(v); w.Flush(); return ms.ToArray();
            }
        }

        static readonly Dictionary<string, byte[]> made = new Dictionary<string, byte[]> { { "listening", Tones(659.3, 987.8) }, { "heard", Tones(987.8) }, { "done", Tones(784, 1174.7) }, { "look", Tones(1318.5, 1046.5) } };

        /// <summary>A short, soft sound: it's listening, it heard you, it's done, it's looking.</summary>
        public static void Play(string name) { try { new System.Media.SoundPlayer(new MemoryStream(made[name])).Play(); } catch (Exception) { /* no speaker */ } }
    }

    /// <summary>
    /// Finds sentences in the sound: when someone starts talking, a pause (so the transcript can start early), and the end.
    /// Quiet and noisy rooms both work, because it compares with how the room usually sounds.
    /// </summary>
    public class Sentences
    {
        public event Action Started;
        public event Action<short[]> Growing;      // the sentence so far, about once a second while it's being said
        public event Action<short[]> Paused;       // probably the end: get its words now
        public event Action Resumed;               // it wasn't the end
        public event Action<short[]> Ended;
        public event Action JustCalled;            // only its name: nothing came after it
        public event Action Nothing;               // nobody spoke

        const int Block = Mic.BlockSize;
        public const double PauseAfter = 0.28, EndAfter = 0.65, GiveUpAfter = 7, Longest = 40;
        readonly List<short> said = new List<short>();
        double floor = 12; int voicedRun, quiet, sinceGrowth, waited, total, longPause, more; bool on, talking, paused, called;
        public bool Speaking;                       // Lumisk is talking: only a clearly louder voice counts
        public double WaitFor = GiveUpAfter;

        public static bool Voiced(double loud, double floor, bool speaking) { return loud > (speaking ? Math.Max(80, floor * 5) : Math.Max(26, floor * 3)); }
        public static double Floor(double floor, double loud) { return loud < floor ? floor * 0.8 + loud * 0.2 : Math.Min(floor * 1.004 + 0.004, 900); }

        /// <summary>Wait for a sentence.</summary>
        public void Begin() { said.Clear(); voicedRun = quiet = sinceGrowth = waited = total = longPause = more = 0; talking = paused = called = false; on = true; }

        /// <summary>It just heard its name: the sentence may be going on in the same breath. name is that sound, kept so the transcript can be checked.</summary>
        public void Continue(short[] name) { Begin(); said.AddRange(name); talking = called = true; }

        public bool Called { get { return called; } }
        public void Cancel() { on = false; said.Clear(); }
        public bool On { get { return on; } }
        public bool Talking { get { return on && talking; } }

        public void Add(short[] s)
        {
            double loud = Sound.Loudness(s); bool voiced = Voiced(loud, floor, Speaking); floor = Floor(floor, loud);
            if (!on) return;
            said.AddRange(s); double block = s.Length / (double)Mic.Rate;
            voicedRun = voiced ? voicedRun + 1 : Math.Max(0, voicedRun - 1);
            if (!talking)
            {
                if (said.Count > Mic.Rate * 2 / 5) said.RemoveRange(0, said.Count - Mic.Rate * 2 / 5);  // a little from before the first word
                waited++;
                if (voicedRun >= 4) { talking = true; quiet = 0; if (Started != null) Started(); }
                else if (waited * block > WaitFor && !Speaking) { on = false; if (Nothing != null) Nothing(); }
                return;
            }
            total++; sinceGrowth++;
            if (called && more < 8)   // the last bit of its name can still be sounding: only clearly more than that is a sentence
            {
                if (voiced) more++;
                if (quiet * block < 0.5 || voiced) { quiet = voiced ? 0 : quiet + 1; return; }
                Begin(); if (JustCalled != null) JustCalled();
                return;
            }
            if (voiced) { quiet = 0; if (paused) { paused = false; longPause++; if (Resumed != null) Resumed(); } } else quiet++;
            if (!paused && quiet * block >= PauseAfter) { paused = true; if (Paused != null) Paused(said.ToArray()); }
            // Someone who pauses in the middle gets a little longer at the next pause.
            if (quiet * block >= EndAfter + Math.Min(0.5, longPause * 0.25) || total * block > Longest) { on = false; if (Ended != null) Ended(said.ToArray()); return; }
            if (!paused && sinceGrowth * block >= 0.8) { sinceGrowth = 0; if (Growing != null) Growing(said.ToArray()); }
        }
    }
}
