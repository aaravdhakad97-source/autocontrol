// Checks for the app, run by "npm run app:test". They never use the microphone, the speaker or your settings.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Speech.AudioFormat;
using System.Speech.Synthesis;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

namespace Lumisk
{
    static class Tests
    {
        static int failed, passed;
        static void Is(string what, string got, string want) { if (got == want) passed++; else { failed++; Console.WriteLine("FAIL " + what + "\n     got  " + got + "\n     want " + want); } }

        static readonly DateTime Now = new DateTime(2026, 12, 22, 15, 0, 0);
        static readonly string[] Routines = { "movie time" };
        static string P(string s) { List<Step> l = Commands.Parse(s, Now, Routines); return l == null ? "engine" : string.Join(" > ", l.Select(x => x.ToString() + (x.When != default(DateTime) ? "@" + x.When.ToString("dd HH:mm") : ""))); }

        static void Parsing()
        {
            var cases = new Dictionary<string, string> {
                {"Hey Lumisk, open Claude and type hii.", "open(Claude) > type(hii)#0"},
                {"open claude and type hi and send it", "open(claude) > type(hi)#1"},
                {"Open Notepad, then type hello and welcome and then press enter.", "open(Notepad) > type(hello and welcome)#1"},
                {"Open Claude and type \"open the door and run\"", "open(Claude) > type(open the door and run)#0"},
                {"open notepad and write a short poem about rain", "open(notepad) > compose(a short poem about rain)#0"},
                {"write a poem about rain", "engine"},
                {"open youtube and search for lofi music", "search(youtube | lofi music)"},
                {"search youtube for cricket highlights", "search(youtube | cricket highlights)"},
                {"search for the best phone under 20000", "search(google | the best phone under 20000)"},
                {"play Shape of You on YouTube", "search(youtube | Shape of You)"},
                {"please open the calculator app", "open(calculator)"},
                {"can you open Microsoft Edge for me?", "open(Microsoft Edge)"},
                {"open claude, chatgpt", "open(claude, chatgpt)"},
                {"open the latest invoice in my downloads", "engine"},
                {"open the file called budget", "engine"},
                {"close notepad", "close(notepad)"}, {"close all my tabs", "engine"}, {"switch to whatsapp", "focus(whatsapp)"},
                {"volume 40", "volume(set)#40"}, {"set the volume to forty five percent", "volume(set)#45"}, {"turn the volume down", "volume(down)"}, {"turn up the volume", "volume(up)"}, {"louder", "volume(up)"},
                {"set brightness to 70%", "brightness(set)#70"}, {"mute", "volume(mute)"}, {"pause the music", "media(playpause)"}, {"next song", "media(next)"},
                {"press control c", "keys(ctrl+c)#1"}, {"press alt f4", "keys(alt+f4)#1"}, {"press the blue button", "click(blue button)"}, {"scroll down", "keys(pagedown)#1"},
                {"take a screenshot", "screenshot"}, {"lock my laptop", "lock"}, {"shut down the computer", "shutdown"}, {"restart", "restart"}, {"cancel the shutdown", "cancelshutdown"},
                {"what time is it?", "time"}, {"what's the date today", "date"}, {"how much battery is left", "battery"}, {"why is my laptop so slow", "status"}, {"Good morning", "briefing"},
                {"remind me in 10 minutes to call mum", "remind(call mum)@22 15:10"}, {"remind me to call mum in 10 minutes", "remind(call mum)@22 15:10"},
                {"remind me at 5 to go to the gym", "remind(go to the gym)@22 17:00"}, {"remind me at 9 am to take my medicine", "remind(take my medicine)@23 09:00"},
                {"remind me tomorrow at 8:30 am to pay the bill", "remind(pay the bill)@23 08:30"}, {"remind me to study tonight", "remind(study)@22 20:00"}, {"remind me in half an hour to stretch", "remind(stretch)@22 15:30"},
                {"set a timer for 5 minutes", "remind( | 5 minutes)@22 15:05"}, {"set a twenty five minute timer", "remind( | twenty five minute)@22 15:25"}, {"wake me up at 7 am", "remind(wake up)@23 07:00"},
                {"remember that my locker is 45", "remember(my locker is 45)"}, {"what do you remember", "recall"}, {"call me Boss", "callme(Boss)"},
                {"when I say movie time, open Netflix and set the volume to 60", "learn(movie time | open Netflix and set the volume to 60)"}, {"Movie time.", "routine(Movie time)"},
                {"summarize this", "selection(summarize)"}, {"translate this to Hindi", "selection(translate | to Hindi)"}, {"read this", "read"},
                {"what is the capital of France", "engine"}, {"send Riya a message on WhatsApp saying I'm late", "engine"}, {"make a folder called Taxes in my documents", "engine"}, {"what's on my screen", "look(screen | what's on my screen)"},
                {"Hey Lumisk, look at my screen and tell me what this error means", "look(screen | look at my screen and tell me what this error means)"}, {"what does this error mean", "look(screen | what does this error mean)"},
                {"what am I holding", "look(camera | what am I holding)"}, {"what do you see", "look(camera | what do you see)"}, {"look through the camera and tell me what this is", "look(camera | look through the camera and tell me what this is)"},
                {"click the start button on my screen", "click(start button)"}, {"find the submit button on my screen and click it", "engine"}, {"open the camera", "open(camera)"}, {"how do I look after a cat", "engine"}, {"take a picture of my screen", "screenshot"}, {"brightness 50", "brightness(set)#50"},
                {"what are you working on?", "jobstatus"}, {"how is it going", "jobstatus"}, {"stop the task", "stopjob"}, {"stop working", "stopjob"}, {"learn my voice", "teach"}, {"forget my voice", "forgetvoice"}, {"new conversation", "fresh"},
                {"organize my downloads folder by type", "engine"}, {"never mind", "stop"},
                {"open github.com/anthropics", "open(github.com/anthropics)"}, {"go to example dot com slash about", "open(example dot com slash about)"}, {"open https://news.ycombinator.com/item?id=1", "open(https://news.ycombinator.com/item?id=1)"}, {"visit localhost:3000", "open(localhost:3000)"},
                {"click sign in", "click(sign in)"}, {"double click the budget file", "click(budget file | double)"}, {"right click on the desktop", "click(desktop | right)"}, {"type lofi beats in the search box and press enter", "fill(search | lofi beats)#1"}, {"open notepad and click file", "open(notepad) > click(file)"},
                {"open the first result", "link#1"}, {"play the second video", "link#2"}, {"open the link about pricing", "link(pricing)"}, {"go back", "browser(alt+left)"}, {"refresh the page", "browser(f5)"}, {"close this tab", "browser(ctrl+w)"}, {"scroll to the bottom", "keys(ctrl+end)#1"}, {"select all and copy", "keys(ctrl+a)#1 > keys(ctrl+c)#1"},
                {"research the best phones under 20000 and tell me", "research(the best phones under 20000 | research the best phones under 20000 and tell me)"}, {"find out about heat pumps", "research(heat pumps | find out about heat pumps)"}, {"show me the sources", "sources"}, {"open the report", "openlast(research)"},
                {"build me a website for a coffee shop", "build(website | build me a website for a coffee shop)"}, {"make a snake game", "build(website | make a snake game)"}, {"create a python script that renames my photos", "build(code | create a python script that renames my photos)"}, {"write a python program for a guessing game", "build(code | write a python program for a guessing game)"},
                {"make a to do list for tomorrow's trip in notepad", "engine"}, {"open claude and then what is the time", "open(claude) > time"}, {"delete everything on my desktop", "engine"}, {"", "engine"},
            };
            foreach (var c in cases) Is("\"" + c.Key + "\"", P(c.Key), c.Value);
            Is("wake words, however they're written", string.Join("|", new[] { "Hey Lumisk, open Notepad", "hey Loomis open notepad", "Hey, Lou Misk. Open Notepad", "Hi Lumis, open notepad" }.Select(x => Commands.StripWake(x).ToLower())), "open notepad|open notepad|open notepad|open notepad");
            Is("really called, or only sounded like it", string.Join("", new[] { "Hey Lumisk, open Claude", "Hey, Loomis. Open Claude", "hey Lou Misk open it", "Hey Lumis", "Hi Lewis, call me later", "Hey Louis, can you help me?", "Hello miss, how are you?", "Hey Luke, Miss Kelly is here" }.Select(x => Commands.HasWake(x) ? "y" : "n")), "yyyynnnn");
            var phrases = (string[])typeof(Assistant).GetField("Phrases", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static).GetValue(null);
            Is("every offline phrase is understood offline", string.Join(", ", phrases.Where(x => P(x) == "engine")), "");
            Is("opens at once while you're still talking", string.Join("|", new[] { "open claude and type hi", "Hey Lumisk, open cloud and", "can you open notepad, then write", "open claude", "close notepad and", "open the latest invoice and", "let's open YouTube and search", "open my downloads folder and" }.Select(x => Commands.HeadStart(x) ?? "-")),
                "claude|cloud|notepad|-|-|-|YouTube|downloads folder");
            Is("done is a yes only when it's your turn", string.Join("", new[] { "Done.", "I'm done", "finished now", "ok I'm signed in", "done" }.Select((x, i) => { bool? a = Commands.YesNo(x, i < 4); return a == null ? "-" : a.Value ? "y" : "n"; })), "yyyy-");
            Is("a clear yes, a clear no, or neither", string.Join("", new[] { "Yes.", "Yeah, go ahead!", "yes please", "No.", "No, don't do it", "yesterday was fun", "Yes but not now", "", "okay so what is the time" }.Select(x => { bool? a = Commands.YesNo(x); return a == null ? "-" : a.Value ? "y" : "n"; })), "yyynn----");
            Is("its name goes, however it was written, when your voice matched", string.Join("|", new[] { "Hey Lumisk, open Notepad", "Hey Lou Meeks, open Notepad.", "Hey, Lomeesk. Open Notepad", "Hey Nomisk! Open Notepad", "Hey Lumisk." }.Select(x => Commands.StripName(x).TrimEnd('.').ToLower())), "open notepad|open notepad|open notepad|open notepad|");
            Is("work waits behind a job, questions don't", string.Join("", new[] { "move all PDFs to a new folder", "please send Riya a message", "what is the capital of France", "why is the sky blue" }.Select(x => Commands.IsWork(x) ? "w" : "q")), "wwqq");
            Is("goes on by itself until it's finished", string.Join("", new[] { "I stopped after 20 steps. Send “continue” to keep going.", "I ran out of time for this request. Send “continue” to pick up where I stopped.", "Done. I moved 14 files.", "Say continue when you want more." }.Select(x => Assistant.Unfinished(x) ? "y" : "n")), "yynn");
            Is("addresses, and names that only look like one", string.Join(" ", new[] { "Example.com", "github.com/Anthropics/X", "https://a.b.co.uk/p?q=1", "localhost:3000", "report.pdf", "budget.xlsx", "main.py", "claude", "wikipedia dot org", "node.js" }.Select(x => Sites.Address(x) ?? "-")), "https://example.com/ https://github.com/Anthropics/X https://a.b.co.uk/p?q=1 http://localhost:3000/ - - - - https://wikipedia.org/ -");
            Is("a change to what was built, or something else", string.Join("", new[] { "make it blue", "now add a contact form", "change the title to Sunrise", "make a snake game", "add a file to my folder", "what is the time", "turn it into dark mode" }.Select(x => Commands.IsChange(x) ? "c" : "-")), "ccc---c");
            Is("a change to the last picture or video", string.Join("", new[] { "make it portrait", "use blue colours", "try it again", "make it shorter", "a bit brighter", "make another one", "shorter jokes please", "do it again tomorrow at 9" }.Select(x => Commands.IsChange(x) ? "c" : "-")), "cccccc--");
            Is("one line about a job", Assistant.Brief("I'll look at the files first. Then I'll sort them by type."), "I'll look at the files first");
            Is("said when", Assistant.Moment(Now.AddMinutes(10), Now) + "|" + Assistant.Moment(Now.AddHours(3), Now) + "|" + Assistant.Moment(Now.Date.AddDays(1).AddHours(8.5), Now), "in 10 minutes|at 6 PM|tomorrow at 8:30 AM");
            Is("for the ear", Mouth.Clean("**Sure!** See [the docs](https://a.com/b).\n- One\n- Two `x`"), "Sure! See the docs. One Two x");
        }

