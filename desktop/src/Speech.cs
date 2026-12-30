// Hearing and speaking, both done by Windows on this computer. Waiting for "hey Lumisk" never uses the internet
// and never keeps audio: only the sentence said after it can leave the computer (see Assistant.Transcribe).
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Speech.AudioFormat;
using System.Speech.Recognition;
using System.Text.RegularExpressions;
using System.Threading;

namespace Lumisk
{
    public enum Hearing { Off, Wake, Command, YesNo, Teach }

    public class Heard
    {
        public string Text = "";       // what Windows understood
        public bool Sure;              // a command from the list, clearly heard: no need to transcribe it again
        public byte[] Wav;             // the recording of just this sentence
        public bool Called;            // "hey Lumisk" is part of the recording
    }

    public class Ears : IDisposable
    {
        // All of these arrive on the window's own thread.
        public event Action<Heard> Woken;     // "hey Lumisk" (Text is anything said straight after it)
        public event Action Name;             // it heard its name and is already listening to the rest
        public event Action JustCalled;       // ...and there was no rest
        public event Action<Heard> Command;   // a sentence while listening
        public event Action<byte[], bool> SoFar;  // the sentence up to now; true: the speaker paused, so it may be all of it
        public event Action Resumed;          // it wasn't the end after all
        public event Action<string> Guess;    // Windows' own guess at the words so far
        public event Action<bool> Answer;     // yes / no
        public event Action<float[][]> Example;   // teaching: one "hey Lumisk", or null if it was something else
        public event Action Silence;          // nobody said anything
        public event Action<string> Broken;   // the microphone can't be used

        // "Lumisk" isn't a word Windows knows, so it listens for how it sounds.
        static readonly string[] Names = { "loomisk", "lumisk", "luminsk" };
        static readonly string[] Calls = { "hey", "hi", "okay" };

        SpeechRecognitionEngine engine;
        Grammar wake, wakeQuick, wakeSpeech, quick, openAndType, speech, yesNo;
        readonly SynchronizationContext ui = SynchronizationContext.Current;
        readonly Func<SpeechRecognitionEngine, bool> input;
        readonly Mic mic; long from; Stream live;
        readonly Sentences sentences = new Sentences(); readonly object gate = new object();
        readonly Features features = new Features(); VoiceMatch match; VoiceProfile profile;
        double best = 9, floor = 12; int since, quiet = 99; long bestAt;
        short[] nearly; DateTime nearlyAt;       // it sounded almost like your "hey Lumisk"
        public static Action<string> Log;        // what it heard as its name, and how sure it was: words and numbers only
        public Hearing Mode { get; private set; }
        public double WakeSureness = 0.75;   // Settings: lower hears you from further away, higher is fooled less often
        public static Action<string> Trace;  // tests only: every guess with its scores
        public volatile bool Deaf;           // Lumisk is saying its own name
        public volatile bool AcceptDone;     // it's your turn on the screen: "done" counts as a yes
        public bool Speaking { set { sentences.Speaking = value; } }  // only a clearly louder voice counts while it talks
        bool running;

