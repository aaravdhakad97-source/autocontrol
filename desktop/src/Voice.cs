// Learns how YOU say "hey Lumisk". Windows' own recogniser only knows American speech, so it misses many people.
// You say it a few times once; from then on every sound is compared with those, on this computer. What's kept is a
// short table of numbers about the sound (not a recording, and it can't be played back).
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace Lumisk
{
    /// <summary>Turns sound into a few numbers every 10 ms that describe how it's spoken, not how loud it is (MFCC).</summary>
    public class Features
    {
        public const int Hop = 160, Win = 400, N = 512, Bands = 26, Ceps = 12, Size = Ceps * 2;
        static readonly float[] window = new float[Win];
        static readonly float[,] mel = new float[Bands, N / 2 + 1];
        static readonly float[,] dct = new float[Ceps, Bands];
        static readonly float[] cos = new float[N / 2], sin = new float[N / 2];

        static Features()
        {
            for (int i = 0; i < Win; i++) window[i] = (float)(0.54 - 0.46 * Math.Cos(2 * Math.PI * i / (Win - 1)));
            for (int i = 0; i < N / 2; i++) { cos[i] = (float)Math.Cos(2 * Math.PI * i / N); sin[i] = (float)Math.Sin(2 * Math.PI * i / N); }
            Func<double, double> toMel = f => 2595 * Math.Log10(1 + f / 700), toHz = m => 700 * (Math.Pow(10, m / 2595) - 1);
            double lo = toMel(120), hi = toMel(7000); var edge = new double[Bands + 2];
            for (int i = 0; i < edge.Length; i++) edge[i] = toHz(lo + (hi - lo) * i / (Bands + 1)) * N / Mic.Rate;
            for (int b = 0; b < Bands; b++) for (int k = 0; k <= N / 2; k++)
                    mel[b, k] = (float)Math.Max(0, k <= edge[b + 1] ? (k - edge[b]) / (edge[b + 1] - edge[b]) : (edge[b + 2] - k) / (edge[b + 2] - edge[b + 1]));
            for (int c = 0; c < Ceps; c++) for (int b = 0; b < Bands; b++) dct[c, b] = (float)(Math.Cos(Math.PI * (c + 1) * (b + 0.5) / Bands) * Math.Sqrt(2.0 / Bands) * (1 + 11 * Math.Sin(Math.PI * (c + 1) / 22)));
        }

        readonly List<short> rest = new List<short>();
        readonly Queue<float[]> last = new Queue<float[]>();   // five frames, for how the sound is changing

        public void Reset() { rest.Clear(); last.Clear(); }

        /// <summary>The frames this sound completes. They arrive 20 ms late, because each also looks a little ahead.</summary>
        public List<float[]> Add(short[] s)
        {
            rest.AddRange(s); var made = new List<float[]>(); int at = 0;
            for (; rest.Count - at >= Win; at += Hop)
            {
                last.Enqueue(Cepstrum(at)); if (last.Count > 5) last.Dequeue();
                if (last.Count < 5) continue;
                float[][] f = last.ToArray(); var v = new float[Size];
                for (int c = 0; c < Ceps; c++) { v[c] = f[2][c]; v[Ceps + c] = (f[3][c] - f[1][c] + 2 * (f[4][c] - f[0][c])) / 10; }
                made.Add(v);
            }
            rest.RemoveRange(0, at); return made;
        }

        float[] Cepstrum(int at)
        {
            var re = new float[N]; var im = new float[N];
            for (int i = 0; i < Win; i++) re[i] = (rest[at + i] - (i == 0 ? 0 : 0.97f * rest[at + i - 1])) * window[i];
            Fft(re, im);
            var log = new float[Bands];
            for (int b = 0; b < Bands; b++) { float e = 0; for (int k = 1; k <= N / 2; k++) if (mel[b, k] > 0) e += mel[b, k] * (re[k] * re[k] + im[k] * im[k]); log[b] = (float)Math.Log(e + 4000); }  // the small amount hides the room's hiss
            var c = new float[Ceps];
            for (int i = 0; i < Ceps; i++) { float v = 0; for (int b = 0; b < Bands; b++) v += dct[i, b] * log[b]; c[i] = v; }
            return c;
        }

        static void Fft(float[] re, float[] im)
        {
            for (int i = 1, j = 0; i < N; i++) { int bit = N >> 1; for (; (j & bit) != 0; bit >>= 1) j ^= bit; j ^= bit; if (i < j) { float t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; } }
            for (int len = 2; len <= N; len <<= 1)
                for (int i = 0, step = N / len; i < N; i += len)
                    for (int k = 0; k < len / 2; k++)
                    {
                        int a = i + k, b = a + len / 2; float c = cos[k * step], s = -sin[k * step], r = re[b] * c - im[b] * s, m = re[b] * s + im[b] * c;
                        re[b] = re[a] - r; im[b] = im[a] - m; re[a] += r; im[a] += m;
                    }
        }
    }

    /// <summary>What's kept from the times you said it.</summary>
    public class VoiceProfile
    {
        public List<float[][]> Said = new List<float[][]>();
        public float[] Mean = new float[Features.Size], Spread = new float[Features.Size];
        public double Limit;                       // how different a sound may be and still count

        public bool Ready { get { return Said.Count >= 3; } }

        public static VoiceProfile Load(string file)
        {
            try { var p = Json.To<VoiceProfile>(File.ReadAllText(file)); return p != null && p.Ready && p.Said.All(t => t.All(f => f.Length == Features.Size)) ? p : null; }
            catch (Exception) { return null; }
        }

        public void Save(string file) { try { Directory.CreateDirectory(Path.GetDirectoryName(file)); File.WriteAllText(file, Json.Write(this)); } catch (Exception) { } }
    }

    /// <summary>Compares sound with your "hey Lumisk" as it arrives, so it wakes as you finish the word, before you stop talking.</summary>
    public class VoiceMatch
    {
        public const double Loosest = 0.80, Tightest = 0.66;   // set from tests with several voices: see Tests.Learns
        readonly VoiceProfile profile;
        readonly List<Track> tracks = new List<Track>();
        long frame;

        class Track { public float[][] T; public double[] Cost; public long[] Start; public double Best; }

        public VoiceMatch(VoiceProfile p) { profile = p; foreach (var t in p.Said) tracks.Add(new Track { T = t.Select(p.Level).ToArray(), Cost = new double[t.Length], Start = new long[t.Length] }); Reset(); }

        public void Reset() { foreach (Track t in tracks) { for (int i = 0; i < t.Cost.Length; i++) t.Cost[i] = 1e9; t.Best = 9; } }

        /// <summary>How different the last second or so was from "hey Lumisk": below the limit is a match.</summary>
        public double Add(float[] raw)
        {
            float[] f = profile.Level(raw); frame++;
            foreach (Track t in tracks)
            {
                int n = t.T.Length; double diagonal = 0; long diagonalStart = frame;   // it may start at any moment
                for (int i = 0; i < n; i++)
                {
                    double d = Distance(f, t.T[i]), stay = t.Cost[i] + d, best; long start;
                    double step = i == 0 ? 2 * d : diagonal + 2 * d, up = i == 0 ? 1e9 : t.Cost[i - 1] + d;
                    long wasStart = t.Start[i]; double was = t.Cost[i];
                    if (step <= stay && step <= up) { best = step; start = i == 0 ? frame : diagonalStart; } else if (stay <= up) { best = stay; start = wasStart; } else { best = up; start = t.Start[i - 1]; }
                    t.Cost[i] = best; t.Start[i] = start; diagonal = was; diagonalStart = wasStart;
                }
                long took = frame - t.Start[n - 1] + 1;
                t.Best = took < n * 0.55 || took > n * 1.8 ? 9 : t.Cost[n - 1] / (n + took);
            }
            // The average of the two closest: one odd recording can't wake it alone.
            double a = 9, b = 9; foreach (Track t in tracks) { if (t.Best < a) { b = a; a = t.Best; } else if (t.Best < b) b = t.Best; }
            return (a + b) / 2;
        }

        static double Distance(float[] a, float[] b) { float s = 0; for (int i = 0; i < a.Length; i++) { float d = a[i] - b[i]; s += d * d; } return Math.Sqrt(s / a.Length); }

        /// <summary>The closest this recording gets to the profile.</summary>
        public static double Closest(VoiceProfile p, IEnumerable<float[]> frames) { var m = new VoiceMatch(p); double best = 9; foreach (float[] f in frames) best = Math.Min(best, m.Add(f)); return best; }
    }

    public static class Learning
    {
        /// <summary>Just the speech in a recording (no silence around it), as features. Null when it can't be "hey Lumisk".</summary>
        public static float[][] Take(short[] s)
        {
            const int step = Features.Hop; var loud = new List<double>();
            for (int i = 0; i + step <= s.Length; i += step) { var b = new short[step]; Array.Copy(s, i, b, 0, step); loud.Add(Sound.Loudness(b)); }
            if (loud.Count < 20) return null;
            double top = loud.OrderByDescending(x => x).Skip(3).First(), quiet = loud.OrderBy(x => x).Skip(loud.Count / 20).First(), need = Math.Max(quiet * 2.5, top * 0.045);
            int first = loud.FindIndex(x => x > need), last = loud.FindLastIndex(x => x > need);
            if (first < 0 || last - first < 35 || last - first > 190) return null;     // 0.35 to 1.9 seconds
            var frames = new Features().Add(s); int from = Math.Max(0, first - 4), to = Math.Min(frames.Count, last - 1);
            return to - from < 30 ? null : frames.Skip(from).Take(to - from).ToArray();
        }

        /// <summary>The numbers every sound is measured by, from all the times you said it.</summary>
        public static VoiceProfile From(List<float[][]> said)
        {
            var p = new VoiceProfile { Said = said }; var all = said.SelectMany(x => x).ToList();
            for (int d = 0; d < Features.Size; d++) { float m = all.Average(f => f[d]); p.Mean[d] = m; p.Spread[d] = (float)Math.Max(0.5, Math.Sqrt(all.Average(f => (f[d] - m) * (f[d] - m)))); }
            if (said.Count < 3) return p;
            double worst = Enumerable.Range(0, said.Count).Max(i => Apart(p, i));
            p.Limit = Math.Max(VoiceMatch.Tightest, Math.Min(VoiceMatch.Loosest, worst * 1.25));
            return p;
        }

        /// <summary>The recording that doesn't belong with the others, or -1 when they're all the same words.</summary>
        public static int Odd(VoiceProfile p)
        {
            var apart = Enumerable.Range(0, p.Said.Count).Select(i => Apart(p, i)).ToList(); double worst = apart.Max();
            return worst > 0.82 ? apart.IndexOf(worst) : -1;
        }

        /// <summary>How different one of the recordings is from the others.</summary>
        public static double Apart(VoiceProfile p, int i)
        {
            var others = new VoiceProfile { Mean = p.Mean, Spread = p.Spread, Said = p.Said.Where((x, k) => k != i).ToList() };
            return VoiceMatch.Closest(others, p.Said[i]);
        }

        public static float[] Level(this VoiceProfile p, float[] f) { var v = new float[f.Length]; for (int i = 0; i < f.Length; i++) v[i] = (f[i] - p.Mean[i]) / p.Spread[i]; return v; }
    }
}