        static void Apps()
        {
            var some = new[] { "Claude|Chrome._crx_abc", "Claude|Claude_pzs!Claude", "ChatGPT|OpenAI!App", "Microsoft Edge|MSEdge", "Visual Studio Code|MSVSC", "Notepad|N!App", "Calculator|C!App", "WhatsApp|W!App", "Uninstall Claude Tools|x", "Excel|e" }
                .Select(x => new App { Name = x.Split('|')[0], Id = x.Split('|')[1] }).ToList();
            Func<string, string> f = s => { App a = Pc.FindApp(s, some); return a == null ? "none" : a.Id; };
            Is("the real Claude app, also when it's heard as cloud", f("Claude") + "|" + f("cloud") + "|" + f("chat gpt") + "|" + f("edge") + "|" + f("vs code") + "|" + f("note pad") + "|" + f("calculater") + "|" + f("photoshop") + "|" + f("exam"),
                "Claude_pzs!Claude|Claude_pzs!Claude|OpenAI!App|MSEdge|MSVSC|N!App|C!App|none|none");
            Is("typing only goes to the right window", string.Join("|", new[] { new Window { Title = "Claude", Process = "claude" }, new Window { Title = "Untitled - Notepad", Process = "Notepad" }, new Window { Title = "How to use Claude - Chrome", Process = "chrome" }, new Window { Title = "Inbox", Process = "outlook" } }.Select(w => Pc.Belongs(w, "Claude").ToString())), "True|False|True|False");
        }

        static byte[] Speak(string voice, int rate, string text)
        {
            using (var t = new SpeechSynthesizer()) { t.SelectVoice(voice); t.Rate = rate; var ms = new MemoryStream(); t.SetOutputToWaveStream(ms); var b = new PromptBuilder(); b.AppendBreak(TimeSpan.FromMilliseconds(400)); b.AppendText(text); b.AppendBreak(TimeSpan.FromMilliseconds(1300)); t.Speak(b); t.SetOutputToNull(); return ms.ToArray(); }
        }

        /// <summary>A continuous recording, like an open microphone: faint room noise and each sentence after a pause.</summary>
        static byte[] Room(string voice, int rate, IEnumerable<string> lines, double pause = 1.6)
        {
            var pcm = new List<byte>(); var rnd = new Random(7); var format = new SpeechAudioFormatInfo(16000, AudioBitsPerSample.Sixteen, AudioChannel.Mono);
            using (var t = new SpeechSynthesizer()) { t.SelectVoice(voice); t.Rate = rate; foreach (string line in lines) using (var ms = new MemoryStream()) { t.SetOutputToAudioStream(ms, format); t.Speak(line); t.SetOutputToNull(); pcm.AddRange(new byte[(int)(16000 * pause) * 2]); pcm.AddRange(ms.ToArray()); } }
            pcm.AddRange(new byte[48000]); byte[] b = pcm.ToArray();
            for (int i = 0; i + 1 < b.Length; i += 2) { int v = Math.Max(-32768, Math.Min(32767, (int)((short)(b[i] | b[i + 1] << 8) * 0.6) + rnd.Next(-45, 46))); b[i] = (byte)v; b[i + 1] = (byte)(v >> 8); }
            return b;
        }