        /// <summary>source: tests give a recording instead of the microphone.</summary>
        public Ears(IEnumerable<string> openNames, IEnumerable<string> phrases, Func<SpeechRecognitionEngine, bool> source = null, Mic microphone = null, VoiceProfile voice = null)
        {
            mic = microphone; Voice = voice;
            input = source ?? (e => { Stream old = live; e.SetInputToAudioStream(live = mic.Live(from), new SpeechAudioFormatInfo(Mic.Rate, AudioBitsPerSample.Sixteen, AudioChannel.Mono)); if (old != null) old.Dispose(); return true; });
            engine = new SpeechRecognitionEngine(new CultureInfo("en-US"));
            var calls = new Choices();
            foreach (string c in Calls) foreach (string n in Names) calls.Add(c + " " + n);
            var open = new Choices(openNames.Concat(new[] { "notepad" }).Select(Speakable).Where(n => n.Length >= 2).Distinct().ToArray());
            var verbs = new Choices("open", "launch", "start", "close");
            var act = new GrammarBuilder(verbs); act.Append(open);
            var all = new Choices(new GrammarBuilder(new Choices(phrases.Select(Speakable).Where(p => p.Length > 0).Distinct().ToArray())), act);

            wake = Load("wake", 2, new GrammarBuilder(calls));
            var wq = new GrammarBuilder(calls); wq.Append(all);
            wakeQuick = Load("wakeQuick", 2, wq);
            var ws = new GrammarBuilder(calls); ws.AppendDictation();
            wakeSpeech = Load("wakeSpeech", 1, ws);
            quick = Load("quick", 2, new GrammarBuilder(all));
            var ot = new GrammarBuilder("open"); ot.Append(open); ot.Append(new Choices("and type", "and write")); ot.AppendDictation();
            openAndType = Load("openAndType", 1, ot);
            yesNo = Load("yesNo", 2, new GrammarBuilder(new Choices("yes", "yeah", "yes please", "do it", "allow", "go ahead", "sure", "okay", "yep", "done", "i'm done", "all done", "finished", "i've finished",
                "no", "nope", "don't", "stop", "cancel", "deny", "no thanks", "never mind", "don't do it")));
            speech = new DictationGrammar { Name = "speech" };  // ordinary speech: competes with the wake word, so it's rarely fooled
            engine.LoadGrammar(speech);

            engine.SpeechRecognized += (s, e) => On(e.Result, true);
            engine.SpeechRecognitionRejected += (s, e) => On(e.Result, false);
            engine.SpeechHypothesized += (s, e) => { if (Mode == Hearing.Command && Guess != null && e.Result.Confidence > 0.2) Guess(e.Result.Text); };
            if (mic != null)
            {
                mic.Block += Hears; mic.Lost += () => Tell(() => { if (Mode != Hearing.Off && Broken != null) Broken("I lost the microphone."); });
                sentences.JustCalled += () => Tell(() => { if (JustCalled != null) JustCalled(); });
                sentences.Nothing += () => Tell(() => { if (Mode == Hearing.Command && Silence != null) Silence(); else if (Mode == Hearing.Teach || Mode == Hearing.YesNo) lock (gate) sentences.Begin(); });
                sentences.Resumed += () => Tell(() => { if (Resumed != null) Resumed(); });
                sentences.Growing += s => Part(s, false); sentences.Paused += s => Part(s, true);
                sentences.Ended += Whole;
            }
            engine.RecognizeCompleted += (s, e) =>
            {
                running = false;
                if (e.Error != null && Mode != Hearing.Off) { if (Broken != null) Broken("I lost the microphone."); return; }
                if (Mode == Hearing.Off) return;
                if (e.InitialSilenceTimeout || e.BabbleTimeout) { if (Mode == Hearing.Wake || (mic != null && Mode == Hearing.Command)) Begin(); else { Hearing was = Mode; if (Silence != null) Silence(); if (Mode == was && !running) Begin(); } return; }
                if (!running) Begin();
            };
        }

        void Tell(Action what) { if (ui != null) ui.Post(x => { if (engine != null) what(); }, null); else what(); }

        /// <summary>The voice it knows. Null: only Windows' own recogniser listens for the name.</summary>
        public VoiceProfile Voice { get { return profile; } set { lock (gate) { profile = value; match = value != null && value.Ready ? new VoiceMatch(value) : null; best = 9; } } }

        // ---- every 20 ms, on the microphone's thread
        void Hears(short[] s, long at)
        {
            lock (gate)
            {
                sentences.Add(s);
                double loud = Sound.Loudness(s); bool voiced = Sentences.Voiced(loud, floor, false); floor = Sentences.Floor(floor, loud);
                var made = features.Add(s);
                if (Mode != Hearing.Wake || match == null || Deaf) { quiet = 99; return; }
                quiet = voiced ? 0 : quiet + 1;
                if (quiet > 15) { if (quiet == 16) { match.Reset(); if (best < 9) Decide(at); } return; }  // a silent room costs nothing
                foreach (float[] f in made)
                {
                    double d = match.Add(f);
                    if (d < best) { best = d; bestAt = at + s.Length; since = 0; } else since++;
                    // Halfway through the name it can already look close: wait until it stops getting closer, or the voice pauses.
                    if (best < profile.Limit && since >= (quiet >= 4 ? 4 : 25)) { Decide(at); return; }
                }
            }
        }

