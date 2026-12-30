// The Lumisk engine: picks the best AI model for a question, and does longer jobs on this computer through
// Lumisk Link. The app signs in with the key this computer got when its owner pressed Allow; no AI keys live here.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;

namespace Lumisk
{
    public static class Json
    {
        static JavaScriptSerializer S { get { return new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 }; } }
        public static string Write(object o) { return S.Serialize(o); }
        public static Dictionary<string, object> Read(string s) { try { return S.Deserialize<Dictionary<string, object>>(s) ?? new Dictionary<string, object>(); } catch (Exception) { return new Dictionary<string, object>(); } }
        public static T To<T>(string s) { return S.Deserialize<T>(s); }
        public static string Str(IDictionary<string, object> d, string key) { object v; return d != null && d.TryGetValue(key, out v) && v != null ? v.ToString() : ""; }
        public static IDictionary<string, object> Obj(IDictionary<string, object> d, string key) { object v; return d != null && d.TryGetValue(key, out v) ? v as IDictionary<string, object> : null; }
    }

    /// <summary>One request to the engine, so it can be followed or stopped while others go on.</summary>
    public class Call
    {
        internal volatile string Task = ""; internal volatile HttpWebRequest Request; internal volatile bool Stopped;
        public volatile string Conversation;
        public volatile int Steps;              // how much it has done on this computer
        public volatile string Doing = "";      // what it's doing now, in the engine's words
        public string[] Files = new string[0];  // pictures it should look at
        public string Mode = "auto";
        public bool Plain, Temporary, TrustVoice;
        public bool Own;                        // a conversation of its own, never mixed with what you're talking about
        public Action<string, IDictionary<string, object>> Event;   // everything the engine reports, for the mission panel
        public IDictionary<string, object> Result;                  // how it ended: sources, title, model
        public string[] Opened = new string[0];  // already opened while the sentence was being said
        public Action<string> Tell;              // a short line to say out loud while it works ("We'll use Uplika")
        public Func<string, bool> HandOver;      // the user's turn (sign in, a code): true when they say done
    }

    public class Brain
    {
        static readonly string Home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        static readonly string LinkConfig = Path.Combine(Environment.GetEnvironmentVariable("LUMISK_LINK_DIR") ?? Path.Combine(Home, ".lumisk-link"), "config.json");
        readonly string root;                            // the Lumisk folder, when it runs on this computer
        readonly List<Process> started = new List<Process>();
        Process site;
        string token = "", server = "";
        string conversation; DateTime conversationAt;
        public string Name = "";
        public bool Stt;

        public Brain(string lumiskFolder) { root = lumiskFolder; ServicePointManager.DefaultConnectionLimit = 8; ServicePointManager.Expect100Continue = false; ServicePointManager.SecurityProtocol |= (SecurityProtocolType)3072; }

        // ------------------------------------------------------------------ this computer's key
        public bool Paired { get { ReadKey(); return token.Length > 0; } }

        void ReadKey()
        {
            try
            {
                var c = Json.Read(File.ReadAllText(LinkConfig));
                server = Json.Str(c, "server").TrimEnd('/');
                var t = Json.Obj(c, "token");
                token = t == null ? Json.Str(c, "token") : Json.Str(t, "plain") != "" ? Json.Str(t, "plain")
                    : Encoding.UTF8.GetString(ProtectedData.Unprotect(Convert.FromBase64String(Json.Str(t, "dpapi")), null, DataProtectionScope.CurrentUser));
            }
            catch (Exception) { token = ""; }
        }

        bool Local { get { return server == "" || Regex.IsMatch(server, @"^http://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$"); } }
        string Base { get { return Website + "/api/engine"; } }  // the engine only answers through the website, never directly
        public string Website { get { return server == "" ? "http://localhost:3000" : server; } }

        // ------------------------------------------------------------------ keeping it running
        static bool Up(string url) { try { var r = (HttpWebRequest)WebRequest.Create(url); r.Proxy = null; r.Timeout = 3000; using (r.GetResponse()) return true; } catch (Exception) { return false; } }

        public bool Ready { get { return Up(Base + "/health"); } }

        Process Run(string exe, string args, string folder)
        {
            var p = Process.Start(new ProcessStartInfo(exe, args) { WorkingDirectory = folder, UseShellExecute = false, CreateNoWindow = true });
            lock (started) started.Add(p);
            return p;
        }

        /// <summary>Start Lumisk on this computer if it isn't running, and wait for it. False when it isn't ready in time
        /// (it keeps starting: the first time after a change it builds for a few minutes).</summary>
        public bool Wake(int seconds = 90)
        {
            ReadKey();
            if (Ready) return true;
            lock (started)
            {
                string node = Node();
                if (!Local || root == null || node == null) return false;
                if (site == null || site.HasExited) site = Run(node, "\"" + Path.Combine(root, "scripts", "fast.mjs") + "\" --only-here", root);
            }
            for (DateTime until = DateTime.UtcNow.AddSeconds(seconds); DateTime.UtcNow < until; Thread.Sleep(1000)) { if (Ready) return true; if (site.HasExited) return Ready; }
            return false;
        }

        static string Node()
        {
            foreach (string dir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';').Concat(new[] { @"C:\Program Files\nodejs" }))
                try { string f = Path.Combine(dir.Trim(), "node.exe"); if (File.Exists(f)) return f; } catch (ArgumentException) { }
            return null;
        }

        /// <summary>Lumisk Link does the longer jobs on this computer. A new copy replaces an older one by itself.</summary>
        public void StartLink()
        {
            string node = Node(), script = root == null ? "" : Path.Combine(root, "companion", "lumisk-link.mjs");
            if (node != null && File.Exists(script) && Paired) link = Run(node, "\"" + script + "\" start", Path.GetDirectoryName(script));
        }

        Process link; volatile bool closing;

        /// <summary>Is a copy of Lumisk Link running, whoever started it? It writes its process number in link.pid; a
        /// program that began after that was written only got the same number later.</summary>
        public bool LinkOn
        {
            get
            {
                Process mine = link;
                try { if (mine != null && !mine.HasExited) return true; } catch (Exception) { }
                try
                {
                    string file = Path.Combine(Path.GetDirectoryName(LinkConfig), "link.pid");
                    using (Process p = Process.GetProcessById(int.Parse(File.ReadAllText(file).Trim())))
                        return p.ProcessName.Equals("node", StringComparison.OrdinalIgnoreCase) && p.StartTime <= File.GetLastWriteTime(file).AddSeconds(2);
                }
                catch (Exception) { return false; }
            }
        }

        /// <summary>Start Link again whenever it has stopped, until the app closes. Off on two checks in a row, so one
        /// that is just starting is left alone; if it keeps stopping, the tries get further apart (up to ten minutes).
        /// It stays off when this computer was removed from Lumisk or the engine isn't running.</summary>
        public void KeepLink(Action<string> log, int everyMs = 30000)
        {
            int off = 0, wait = 2; DateTime startedAt = DateTime.MinValue;
            while (!closing)
            {
                Thread.Sleep(everyMs);
                if (closing) return;
                if (LinkOn) { off = 0; if ((DateTime.UtcNow - startedAt).TotalMilliseconds > everyMs * 10.0) wait = 2; continue; }
                if (++off < wait) continue;
                try { if (!Paired || !Hello() || closing) continue; StartLink(); log("laptop control had stopped: started it again"); }
                catch (Exception e) { log("laptop control didn't start: " + e.Message); }
                off = 0; startedAt = DateTime.UtcNow; wait = Math.Min(wait * 2, 20);
            }
        }

        public void Quit()
        {
            closing = true; Process[] all; lock (started) all = started.ToArray();
            foreach (Process p in all)
                try { if (!p.HasExited) Process.Start(new ProcessStartInfo("taskkill.exe", "/PID " + p.Id + " /T /F") { CreateNoWindow = true, UseShellExecute = false }); } catch (Exception) { }
        }

        // ------------------------------------------------------------------ talking to it
        HttpWebRequest Request(string method, string path, int timeoutMs)
        {
            var r = (HttpWebRequest)WebRequest.Create(Base + path);
            r.Method = method; r.Timeout = timeoutMs; r.ReadWriteTimeout = timeoutMs; r.UserAgent = "LumiskApp/1.0";
            if (Local) r.Proxy = null;
            r.Headers["X-Device-Token"] = token;
            return r;
        }

        /// <summary>A picture or video the engine made for us ("/api/engine/media/…"), at most 80 MB.</summary>
        public byte[] Fetch(string url)
        {
            string path = url.StartsWith("/api/engine/") ? url.Substring("/api/engine".Length) : url;
            if (!Regex.IsMatch(path, @"^/media/[a-f0-9]{32}\.(?:png|jpg|webp|svg|mp4)$")) throw new Problem("That file isn't one I made.");
            try
            {
                HttpWebRequest r = Request("GET", path, 120000);
                using (WebResponse res = r.GetResponse()) using (Stream s = res.GetResponseStream()) using (var ms = new MemoryStream())
                {
                    byte[] buf = new byte[65536]; int n;
                    while ((n = s.Read(buf, 0, buf.Length)) > 0) { ms.Write(buf, 0, n); if (ms.Length > 80L * 1024 * 1024) throw new Problem("That file is too big to keep."); }
                    return ms.ToArray();
                }
            }
            catch (WebException e) { throw Explain(e); }
        }

        static string Body(WebResponse r) { using (r) using (var s = new StreamReader(r.GetResponseStream(), Encoding.UTF8)) return s.ReadToEnd(); }

        static void Put(HttpWebRequest r, string type, byte[] data) { r.ContentType = type; r.ContentLength = data.Length; using (Stream s = r.GetRequestStream()) s.Write(data, 0, data.Length); }

        /// <summary>The engine's own words for what went wrong (they're written for people), or a plain sentence.</summary>
        static Problem Explain(WebException e)
        {
            if (e.Status == WebExceptionStatus.RequestCanceled) return new Problem("");
            if (e.Response != null) { string m = Json.Str(Json.Obj(Json.Read(Body(e.Response)), "error"), "message"); if (m != "") return new Problem(m); }
            return new Problem(e.Status == WebExceptionStatus.Timeout ? "That took too long, so I stopped." : "I can't reach the Lumisk engine right now.");
        }

        Dictionary<string, object> Post(string path, object body, int timeoutMs = 15000)
        {
            HttpWebRequest r = Request("POST", path, timeoutMs);
            try { Put(r, "application/json", Encoding.UTF8.GetBytes(Json.Write(body))); return Json.Read(Body(r.GetResponse())); }
            catch (WebException e) { throw Explain(e); }
        }

        /// <summary>Who this computer belongs to. False when its key no longer works.</summary>
        public bool Hello()
        {
            try { var me = Json.Read(Body(Request("GET", "/devices/link/me", 10000).GetResponse())); Name = Json.Str(me, "name"); Stt = Json.Str(me, "stt") == "True"; return true; }
            catch (WebException) { return false; }
        }

        /// <summary>What was said, word for word, from the engine's transcription service. Null when it isn't available.
        /// live: the words so far, while it's still being said (free, and quicker to give up).</summary>
        public string Transcribe(byte[] wav, string hint, bool live = false)
        {
            if (!Stt || token == "" || wav == null || wav.Length < 6000) return null;
            try { return Json.Str(Send(live ? "/voice/transcribe?live=1" : "/voice/transcribe", live ? 12000 : 15000, "audio", "speech.wav", "audio/wav", wav, new[] { "language", "en" }, new[] { "hint", hint }), "text"); }
            catch (WebException) { return null; }
        }

        Dictionary<string, object> Send(string path, int timeoutMs, string field, string name, string type, byte[] data, params string[][] fields)
        {
            string mark = "----lumisk" + Guid.NewGuid().ToString("N");
            var ms = new MemoryStream();
            Action<string> w = s => { byte[] b = Encoding.UTF8.GetBytes(s); ms.Write(b, 0, b.Length); };
            foreach (var f in fields) w("--" + mark + "\r\nContent-Disposition: form-data; name=\"" + f[0] + "\"\r\n\r\n" + f[1] + "\r\n");
            w("--" + mark + "\r\nContent-Disposition: form-data; name=\"" + field + "\"; filename=\"" + name + "\"\r\nContent-Type: " + type + "\r\n\r\n");
            ms.Write(data, 0, data.Length); w("\r\n--" + mark + "--\r\n");
            HttpWebRequest r = Request("POST", path, timeoutMs); Put(r, "multipart/form-data; boundary=" + mark, ms.ToArray());
            return Json.Read(Body(r.GetResponse()));
        }

        /// <summary>Send a picture it should look at. The engine deletes it by itself soon after. Returns its id.</summary>
        public string Show(byte[] jpeg, string name)
        {
            try { return Json.Str(Json.Obj(Send("/files", 30000, "file", name, "image/jpeg", jpeg), "file"), "id"); }
            catch (WebException e) { throw Explain(e); }
        }

        /// <summary>Start a new conversation (it also starts fresh after ten quiet minutes).</summary>
        public void Fresh() { conversation = null; }

        /// <summary>
        /// Ask the engine. onText gets the answer as it's written (replace: true starts it over), onStatus what it's doing,
        /// and ask is called when it needs a yes before something risky. Plain: only write an answer, never act on this
        /// computer (the message holds text from somewhere else). Temporary: keep it out of the chat history.
        /// </summary>
        public string Ask(string message, Call call, Action<string, bool> onText, Action<string> onStatus, Func<string, bool> ask)
        {
            if (token == "") throw new Problem("This laptop isn't connected yet. Open Lumisk, sign in and press Allow once.");
            if (conversation != null && DateTime.UtcNow - conversationAt > TimeSpan.FromMinutes(10)) conversation = null;
            var body = new Dictionary<string, object> { { "message", message }, { "voice", true }, { "hands_free", !call.Plain }, { "trust_voice", call.TrustVoice }, { "mode", call.Plain ? "chat" : call.Mode }, { "file_ids", call.Files } };
            if (call.Opened.Length > 0) body["opened"] = call.Opened;
            if (call.Temporary) body["temporary"] = true;
            else { if (call.Conversation == null && !call.Own) call.Conversation = conversation; if (call.Conversation != null) body["conversation_id"] = call.Conversation; }
            if (call.Stopped) return "";
            HttpWebRequest r = Request("POST", "/chat", 90000);   // the engine says something every 15 s: 90 s of nothing means the line is dead
            call.Request = r; call.Task = "";
            var text = new StringBuilder(); string error = null;
            try
            {
                Put(r, "application/json", Encoding.UTF8.GetBytes(Json.Write(body)));
                using (WebResponse res = r.GetResponse()) using (var s = new StreamReader(res.GetResponseStream(), Encoding.UTF8))
                {
                    string line, name = "";
                    while ((line = s.ReadLine()) != null)
                    {
                        if (line.StartsWith("event: ")) { name = line.Substring(7); continue; }
                        if (!line.StartsWith("data: ")) continue;
                        var d = Json.Read(line.Substring(6));
                        if (call.Event != null && (name != "token" && name != "replace" && name != "fallback" || Json.Str(d, "lane") == "" || Json.Str(d, "lane") == "main")) call.Event(name, d);
                        bool main = Json.Str(d, "lane") == "" || Json.Str(d, "lane") == "main";
                        if (name == "meta") { call.Task = Json.Str(d, "task_id"); if (!call.Temporary) { bool mine = !call.Own && call.Conversation == conversation; call.Conversation = Json.Str(d, "conversation_id"); if (mine) { conversation = call.Conversation; conversationAt = DateTime.UtcNow; } } }
                        else if (name == "agent_step") { call.Steps++; string t = Json.Str(d, "text").Trim(); if (t != "") call.Doing = t; onStatus(t != "" ? t : call.Doing != "" ? call.Doing : "Working on it"); }
                        else if (name == "token" && main) { text.Append(Json.Str(d, "text")); onText(Json.Str(d, "text"), false); }
                        else if (name == "replace" && main) { text.Clear(); text.Append(Json.Str(d, "text")); onText(text.ToString(), true); }
                        else if (name == "fallback" && main && Json.Str(d, "reset") == "True") { text.Clear(); onText("", true); }
                        else if (name == "thinking") { if (Json.Str(d, "stage") != "tools" && Json.Str(d, "stage") != "reasoning") onStatus(Json.Str(d, "text")); }
                        else if (name == "done") { call.Result = Json.Obj(d, "meta"); string whole = Json.Str(d, "content"); if (whole != "") { text.Clear(); text.Append(whole); } }
                        else if (name == "error") error = Json.Str(d, "message");
                        else if (name == "tell") { string t = Json.Str(d, "text").Trim(); if (t != "" && call.Tell != null) call.Tell(t); }
                        else if (name == "approval")
                        {
                            string kind = Json.Str(d, "action"); bool turn = kind == "handover";
                            bool yes = turn ? call.HandOver != null && call.HandOver(Json.Str(d, "text")) : ask(Json.Str(d, "text"));
                            // One yes to running commands covers this conversation; deleting, paying and the like ask every time.
                            try { Post("/devices/approvals/" + Json.Str(d, "approval_id"), new Dictionary<string, object> { { "allow", yes }, { "for_chat", yes && !turn && kind != "delete" && kind != "confirm" } }); }
                            catch (Problem) { /* it had already expired */ }
                        }
                    }
                }
            }
            catch (WebException e) { throw Explain(e); }
            catch (IOException) { if (text.Length == 0) throw new Problem("The connection to the engine dropped."); }
            finally { call.Request = null; if (call.Conversation == conversation) conversationAt = DateTime.UtcNow; }
            if (call.Stopped) return "";
            if (error != null && text.Length == 0) throw new Problem(error);
            return text.ToString();
        }

        /// <summary>A job goes on by itself: what you say next is a new conversation, until the job is done.</summary>
        public void Leave(Call call) { if (call.Conversation == conversation) conversation = null; }
        public void Return(Call call) { if (conversation == null) { conversation = call.Conversation; conversationAt = DateTime.UtcNow; } }

        /// <summary>Stop a request, here and on the engine.</summary>
        public void Stop(Call call)
        {
            if (call == null) return;
            call.Stopped = true; string t = call.Task; HttpWebRequest r = call.Request;
            if (r == null) return;
            call.Request = null;
            ThreadPool.QueueUserWorkItem(x => { try { if (!string.IsNullOrEmpty(t)) Post("/chat/stop/" + t, new Dictionary<string, object>()); } catch (Exception) { } r.Abort(); });
        }
    }
}