        /// <summary>One generated recording through the real listener. Returns what it did with it.</summary>
        static string Listen(Hearing mode, byte[] wav, bool allApps)
        {
            string got = "-"; bool done = false, given = false;
            var names = allApps ? Pc.Apps().Select(a => a.Name).Take(260) : new[] { "Claude", "Notepad", "Calculator", "Microsoft Edge", "WhatsApp" };
            using (var ears = new Ears(names, new[] { "volume up", "what time is it", "take a screenshot", "stop" }, e => { if (given) return false; given = true; e.SetInputToWaveStream(new MemoryStream(wav)); return true; }))
            {
                ears.Woken += h => { got = "wake" + (h.Text == "" ? "" : ":" + (h.Sure ? "sure:" : "") + h.Text); done = true; };
                ears.Command += h => { got = (h.Sure ? "sure:" : "") + h.Text; done = true; };
                ears.Answer += y => { got = y ? "yes" : "no"; done = true; };
                ears.Silence += () => { done = true; }; ears.Broken += w => { got = "broken " + w; done = true; };
                ears.Listen(mode);
                for (DateTime until = DateTime.UtcNow.AddSeconds(6); !done && DateTime.UtcNow < until; Thread.Sleep(10)) Application.DoEvents();
            }
            return got;
        }

        /// <summary>An open microphone in a room where people talk: how often "hey Lumisk" is heard, and how often other talk fools it.</summary>
        static void InARoom(string voice, bool show)
        {
            string[] calls = { "hey loomisk", "okay loomisk", "hey loomisk, open notepad", "hey loomisk, what time is it", "hi loomisk" };
            string[] talk = { "good evening everyone", "hey Luke, Miss Kelly is here", "hey Louis, can you help me", "hello miss, how are you", "hey, look, Miss Kaur has come", "hi Lewis, call me later",
                "okay, let us go to the market", "the loose mask fell on the table", "hey Siri, play music", "I will visit the Louvre museum", "hey listen to this" };
            var lines = new List<string>(); for (int i = 0; i < talk.Length; i++) { lines.Add(talk[i]); if (i < calls.Length) lines.Add(calls[i]); }
            byte[] pcm = Room("Microsoft " + voice + " Desktop", 0, lines); bool given = false, over = false; var woke = new List<string>();
            if (show) Ears.Trace = t => Console.WriteLine("   " + t);
            using (var ears = new Ears(new[] { "Claude", "Notepad", "Calculator", "Microsoft Edge", "WhatsApp" }, new[] { "volume up", "what time is it" }, e => { if (given) { over = true; return false; } given = true; e.SetInputToAudioStream(new MemoryStream(pcm), new SpeechAudioFormatInfo(16000, AudioBitsPerSample.Sixteen, AudioChannel.Mono)); return true; }))
            {
                ears.Woken += h => woke.Add(h.Text); ears.Broken += w => over = true; ears.Listen(Hearing.Wake);
                for (DateTime until = DateTime.UtcNow.AddSeconds(55); !over && DateTime.UtcNow < until; Thread.Sleep(10)) Application.DoEvents();
            }
            string[] good = { "", "open notepad", "what time is it" };
            int right = woke.Count(good.Contains), wrong = woke.Count - right;
            Console.WriteLine("  " + voice + ": heard " + right + " of " + calls.Length + ", fooled by " + wrong + " of " + talk.Length + (wrong > 0 ? " (" + string.Join("; ", woke.Where(w => !good.Contains(w))) + ")" : ""));
            Is(voice + " is heard", (right >= calls.Length - 1).ToString(), "True"); Is("other talk by " + voice + " doesn't wake it", (wrong <= 1).ToString(), "True");
            Is("commands in the same breath", string.Join(",", woke.Where(w => w == "open notepad" || w == "what time is it")), "open notepad,what time is it");
        }

        /// <summary>Speech from any voice installed in Windows, the newer ones too (Heera and Ravi speak Indian English).</summary>
        static short[] Speech(string who, string text, int rate, double gain = 0.25, double noise = 24, double before = 0.3, double after = 0.3)
        {
            dynamic v = Activator.CreateInstance(Type.GetTypeFromProgID("SAPI.SpVoice")), c = Activator.CreateInstance(Type.GetTypeFromProgID("SAPI.SpObjectTokenCategory")); c.SetId(@"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices", false);
            dynamic all = c.EnumerateTokens("", ""); bool found = false; for (int i = 0; i < (int)all.Count; i++) if (((string)all.Item(i).GetDescription(0)).Contains(who)) { v.Voice = all.Item(i); found = true; }
            if (!found) return null;
            dynamic m = Activator.CreateInstance(Type.GetTypeFromProgID("SAPI.SpMemoryStream")); m.Format.Type = 18; v.AudioOutputStream = m; v.Rate = rate; v.Speak(text, 0); byte[] b = (byte[])m.GetData();
            int lead = (int)(before * Mic.Rate), n = b.Length / 2; var s = new short[lead + n + (int)(after * Mic.Rate)]; var rnd = new Random(text.Length + rate);
            for (int i = 0; i < s.Length; i++) { int k = i - lead; double x = k >= 0 && k < n ? (short)(b[2 * k] | b[2 * k + 1] << 8) * gain : 0; s[i] = (short)Math.Max(-32768, Math.Min(32767, x + (rnd.NextDouble() - 0.5) * noise)); }
            return s;
        }

        static VoiceProfile Learned(string who)
        {
            var said = new[] { Speech(who, "hey lumisk", -1), Speech(who, "hey, lumisk", 0), Speech(who, "hey lumisk", 2), Speech(who, "hey lumisk!", 1) };
            return said[0] == null ? null : Learning.From(said.Select(Learning.Take).ToList());
        }

        /// <summary>Four examples are enough: it knows the voice again when it's faster, quieter, noisier or in the middle of a sentence, and isn't fooled by other talk.</summary>
        static void Learns(string who)
        {
            VoiceProfile p = Learned(who); if (p == null) { Console.WriteLine("  " + who + " isn't installed here: skipped"); return; }
            Func<string, int, double, double, bool> wakes = (t, rate, gain, noise) => VoiceMatch.Closest(p, new Features().Add(Speech(who, t, rate, gain, noise))) < p.Limit;
            var yes = new[] { wakes("hey lumisk", -2, .25, 24), wakes("hey lumisk", 3, .25, 24), wakes("hey lumisk", 0, .05, 24), wakes("hey lumisk", 0, .6, 60), wakes("hey lumisk", 0, .25, 160), wakes("hey lumisk, open notepad", 0, .25, 24), wakes("hey lumisk what time is it", 1, .25, 24), wakes("okay so hey lumisk open claude", 0, .25, 24) };
            string[] talk = { "hey louis, can you help me", "hello miss, how are you", "hey look, miss kaur has come", "hi lewis, call me later", "okay let us go to the market", "the loose mask fell on the table", "hey siri, play music", "i will visit the louvre museum", "hey listen to this", "hey google",
                "he lost his keys again yesterday evening near the old railway station", "please remember to buy milk, bread and two dozen eggs from the shop", "we need to finish this homework before the music class", "yes i know, but he said the bus comes at six", "can you give me your number please" };
            var fooled = talk.Where(t => wakes(t, 0, .25, 24)).ToList();
            Console.WriteLine("  " + who + ": knows it " + yes.Count(x => x) + " of " + yes.Length + ", fooled by " + fooled.Count + " of " + talk.Length + (fooled.Count > 0 ? " (" + string.Join("; ", fooled) + ")" : "") + ", limit " + p.Limit.ToString("0.00"));
            Is(who + " is known again", (yes.Count(x => x) >= yes.Length - 1).ToString(), "True"); Is("other talk by " + who + " doesn't wake it", (fooled.Count <= 1).ToString(), "True");
            Is("teaching: the same words belong together", Learning.Odd(p).ToString(), "-1");
            Func<string, float[][]> took = t => Learning.Take(Speech(who, t, 0)); var good = p.Said.Take(3).ToList();
            var mixed = new[] { "good morning", "where are you", "come here please" }.Select(t => { var l = good.ToList(); l.Insert(1, took(t)); return Learning.Odd(Learning.From(l)); });
            Is("teaching: other words are turned away", string.Join(",", mixed), "1,1,1");
            Is("teaching: random talk never becomes a voice", (Learning.Odd(Learning.From(new[] { "good morning", "where are you", "come here please", "what is this" }.Select(took).ToList())) >= 0).ToString(), "True");
            string file = Path.Combine(Path.GetTempPath(), "lumisk-voice-" + who + ".json"); p.Save(file); VoiceProfile again = VoiceProfile.Load(file); File.Delete(file);
            Is("a saved voice is the same voice", (again != null && Math.Abs(VoiceMatch.Closest(again, p.Said[0]) - VoiceMatch.Closest(p, p.Said[0])) < 0.01).ToString(), "True");
            Is("silence teaches nothing", (Learning.Take(new short[Mic.Rate]) == null).ToString(), "True");
        }