        void Decide(long at)
        {
            double d = best; long end = bestAt; best = 9; since = 0;
            if (d >= profile.Limit)
            {
                if (d < profile.Limit * 1.4) { nearly = mic.Since(end - Mic.Rate * 2, end + Mic.Rate / 5); nearlyAt = DateTime.UtcNow; if (Log != null) Log("almost, voice " + d.ToString("0.00") + " of " + profile.Limit.ToString("0.00")); }
                return;
            }
            match.Reset(); if (Log != null) Log("woke, voice " + d.ToString("0.00") + " of " + profile.Limit.ToString("0.00"));
            from = end; Mode = Hearing.Command;
            sentences.Continue(mic.Since(end - Mic.Rate * 5 / 4));
            Tell(() => { if (running) engine.RecognizeAsyncCancel(); else Begin(); if (Name != null) Name(); });
        }

        /// <summary>You had to use the shortcut: if it nearly heard you just before, that is one more example of your voice.</summary>
        public bool LearnFromMiss(VoiceProfile p)
        {
            short[] s = nearly; nearly = null;
            if (s == null || p == null || DateTime.UtcNow - nearlyAt > TimeSpan.FromSeconds(8)) return false;
            float[][] f = Learning.Take(s); if (f == null || VoiceMatch.Closest(p, f) > 1.0) return false;
            var said = p.Said.ToList(); if (said.Count >= 8) said.RemoveAt(4); said.Add(f);
            VoiceProfile better = Learning.From(said); p.Said = better.Said; p.Mean = better.Mean; p.Spread = better.Spread; p.Limit = better.Limit; Voice = p;
            return true;
        }

        void Part(short[] s, bool pause) { if (Mode != Hearing.Command) return; Tell(() => { if (Mode == Hearing.Command && SoFar != null) SoFar(Sound.Wav(s), pause); }); }

        void Whole(short[] s)
        {
            bool called = sentences.Called;
            if (Mode == Hearing.Teach) { float[][] f = Learning.Take(s); sentences.Begin(); if (f != null || s.Length > Mic.Rate * 6 / 5) Tell(() => { if (Example != null) Example(f); }); return; }
            if (Mode == Hearing.YesNo) sentences.Begin();   // anything but a yes or no: keep listening for one
            Tell(() => { if ((Mode == Hearing.Command || Mode == Hearing.YesNo) && Command != null) Command(new Heard { Wav = Sound.Wav(s), Called = called }); });
        }

        /// <summary>Names as they're said: no symbols, no version numbers.</summary>
        static string Speakable(string name)
        {
            string s = Regex.Replace(name, @"\([^)]*\)|[^\p{L}\p{N}' ]", " ");
            return Regex.Replace(s, @"\s+", " ").Trim().ToLowerInvariant();
        }

        Grammar Load(string name, int priority, GrammarBuilder b)
        {
            b.Culture = engine.RecognizerInfo.Culture;
            var g = new Grammar(b) { Name = name, Priority = priority };
            engine.LoadGrammar(g);
            return g;
        }

        public void Listen(Hearing mode)
        {
            lock (gate)
            {
                if (mode == Hearing.Command && Mode == mode && sentences.On) return;   // already in the middle of listening
                Mode = mode; best = 9; if (match != null) match.Reset();
                if (mic != null) { from = mic.Position; if (mode == Hearing.Command || mode == Hearing.YesNo || mode == Hearing.Teach) sentences.Begin(); else sentences.Cancel(); }
            }
            if (running) { engine.RecognizeAsyncCancel(); return; }  // RecognizeCompleted starts it again in the new mode
            Begin();
        }