        /// <summary>A live microphone (a recording, in real time): called alone, called and told in one breath, and a pause before the command.</summary>
        static void Live(string who)
        {
            VoiceProfile p = Learned(who); if (p == null) { Console.WriteLine("  " + who + " isn't installed here: skipped"); return; }
            var log = new List<string>(); var mic = new Mic(); long nameAt = 0, endAt = 0; int soFar = 0;
            using (var ears = new Ears(new[] { "Claude", "Notepad" }, new[] { "volume up", "what time is it" }, null, mic, p))
            {
                ears.Name += () => { log.Add("name"); nameAt = mic.Position; }; ears.JustCalled += () => log.Add("alone"); ears.SoFar += (w, pause) => { if (!pause) soFar++; };
                ears.Command += h => { log.Add((h.Called ? "one breath " : "command ") + (h.Sure ? h.Text : (h.Wav.Length / 32000.0 > 1.2 ? "recorded" : "too short"))); endAt = mic.Position; ears.Listen(Hearing.Wake); };
                var times = new List<string>(); Ears.Log = w => { lock (times) times.Add(((mic.Position) / 16000.0).ToString("0.00") + " " + w); };
                ears.Broken += w => log.Add("broken " + w); ears.Silence += () => log.Add("silence"); ears.Listen(Hearing.Wake);
                var script = new List<short[]> { Speech(who, "hey lumisk", 0, .2, 20, 0.8, 1.3), Speech(who, "tell me a story about a brave little robot", 0, .2, 20, 0.1, 1.6), Speech(who, "hey lumisk, tell me something nice about the moon tonight", 0, .2, 20, 0.6, 1.8) };
                var feeder = new Thread(() =>   // like the real one, the microphone has its own thread
                {
                    foreach (short[] s in script)
                    {
                        var w = System.Diagnostics.Stopwatch.StartNew();
                        for (int at = 0; at + Mic.BlockSize <= s.Length; at += Mic.BlockSize) { var b = new short[Mic.BlockSize]; Array.Copy(s, at, b, 0, b.Length); mic.Feed(b); while (w.ElapsedMilliseconds < at / 16) Thread.Sleep(3); }
                    }
                }) { IsBackground = true };
                feeder.Start(); for (DateTime until = DateTime.UtcNow.AddSeconds(40); feeder.IsAlive && DateTime.UtcNow < until;) { Application.DoEvents(); Thread.Sleep(3); }
                for (int i = 0; i < 30; i++) { Application.DoEvents(); Thread.Sleep(10); }
                Ears.Log = null; double start = 0; foreach (short[] s in script) { var loud = new System.Text.StringBuilder(); for (int at = 0; at + 1600 <= s.Length; at += 1600) { var b = new short[1600]; Array.Copy(s, at, b, 0, 1600); loud.Append(Sound.Loudness(b) > 26 ? "#" : "."); } Console.WriteLine("  from " + start.ToString("0.00") + " " + loud); start += s.Length / 320 * 320 / 16000.0; }
                Console.WriteLine("  " + string.Join("; ", times));
            }
            Is(who + ", live", string.Join(", ", log), "name, alone, command recorded, name, one breath recorded"); Is("words arrive while it's still being said", (soFar >= 2).ToString(), "True");
        }

        /// <summary>A drawn page (never the real screen) through the real engine: how fast live words come, and whether it can read a picture.</summary>
        static void See(string folder)
        {
            var brain = new Brain(folder); Console.WriteLine("ready " + brain.Wake() + ", known " + brain.Hello() + ", transcribes " + brain.Stt); var w = System.Diagnostics.Stopwatch.StartNew();
            for (int i = 0; i < 3; i++) { w.Restart(); string t = brain.Transcribe(Sound.Wav(Speech("Heera", "hey lumisk, what is the weather like in Delhi today", 0)), "Lumisk", true); Console.WriteLine("live words, " + w.ElapsedMilliseconds + " ms: " + t + "  =>  " + Commands.StripName(t)); }
            using (var page = new Bitmap(1366, 768)) using (Graphics g = Graphics.FromImage(page)) using (var big = new Font("Segoe UI", 26)) using (var small = new Font("Segoe UI", 11))
            {
                g.Clear(Color.White); g.DrawString("Print failed", big, Brushes.Black, 90, 120); g.DrawString("Error 4017: the paper tray is empty. Load A4 paper and press Resume.", small, Brushes.Black, 92, 190);
                w.Restart(); string id = brain.Show(Eyes.Jpeg(page), "screen.jpg"); Console.WriteLine("picture sent, " + w.ElapsedMilliseconds + " ms"); w.Restart(); long first = 0;
                string a = brain.Ask("What does this error mean and what should I do? One sentence.", new Call { Plain = true, Temporary = true, Files = new[] { id } }, (t, r) => { if (first == 0) first = w.ElapsedMilliseconds; }, t => { }, q => false);
                Console.WriteLine("first word " + first + " ms, all " + w.ElapsedMilliseconds + " ms: " + a);
            }
            Console.WriteLine("cameras found (not opened): " + Eyes.Cameras().Count);
        }

        static void Answers()
        {
            Is("yes", Listen(Hearing.YesNo, Speak("Microsoft David Desktop", 0, "yes"), false), "yes"); Is("no is never a yes", (Listen(Hearing.YesNo, Speak("Microsoft David Desktop", 0, "no"), false) == "yes").ToString(), "False");
            Is("anything else isn't a yes", Listen(Hearing.YesNo, Speak("Microsoft David Desktop", 0, "yesterday we went to the market"), false), "-");
            Is("open an app, out of all the ones installed here", Listen(Hearing.Command, Speak("Microsoft David Desktop", 0, "open calculator"), true), "sure:open calculator");
        }

        static void Feed(Mission m, params string[] events) { foreach (string e in events) { int i = e.IndexOf('|'); m.Take(e.Substring(0, i), Json.Read(e.Substring(i + 1).Replace((char)39, (char)34))); } }

        /// <summary>What's made from an answer: the steps shown, the report, the project on disk. In a folder of its own, removed afterwards.</summary>
        static void Making()
        {
            var m = new Mission { Kind = "work" }; Feed(m, "tool_call|{'id':'1','tool':'pc','input':{'action':'open','target':'https://www.youtube.com/'}}", "tool_result|{'id':'1','ok':true}", "tool_call|{'id':'2','tool':'pc','input':{'action':'write','path':'C:\\\\x\\\\game\\\\main.py'}}", "tool_result|{'id':'2','ok':false}", "tool_call|{'id':'3','tool':'pc','input':{'action':'press','on':'Play'}}");
            Is("steps in plain words, ticked as they finish", string.Join(", ", m.Rows(9).Select(r => r.Text + " " + r.Now)), "Open youtube.com Done, Write main.py Failed, Press “Play” Going");
            string[] two = Keep.Split("Buy the A. It lasts longest.\n\n---\n## Compared\nThe A lasts 9 hours [1]."); Is("what's said and what's written", two[0] + " / " + two[1], "Buy the A. It lasts longest. / ## Compared\nThe A lasts 9 hours [1].");
            string html = Keep.Html("## Compared\n\n| Phone | Hours |\n|---|---|\n| A | **9** [1] |\n\n- one\n- two [2, 7]\n\n<script>alert(1)</script> [x](javascript:alert(1)) [ok](https://a.example/b?c=1&d=2)", 2).Replace("\n", "");
            Is("a report from an answer, made safe", html, "<h2>Compared</h2><div class=\"t\"><table><tr><th>Phone</th><th>Hours</th></tr><tr><td>A</td><td><strong>9</strong> <a class=\"n\" href=\"#s1\">1</a></td></tr></table></div><ul><li>one</li><li>two <a class=\"n\" href=\"#s2\">2</a></li></ul><p>&lt;script&gt;alert(1)&lt;/script&gt; [x](javascript:alert(1)) <a href=\"https://a.example/b?c=1&amp;d=2\" rel=\"noopener noreferrer\">ok</a></p>");
            Is("the page inside an answer", Keep.Page("Here you go:\n```html\n<!DOCTYPE html>\n<html><body>Hi</body></html>\n```\nEnjoy!") + " " + (Keep.Page("I can't do that.") == null), "<!DOCTYPE html>\n<html><body>Hi</body></html> True");
            Is("safe names for folders", Keep.Name("Joe's ../..\\Café: \"menu\" ") + "|" + Keep.Name("con") + "|" + Keep.Name("???") + "|" + Keep.Name("हिन्दी साइट"), "Joe s Café menu|Project|Project|हिन्दी साइट");
            string dir = Path.Combine(Path.GetTempPath(), "lumisk-keep-" + Guid.NewGuid().ToString("N")); Environment.SetEnvironmentVariable("LUMISK_PROJECTS", dir);
            try
            {
                string a = Keep.Build("Cafe", "<html>1</html>"), b = Keep.Build("Cafe", "<html>2</html>"), c = Keep.Build("Cafe", "<html>3</html>", a);
                Is("projects never overwrite each other, and a change keeps the version before", a.Substring(dir.Length) + " " + b.Substring(dir.Length) + " " + (c == a) + " " + File.ReadAllText(a) + " " + File.ReadAllText(Path.Combine(dir, "Cafe", "previous.html")), "\\Cafe\\index.html \\Cafe 2\\index.html True <html>3</html> <html>1</html>");
            }
            finally { Environment.SetEnvironmentVariable("LUMISK_PROJECTS", null); if (Directory.Exists(dir)) Directory.Delete(dir, true); }
            Is("a title from a request", Assistant.Wanted("Hey Lumisk, build me a website for a cafe."), "Website for a cafe");
            Func<string, string> step = x => { var s = Commands.Parse(x, new DateTime(2026, 12, 30, 10, 0, 0)); return s == null ? "-" : string.Join("+", s.Select(y => y.Kind + ":" + y.A)); };
            Is("pictures and videos to make", string.Join(" | ", new[] { "make a picture of a tiger in the rain", "create a short video about the monsoon", "generate a logo for my bakery", "make a youtube short video about cricket", "draw me a cute cat", "make a photo album folder", "make a website for a cafe" }.Select(step)),
               "media:picture | media:video | media:picture | media:video | media:picture | - | build:website");
            Is("research said in many ways", string.Join(" | ", new[] { "research electric scooters", "dig into the best budget laptops", "tell me everything about black holes", "search the web for cheap flights to goa", "find the latest news about the monsoon" }.Select(step)),
               "research:electric scooters | research:the best budget laptops | research:black holes | research:cheap flights to goa | research:the monsoon");
            Is("jobs for later go to the engine's schedule, not done now", string.Join(" | ", new[] { "tomorrow at 9 open youtube", "every morning at 9 open youtube and play the news", "tonight at 8 make a video about the match", "remind me in 10 minutes to call mum" }.Select(step)), "- | - | - | remind:call mum");
            Func<string, string> sum = x => Calc.Answer(x) ?? "-";
            Is("sums worked out at once", string.Join(" | ", new[] { "what's 15 percent of 2400", "what is 23 times 47", "calculate (2 + 3) * 4", "square root of 144", "100 divided by 8", "2 to the power of 10", "what is 1,250 plus 3,750", "5 into 3", "what's the time", "what is 2026", "calculate my taxes", "what is 5 divided by 0" }.Select(sum)),
               "15 percent of 2,400 is 360. | That's 1,081. | That's 20. | That's 12. | That's 12.5. | That's 1,024. | That's 5,000. | That's 15. | - | - | - | That can't be worked out.");
            Is("switches", string.Join(" | ", new[] { "turn on dark mode", "switch to light mode", "turn off dark mode", "turn off wifi", "turn bluetooth on", "disable wi-fi", "how much space is left on my laptop", "is my disk full", "what is 7 times 8" }.Select(step)),
               "theme:dark | theme:light | theme:light | radio:wifi | radio:bluetooth | radio:wifi | space: | space: | say:That's 56.");
            Is("Lumisk's own browser", string.Join(" | ", new[] { "open your browser", "use your own browser and go to wikipedia.org", "open lumisk's browser" }.Select(step)), "ownbrowser: | ownbrowser:wikipedia.org | ownbrowser:");
            Is("going back, only when told", string.Join(" ", new[] { "go back", "that's all thanks", "okay bye", "you can go now", "go back to the home page", "open notepad" }.Select(x => Commands.GoBack(x) ? "Y" : "n")), "Y Y Y Y n n");
            Is("noise isn't a command while staying", string.Join(" ", new[] { "hmm", "", "open notepad", "yes", "stop", "uh" }.Select(x => Commands.Chatter(x) ? "Y" : "n")), "Y Y n n n Y");
        }