        void Begin()
        {
            if (Mode == Hearing.Off || Mode == Hearing.Teach || running) return;
            bool w = Mode == Hearing.Wake;
            wake.Enabled = wakeQuick.Enabled = wakeSpeech.Enabled = w;
            quick.Enabled = openAndType.Enabled = Mode == Hearing.Command;
            yesNo.Enabled = Mode == Hearing.YesNo;
            speech.Enabled = true;
            engine.InitialSilenceTimeout = w ? TimeSpan.Zero : TimeSpan.FromSeconds(Mode == Hearing.YesNo ? 15 : 7);
            engine.BabbleTimeout = TimeSpan.Zero;
            engine.EndSilenceTimeout = TimeSpan.FromMilliseconds(w ? 500 : 750);           // a known command: act soon after the last word
            engine.EndSilenceTimeoutAmbiguous = TimeSpan.FromMilliseconds(w ? 700 : 1100);  // free speech: allow a breath
            try
            {
                if (!input(engine)) return;
                engine.RecognizeAsync(w ? RecognizeMode.Multiple : RecognizeMode.Single);
                running = true; from = mic == null ? 0 : mic.Position;
            }
            catch (InvalidOperationException) { running = false; if (Broken != null) Broken("I can't find a microphone."); }
        }

        void On(RecognitionResult r, bool recognized)
        {
            if (r == null || Mode == Hearing.Off) return;
            string g = r.Grammar == null ? "" : r.Grammar.Name;
            if (Trace != null) Trace((recognized ? "" : "rejected ") + g + " " + r.Confidence.ToString("0.00") + " [" + string.Join(" ", r.Words.Select(x => x.Text + ":" + x.Confidence.ToString("0.00"))) + "]");
            if (Mode == Hearing.Wake)
            {
                const int name = 2;
                if (Deaf || !g.StartsWith("wake") || r.Words.Count < name || r.Words[0].Confidence < 0.05) return;
                // Judge by the name: "hey" is short and often scores low, and the rest of a sentence says nothing about it.
                // Talk that only resembles it usually comes with more words, so those need a surer match.
                if (Log != null) Log(g + (recognized ? " " : " unsure ") + r.Words[1].Confidence.ToString("0.00"));
                double need = WakeSureness + (g == "wakeSpeech" ? 0.08 : 0) + (recognized ? 0 : 0.1);
                if (r.Words[1].Confidence < need || (!recognized && g != "wake")) return;
                string rest = g == "wake" ? "" : string.Join(" ", r.Words.Skip(name).Select(x => x.Text));
                if (Woken != null) Woken(new Heard { Text = rest, Sure = g == "wakeQuick" && r.Confidence >= 0.7, Wav = rest == "" ? null : Wav(r), Called = true });
                return;
            }
            if (Mode == Hearing.YesNo)
            {
                if (!recognized || g != "yesNo" || r.Confidence < 0.6) return;  // anything unclear isn't a yes
                bool done = Regex.IsMatch(r.Text, "^(?:done|i'm done|all done|finished|i've finished)$");
                if (done && !AcceptDone) return;   // "done" only answers "say done when you've finished"
                bool yes = done || Regex.IsMatch(r.Text, "^(?:yes|yeah|yes please|do it|allow|go ahead|sure|okay|yep)$");
                if (Answer != null) Answer(yes);
                return;
            }
            bool sure = recognized && g == "quick" && r.Confidence >= 0.8;
            if (mic != null) { if (sure && Command != null) { lock (gate) sentences.Cancel(); Command(new Heard { Text = r.Text, Sure = true }); } return; }  // the recording ends the sentence otherwise
            if (Command != null) Command(new Heard { Text = recognized ? r.Text : "", Sure = recognized && g == "quick" && r.Confidence >= 0.8, Wav = Wav(r) });
        }

        static byte[] Wav(RecognitionResult r)
        {
            if (r.Audio == null) return null;
            using (var ms = new MemoryStream()) { r.Audio.WriteToWaveStream(ms); return ms.ToArray(); }
        }

        public void Dispose() { Mode = Hearing.Off; if (mic != null) mic.Dispose(); if (engine != null) { try { engine.RecognizeAsyncCancel(); } catch (Exception) { } engine.Dispose(); engine = null; } }
    }

    /// <summary>Reads text aloud with any voice installed in Windows, one sentence after another, and can be cut short.</summary>
    public class Mouth : IDisposable
    {
        readonly BlockingCollection<string> queue = new BlockingCollection<string>();
        readonly Thread thread;
        volatile int skip;       // everything queued before this ticket is dropped
        int tickets;
        volatile bool speaking;
        volatile string voiceName;
        volatile int rate = 1;
        public event Action Finished;
        public event Action<string> Reading;   // the words said so far of what it's saying now, so the panel can follow