        static void Pictures(string dir)
        {
            Directory.CreateDirectory(dir);
            var h = new Hud(); IntPtr made = h.Handle; double t = 0;
            Action<string, Mood, string, string> shot = (name, m, a, b) =>
            {
                h.Put(m, a, b, 0, m == Mood.Listening || m == Mood.Thinking);
                for (int i = 0; i < 45; i++) { t += 0.35; h.Loudness((float)Math.Max(0, 0.45 + 0.4 * Math.Sin(t) + 0.2 * Math.Sin(t * 2.7))); h.Snapshot(1).Dispose(); }
                using (Bitmap raw = h.Snapshot(1)) using (var bmp = new Bitmap(raw.Width, raw.Height)) { using (Graphics g = Graphics.FromImage(bmp)) { using (var back = new System.Drawing.Drawing2D.LinearGradientBrush(new Rectangle(0, 0, raw.Width, raw.Height), Color.FromArgb(150, 175, 205), Color.FromArgb(225, 215, 200), 30f)) g.FillRectangle(back, 0, 0, raw.Width, raw.Height); g.DrawImage(raw, 0, 0); } bmp.Save(Path.Combine(dir, name + ".png"), ImageFormat.Png); }
            };
            shot("listening", Mood.Listening, "Listening", ""); h.Chip("Your voice");
            shot("hearing", Mood.Listening, "Listening", "open Claude and type hi, then tell me");
            shot("thinking", Mood.Thinking, "Working", "Open Claude and type hii");
            using (var page = new Bitmap(1366, 768)) { using (Graphics g = Graphics.FromImage(page)) using (var font = new Font("Segoe UI", 40)) { g.Clear(Color.White); g.FillRectangle(Brushes.SteelBlue, 0, 0, 1366, 90); g.DrawString("A page you asked about", font, Brushes.Black, 90, 200); }
                h.Put(Mood.Looking, "", ""); h.Picture(Eyes.Thumb(page)); h.Chip("Your screen"); shot("looking", Mood.Looking, "Looking at your screen", "What does this error mean?"); }
            h.Put(Mood.Hidden, "", ""); h.Snapshot(20); h.Job("Moving the PDFs into Documents, Bills"); shot("working", Mood.Hidden, "", "");
            var study = new Mission { Title = "Best phones under 20000", Kind = "research", Began = DateTime.UtcNow.AddSeconds(-24) }; Feed(study, "plan|{'steps':[{'id':'search','title':'Search the web'},{'id':'read','title':'Read the best pages'},{'id':'write','title':'Write it up'}]}", "model_selected|{'model':{'name':'Example model'}}", "subtask|{'id':'search','status':'done'}", "subtask|{'id':'read','status':'running'}");
            foreach (string site in new[] { "one.example", "reviews.example", "phones.example", "news.example", "slow-site.example" }) Feed(study, "tool_call|{'id':'" + site + "','tool':'browse','input':{'url':'https://" + site + "/a'}}"); foreach (string site in new[] { "one.example", "reviews.example" }) Feed(study, "tool_result|{'id':'x','ok':true,'input':{'url':'https://" + site + "/a'}}"); Feed(study, "tool_result|{'id':'x','ok':false,'input':{'url':'https://news.example/a'}}");
            h.Follow(study); shot("mission-research", Mood.Hidden, "", "");
            var page2 = new Mission { Title = "Website for a coffee shop", Kind = "website", Began = DateTime.UtcNow.AddSeconds(-71) }; Feed(page2, "plan|{'steps':[{'id':'plan','title':'Plan the site'},{'id':'copy','title':'Write the copy'},{'id':'design','title':'Design the look'},{'id':'code','title':'Build the page'}]}", "model_selected|{'model':{'name':'Example model'}}", "subtask|{'id':'plan','status':'done'}", "subtask|{'id':'copy','status':'done'}", "subtask|{'id':'design','status':'failed'}", "subtask|{'id':'code','status':'running'}");
            h.Follow(page2); shot("mission-building", Mood.Hidden, "", ""); h.Follow(null);
            shot("speaking-with-job", Mood.Speaking, "Lumisk", "Paris is the capital of France."); h.Job("");
            h.Put(Mood.Listening, "", ""); h.Progress(2, 4); shot("teaching", Mood.Listening, "Learning your voice", "Good. Again: “hey Lumisk”"); h.Progress(0, 0);
            shot("speaking", Mood.Speaking, "Lumisk", "Good morning Aarav. It's 9:05 AM on Tuesday, December 22. Today: Call mum at 5 PM. The battery is at 82 percent, and it's plugged in.");
            string tall = string.Join(" ", Enumerable.Range(1, 14).Select(i => "Point " + i + ": here is one more part of the answer, said in plain words so it is easy to follow."));
            shot("long-answer-start", Mood.Speaking, "Lumisk", tall);
            for (int i = 1; i <= 7; i++) { string[] said = ("Point " + i + ": here is one more part of the answer, said in plain words so it is easy to follow.").Split(' '); for (int n = 1; n <= said.Length; n++) h.Reading(string.Join(" ", said.Take(n))); }   // as the voice says it, sentence by sentence
            Console.WriteLine("follows the voice: " + h.Scroll + " (first line shown / lines / lines on screen)"); shot("long-answer-following-the-voice", Mood.Speaking, "Lumisk", tall);
            shot("staying", Mood.Listening, "Listening · say \"go back\" when you're done", "Paris is the capital of France.");
            shot("asking", Mood.Asking, "Shall I?", "Run this command on this laptop:\nGet-ChildItem Downloads | Sort-Object Length");
            h.Answers("Done", "Stop"); shot("your-turn", Mood.Asking, "Your turn", "Sign in to Uplika in the window that's open, then say done."); h.Answers(null, null);
            foreach (var p in new[] { Tuple.Create("pointer", -1.0), Tuple.Create("pointer-tap", 0.14) })
                using (Bitmap raw = Pointer.Picture("Send", p.Item2)) using (var bmp = new Bitmap(raw.Width * 2, raw.Height * 2)) { using (Graphics g = Graphics.FromImage(bmp)) { g.Clear(Color.FromArgb(236, 238, 242)); g.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.NearestNeighbor; g.DrawImage(raw, 0, 0, bmp.Width, bmp.Height); } bmp.Save(Path.Combine(dir, p.Item1 + ".png"), ImageFormat.Png); }
            var time = System.Diagnostics.Stopwatch.StartNew(); h.Put(Mood.Listening, "Listening", "how fast is one frame"); h.Snapshot(3); time.Restart(); using (var b = new Bitmap(1200, 700)) using (Graphics g = Graphics.FromImage(b)) for (int i = 0; i < 50; i++) h.Draw(g); Console.WriteLine("one frame: " + time.ElapsedMilliseconds / 50.0 + " ms");
            h.Put(Mood.Hidden, "", ""); h.Snapshot(20);
        }

        static void AppIcon(string file)
        {
            var sizes = new[] { 256, 64, 48, 32, 16 }; var images = new List<byte[]>();
            foreach (int n in sizes) using (var b = new Bitmap(n, n)) using (var ms = new MemoryStream())
            {
                using (Graphics g = Graphics.FromImage(b)) { g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias; using (var back = new SolidBrush(Look.Ink)) g.FillEllipse(back, 0, 0, n - 1, n - 1); Look.Mark(g, new RectangleF(n * 0.2f, n * 0.2f, n * 0.6f, n * 0.6f), Look.Gold); }
                b.Save(ms, ImageFormat.Png); images.Add(ms.ToArray());
            }
            using (var w = new BinaryWriter(File.Create(file)))
            {
                w.Write((short)0); w.Write((short)1); w.Write((short)sizes.Length); int at = 6 + 16 * sizes.Length;
                for (int i = 0; i < sizes.Length; i++) { w.Write((byte)(sizes[i] % 256)); w.Write((byte)(sizes[i] % 256)); w.Write((short)0); w.Write((short)1); w.Write((short)32); w.Write(images[i].Length); w.Write(at); at += images[i].Length; }
                foreach (byte[] i in images) w.Write(i);
            }
        }

        // ------------------------------------------------------------------ hands: on a window of its own, never your apps
        static void Stage()
        {
            var f = new Form { Text = "Lumisk stage", Size = new Size(620, 560), StartPosition = FormStartPosition.CenterScreen, Font = new Font("Segoe UI", 10) };
            var said = new Label { Name = "said", Text = "Nothing yet", Location = new Point(20, 460), AutoSize = true }; int y = 16;
            Action<Control, int> put = (c, h) => { c.Location = new Point(20, y); if (!(c is Label)) c.Width = 260; f.Controls.Add(c); y += h; };
            put(new Label { Text = "Full name", AutoSize = true }, 24); var name = new TextBox { AccessibleName = "Full name" }; put(name, 34);
            put(new Label { Text = "Password", AutoSize = true }, 24); put(new TextBox { AccessibleName = "Password", UseSystemPasswordChar = true }, 38);
            var save = new Button { Text = "Save profile", Height = 32 }; save.Click += (s, e) => said.Text = "Saved " + name.Text; put(save, 40);
            var weekly = new CheckBox { Text = "Weekly email" }; weekly.CheckedChanged += (s, e) => said.Text = "Weekly " + weekly.Checked; put(weekly, 32);
            var del = new Button { Text = "Delete account", Height = 32 }; del.Click += (s, e) => said.Text = "DELETED"; put(del, 40);
            put(new Button { Text = "Not ready", Height = 32, Enabled = false }, 40);
            var list = new ListBox { Height = 90, AccessibleName = "Songs" }; for (int i = 1; i <= 40; i++) list.Items.Add("Song number " + i); list.SelectedIndexChanged += (s, e) => said.Text = "Picked " + list.SelectedItem; put(list, 100);
            f.Controls.Add(said); name.KeyDown += (s, e) => { if (e.KeyCode == Keys.Enter) { said.Text = "Entered " + name.Text; e.SuppressKeyPress = true; } };
            var end = new System.Windows.Forms.Timer { Interval = 90000, Enabled = true }; end.Tick += (s, e) => f.Close(); Application.Run(f);
        }

        static string Hand(string json, out IDictionary<string, object> r) { r = Json.Read(Hands.Answer(json.Replace((char)39, (char)34))); return Json.Str(r, "output"); }