        static readonly string[] Stores = { @"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices", @"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\Voices" };

        public Mouth(string voice) { voiceName = voice; thread = new Thread(Run) { IsBackground = true }; thread.SetApartmentState(ApartmentState.STA); thread.Start(); }

        public bool Busy { get { return speaking || queue.Count > 0; } }
        public string Voice { get { return voiceName; } set { voiceName = value; } }
        public int Rate { set { rate = value; } }

        static IEnumerable<dynamic> Tokens()
        {
            foreach (string store in Stores)
            {
                dynamic tokens = null;
                try { dynamic c = Activator.CreateInstance(System.Type.GetTypeFromProgID("SAPI.SpObjectTokenCategory")); c.SetId(store, false); tokens = c.EnumerateTokens("", ""); } catch (Exception) { }
                if (tokens != null) for (int i = 0; i < (int)tokens.Count; i++) yield return tokens.Item(i);
            }
        }

        /// <summary>"Microsoft Mark - English (United States)" and so on, the newer voices first.</summary>
        public static List<string> Voices()
        {
            var names = new List<string>();
            foreach (dynamic t in Tokens()) { string n = (string)t.GetDescription(0); if (!names.Any(x => Short(x) == Short(n))) names.Add(n); }
            return names;
        }

        public static string Short(string voice) { return Regex.Replace(Regex.Replace(voice ?? "", "^Microsoft |( Desktop)? - .*$", ""), " Desktop$", ""); }

        public void Say(string text)
        {
            text = Clean(text);
            if (text.Length > 0) { int t = Interlocked.Increment(ref tickets); queue.Add(t + "|" + text); }
        }

        public void Stop() { skip = tickets; }

        /// <summary>For the ear: no Markdown, code or web addresses.</summary>
        public static string Clean(string s)
        {
            s = Regex.Replace(s ?? "", @"```[\s\S]*?(```|$)", " (I put the code in the chat.) ");
            s = Regex.Replace(s, @"!?\[([^\]]*)\]\([^)]*\)", "$1");
            s = Regex.Replace(s, @"https?://(?:www\.)?([^\s/]+)\S*", "$1");
            s = Regex.Replace(s, @"\[\d+\]|[*_#`>|~]+", "");
            s = Regex.Replace(s, @"^\s*[-•]\s+", "", RegexOptions.Multiline);
            return Regex.Replace(s, @"\s+", " ").Trim();
        }

        void Run()
        {
            dynamic voice = null; string current = null;
            foreach (string item in queue.GetConsumingEnumerable())
            {
                int bar = item.IndexOf('|'); int ticket = int.Parse(item.Substring(0, bar));
                if (ticket <= skip) { Done(); continue; }
                speaking = true;
                try
                {
                    if (voice == null) voice = Activator.CreateInstance(System.Type.GetTypeFromProgID("SAPI.SpVoice"));
                    if (current != voiceName) { current = voiceName; foreach (dynamic t in Tokens()) if (Short((string)t.GetDescription(0)) == Short(current)) { voice.Voice = t; break; } }
                    voice.Rate = rate;
                    voice.Speak(item.Substring(bar + 1), 1 | 16);  // in the background, as plain text
                    string said = item.Substring(bar + 1); int shown = -1;
                    while (!(bool)voice.WaitUntilDone(40))
                    {
                        if (ticket <= skip) { voice.Speak("", 1 | 2); break; }
                        int at = -1; try { at = (int)voice.Status.InputWordPosition; } catch (Exception) { }
                        if (at > 0 && at != shown && at <= said.Length && Reading != null) { shown = at; Reading(said.Substring(0, at)); }
                    }
                }
                catch (Exception) { /* no speaker or voice: the words are still on the screen */ }
                Done();
            }
        }

        void Done() { if (queue.Count == 0) { speaking = false; if (Finished != null) Finished(); } }

        public void Dispose() { Stop(); queue.CompleteAdding(); }
    }
}