        static void HandsWork(bool show)
        {
            Is("what needs a yes", string.Join("", new[] { "Pay now", "Place your order", "Buy now", "Delete", "Delete account", "Empty Recycle Bin", "Don't save", "Confirm and pay", "Proceed to pay ₹499", "Save", "Send", "Play", "Buying guide", "Delivery", "Payment options", "How to pay your bills online", "Search", "Next" }.Select(x => Hands.Risky(x) ? "y" : "n")), "yyyyyyyyynnnnnnnnn");
            var things = new List<Thing> { new Thing { N = 1, Kind = "button", Name = "Sign in" }, new Thing { N = 2, Kind = "link", Name = "Sign up for free" }, new Thing { N = 3, Kind = "box", Name = "Search" }, new Thing { N = 4, Kind = "button", Name = "Search" }, new Thing { N = 5, Kind = "link", Name = "Lofi hip hop radio - beats to relax/study to 12 hours" }, new Thing { N = 6, Kind = "tab", Name = "Videos" }, new Thing { N = 7, Kind = "button", Name = "Subscribe to Lofi Girl" } };
            foreach (Thing t in things) t.At = new Rectangle(0, 0, 50, 20);
            Is("the right thing by name", string.Join(" ", new[] { "sign in", "the search box", "search", "search button", "lofi hip hop", "videos tab", "beats to study", "sign up", "logout", "3", "[2]" }.Select(x => { Thing t = Hands.Pick(things, x); return t == null ? "-" : t.N.ToString(); })), "1 3 4 4 5 6 5 2 - 3 2");
            Is("a word heard a little wrong still finds it", string.Join(" ", new[] { "subscibe", "serch box", "lofi radoi", "sing" }.Select(x => { Thing t = Hands.Pick(things, x); return t == null ? "-" : t.N.ToString(); })), "7 3 5 -");
            Is("granting access or agreeing to terms needs a yes", string.Join("", new[] { "Allow access", "Authorize app", "I agree", "Accept all", "Grant access", "Allowed", "Agreement details", "Accepted payment methods" }.Select(x => Hands.Risky(x) ? "y" : "n")), "yyyyynnn");
            Is("the real address behind a search link", Hands.Direct("https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa%3Fb%3D1&rut=x") + " " + Hands.Direct("https://www.bing.com/ck/a?!&&p=1&u=a1aHR0cHM6Ly9leGFtcGxlLmNvbS9h&ntb=1"), "https://example.com/a?b=1 https://example.com/a");
            var stage = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(Application.ExecutablePath, "stage") { UseShellExecute = false });
            try
            {
                for (int i = 0; i < 60 && Pc.FindWindow("Lumisk stage") == null; i++) Thread.Sleep(150);
                IDictionary<string, object> r; const string w = ",'window':'Lumisk stage'}"; var time = System.Diagnostics.Stopwatch.StartNew();
                string see = Hand("{'do':'see'" + w, out r); long first = time.ElapsedMilliseconds; if (show) Console.WriteLine(see);
                Is("sees every control by name", string.Join("", new[] { "box \"Full name\"", "\"Password\" (password", "button \"Save profile\"", "checkbox \"Weekly email\" (off)", "button \"Not ready\" (greyed out)", "item \"Song number 1\"", "Nothing yet" }.Select(x => see.Contains(x) ? "y" : "n")), "yyyyyyy");
                time.Restart(); Hand("{'do':'see'" + w, out r); long again = time.ElapsedMilliseconds;
                Hand("{'do':'fill','on':'full name','text':'Zoë हिन्दी 😀'" + w, out r); time.Restart(); string pressed = Hand("{'do':'press','on':'save profile'" + w, out r); long press = time.ElapsedMilliseconds;
                Is("fills a box and presses a button, any language", (pressed.StartsWith("Pressed \"Save profile\"") + " " + Hand("{'do':'see','find':'saved'" + w, out r).Contains("Saved Zoë हिन्दी 😀")), "True True");
                Hand("{'do':'press','on':'weekly email'" + w, out r); Is("ticks a box", Hand("{'do':'see','find':'weekly'" + w, out r).Contains("(on)").ToString(), "True");
                Hand("{'do':'fill','on':'full name','text':'again','enter':'true'" + w, out r); Is("replaces the text and presses Enter", Hand("{'do':'see'" + w, out r).Contains("Entered again").ToString(), "True");
                Hand("{'do':'press','on':'delete account'" + w, out r); Is("asks before what can't be undone", Json.Str(r, "ok") + " " + Json.Str(r, "needs_ok") + " " + Hand("{'do':'see'" + w, out r).Contains("DELETED"), "False Press \"Delete account\" in LumiskTests False");
                Hand("{'do':'press','on':'delete account','sure':true" + w, out r); Is("and does it after a yes", Hand("{'do':'see'" + w, out r).Contains("DELETED").ToString(), "True");
                Hand("{'do':'fill','on':'password','text':'x'" + w, out r); Is("never types in a password box", Json.Str(r, "ok") + " " + Json.Str(r, "output"), "False That's a password box. Only you should type there.");
                Hand("{'do':'press','on':'not ready'" + w, out r); Is("says when it's greyed out", Json.Str(r, "output"), "\"Not ready\" is greyed out right now.");
                Hand("{'do':'press','on':'the moon'" + w, out r); Is("says when it isn't there", Json.Str(r, "output"), "I can't see \"the moon\" on Lumisk stage.");
                Hand("{'do':'scroll','to':'bottom'" + w, out r); see = Hand("{'do':'see','find':'song'" + w, out r); Is("scrolls a list to the end", see.Contains("Song number 40").ToString(), "True");
                Hand("{'do':'press','on':'song number 39'" + w, out r); if (show) Console.WriteLine(Regex.Replace(Json.Str(r, "output"), "Other open.*", "")); Is("picks from a list", Hand("{'do':'see','find':'picked'" + w, out r).Contains("Picked Song number 39").ToString(), "True");
                Console.WriteLine("see: first " + first + " ms, then " + again + " ms; press and look again: " + press + " ms");
                // Lumisk's own pointer: it goes to what it presses, and clicks still land on the window under it.
                Pointer.On = true; IntPtr stageWindow = Pc.FindWindow("Lumisk stage").Handle; Thing save = Hands.Look(stageWindow).First(x => x.Name == "Save profile");
                Point mid = new Point(save.At.X + save.At.Width / 2, save.At.Y + save.At.Height / 2);
                time.Restart(); Hand("{'do':'press','on':'save profile'" + w, out r); long pointed = time.ElapsedMilliseconds;
                Is("the pointer goes to what it presses", (Pointer.Showing && Math.Abs(Pointer.At.X - mid.X) <= 2 && Math.Abs(Pointer.At.Y - mid.Y) <= 2) + " " + Json.Str(r, "ok"), "True True");
                Is("a click there still lands on the window under the pointer", (Hands.TopAt(mid.X, mid.Y) == stageWindow).ToString(), "True");
                Thing weekly = Hands.Look(stageWindow).First(x => x.Name == "Weekly email"); bool wasOn = Hand("{'do':'see','find':'weekly'" + w, out r).Contains("(on)");
                Point mouse; GetCursorPos(out mouse); Pc.Front(stageWindow); Thread.Sleep(150);
                Hands.ClickAt(weekly.At.X + 8, weekly.At.Y + weekly.At.Height / 2, false, false, true); Thread.Sleep(250);
                Point after; GetCursorPos(out after);
                Point tapped = new Point(weekly.At.X + 8, weekly.At.Y + weekly.At.Height / 2);
                bool left = Math.Abs(after.X - tapped.X) + Math.Abs(after.Y - tapped.Y) > 12 || Math.Abs(mouse.X - tapped.X) + Math.Abs(mouse.Y - tapped.Y) <= 12;   // yours went back (or you moved it yourself)
                Is("a real click goes through it, and your mouse goes back", (Hand("{'do':'see','find':'weekly'" + w, out r).Contains("(on)") != wasOn) + " " + left, "True True");
                Console.WriteLine("press with the pointer: " + pointed + " ms");
            }
            finally { if (!stage.HasExited) stage.Kill(); }
        }

        /// <summary>A real search in a real browser window, with an empty profile of its own that is removed afterwards.</summary>
        static void Browsing(bool show)
        {
            string dir = Path.Combine(Path.GetTempPath(), "lumisk-browser-" + Guid.NewGuid().ToString("N")); Directory.CreateDirectory(dir);
            Hands.BrowserArgs = "--user-data-dir=\"" + dir + "\" --window-position=-3000,40 --window-size=1000,800 --disable-features=CalculateNativeWinOcclusion --inprivate --disable-sync --no-first-run --no-default-browser-check";   // InPrivate: Edge signs a new profile in by itself otherwise
            try
            {
                var time = System.Diagnostics.Stopwatch.StartNew(); string page; List<Found> found = Hands.Search("how do solar panels work", out page); Console.WriteLine("search: " + time.ElapsedMilliseconds + " ms, " + found.Count + " results");
                if (show) foreach (Found f in found) Console.WriteLine("  " + f.Title + " | " + Hands.Host(f.Url));
                Is("results, not the search page's own menu", found.Any(f => Regex.IsMatch(Hands.Host(f.Url), "^(?:apps.apple.com|play.google.com|duck.ai)$")).ToString(), "False");
                Is("a search finds pages to read", (found.Count >= 4) + " " + found.All(f => Hands.Host(f.Url) != "" && Hands.Host(f.Url) != "duckduckgo.com") + " " + found.All(f => f.Title.Trim() != ""), "True True True"); Is("and reads the words on the page", (page.IndexOf("solar", StringComparison.OrdinalIgnoreCase) >= 0).ToString(), "True");
                time.Restart(); IntPtr h = Hands.OpenWindow("https://example.com/", x => Hands.Links(x, false).Count > 0, 28); Console.WriteLine("open and read a page: " + time.ElapsedMilliseconds + " ms");
                Is("opens a page and reads it", Hands.Page(h).Contains("Example Domain").ToString(), "True"); List<Found> links = Hands.Links(h, true); Is("finds its links", links.Count > 0 && Hands.Host(links[0].Url).EndsWith("iana.org") ? "yes" : "no", "yes");
            }
            finally
            {
                foreach (Window w in Pc.Windows().Where(w => Hands.IsBrowser(w.Process) && Ours(w.Handle, dir))) Pc.Ask(w.Handle);
                Thread.Sleep(1500); using (var q = new System.Management.ManagementObjectSearcher("SELECT ProcessId, CommandLine FROM Win32_Process WHERE Name='msedge.exe' OR Name='chrome.exe'"))
                    foreach (System.Management.ManagementObject o in q.Get()) if ((o["CommandLine"] as string ?? "").Contains(Path.GetFileName(dir))) try { System.Diagnostics.Process.GetProcessById(Convert.ToInt32(o["ProcessId"])).Kill(); } catch (Exception) { }
                Hands.BrowserArgs = ""; for (int i = 0; i < 20 && Directory.Exists(dir); i++) { Thread.Sleep(400); try { Directory.Delete(dir, true); } catch (IOException) { } catch (UnauthorizedAccessException) { } }
                if (Directory.Exists(dir)) Console.WriteLine("left behind: " + dir);
            }
        }

        [System.Runtime.InteropServices.DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr h, out int id);
        [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool GetCursorPos(out Point p);
        [System.Runtime.InteropServices.DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
        /// <summary>Is this window from the browser we started, by the profile folder it was started with?</summary>
        static bool Ours(IntPtr h, string dir)
        {
            int id; GetWindowThreadProcessId(h, out id);
            using (var q = new System.Management.ManagementObjectSearcher("SELECT CommandLine FROM Win32_Process WHERE ProcessId=" + id)) foreach (System.Management.ManagementObject o in q.Get()) return (o["CommandLine"] as string ?? "").Contains(Path.GetFileName(dir));
            return false;
        }

        /// <summary>Do one command for real, with no microphone or voice, and print what Lumisk says. For trying things by hand.</summary>
        static void DoIt(string folder, string text)
        {
            var a = new Assistant(folder, false, false); bool busy = true;
            a.Said += t => Console.WriteLine("LUMISK: " + t); a.Rested += () => { busy = false; };
            a.Do(text);
            for (DateTime until = DateTime.UtcNow.AddSeconds(100); busy && DateTime.UtcNow < until; Thread.Sleep(15)) Application.DoEvents();
        }

        [STAThread]
        static int Main(string[] args)
        {
            Console.OutputEncoding = System.Text.Encoding.UTF8;
            Application.EnableVisualStyles();
            string what = args.Length > 0 ? args[0] : "all";
            if (what == "icon") { AppIcon(args[1]); return 0; }
            if (what == "pictures") { Pictures(args[1]); return 0; }
            if (what == "hear")
            {
                using (new Control()) { }
                Ears.Trace = t => Console.WriteLine("      " + t);
                foreach (string t in args.Skip(3)) Console.WriteLine(t + "  =>  " + Listen((Hearing)Enum.Parse(typeof(Hearing), args[2]), Speak("Microsoft " + args[1] + " Desktop", 0, t), args[2] == "Command"));
                return 0;
            }
            if (what == "say")  // generated speech through the real transcription service
            {
                var brain = new Brain(args[1]); Console.WriteLine("ready " + brain.Wake() + ", known " + brain.Hello() + ", transcribes " + brain.Stt);
                foreach (string s in args.Skip(2)) Console.WriteLine(s + "  =>  " + Commands.StripWake(brain.Transcribe(Speak("Microsoft David Desktop", 0, s), "Lumisk, Claude, WhatsApp") ?? "(nothing)"));
                return 0;
            }
            if (what == "see") { See(args[1]); return 0; }
            if (what == "keeplink")  // a Lumisk folder, seconds: keeps Link on, as the app does, but checks every second
            {
                var brain = new Brain(args[1]); brain.StartLink(); System.Threading.Tasks.Task.Run(() => brain.KeepLink(Console.WriteLine, 1000));
                Thread.Sleep(int.Parse(args[2]) * 1000); brain.Quit(); return 0;
            }
            if (what == "do") { DoIt(args[1], args[2]); return 0; }
            if (what == "stage") { Stage(); return 0; }
            if (what == "hands" || what == "browser") HandsProgram.SetProcessDPIAware();
            if (what == "keep") { var a = Json.Read(File.ReadAllText(args[2])); object list; var pages = new List<Found>(); if (a.TryGetValue("sources", out list) && list is System.Collections.IEnumerable) foreach (object o in (System.Collections.IEnumerable)list) { var s = (IDictionary<string, object>)o; pages.Add(new Found { Title = Json.Str(s, "title"), Url = Json.Str(s, "url") }); }
                string answer = Json.Str(a, "answer"), page = args[1] == "website" ? Keep.Page(answer) : null; string[] two = Keep.Split(answer);
                Console.WriteLine(args[1] == "website" ? page == null ? "NO PAGE" : Keep.Build(Json.Str(a, "title"), page) : Keep.Report(Json.Str(a, "title"), Keep.ReportPage(Json.Str(a, "title"), two[0], two[1], pages, Json.Str(a, "model"), DateTime.Now)) + "\nSAID: " + two[0]); return 0; }
            if (what == "browser") Browsing(args.Contains("--show"));
            if (what == "hands") HandsWork(args.Contains("--show"));
            using (new Control()) { }  // gives this thread its UI context, as in the app
            if (what == "all" || what == "words") { Parsing(); Apps(); Making(); }
            foreach (string v in new[] { "David", "Zira" }) if (what == "all" || (what == "hearing" && (args.Length < 2 || args[1] == v))) InARoom(v, args.Contains("--show"));
            foreach (string v in new[] { "Heera", "Ravi", "Mark" }) if (what == "all" || (what == "learning" && (args.Length < 2 || args[1] == v))) Learns(v);
            foreach (string v in new[] { "Heera", "Ravi" }) if (what == "all" || (what == "live" && (args.Length < 2 || args[1] == v))) Live(v);
            if (what == "all" || what == "answers") Answers();
            Console.WriteLine(passed + " passed, " + failed + " failed");
            return failed == 0 ? 0 : 1;
        }
    }
}
