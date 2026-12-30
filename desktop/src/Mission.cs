// Longer work, as it happens: the steps with their ticks and the pages being read, all taken from what the engine
// really reports. And what's left at the end: a research report or a project, saved in Documents.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;

namespace Lumisk
{
    public class Mission
    {
        public enum State { Waiting, Going, Done, Failed }
        public class Row { public string Id = "", Text = ""; public State Now; }
        public class Site { public string Url = "", Host = "", Title = ""; public State Now; }

        public string Title = "", Kind = ""; public DateTime Began = DateTime.UtcNow;
        readonly List<Row> rows = new List<Row>(); readonly List<Site> sites = new List<Site>();
        string model = ""; bool planned;
        public volatile int Version;   // goes up when something was added, so the panel knows to make room

        public string Model { get { lock (rows) return model; } }
        public List<Row> Rows(int most) { lock (rows) return rows.Skip(Math.Max(0, rows.Count - most)).Select(r => new Row { Id = r.Id, Text = r.Text, Now = r.Now }).ToList(); }
        public List<Site> Sites() { lock (rows) return sites.Select(s => new Site { Url = s.Url, Host = s.Host, Title = s.Title, Now = s.Now }).ToList(); }
        public int Count { get { lock (rows) return rows.Count; } }
        public bool HasSites { get { lock (rows) return sites.Count > 0; } }

        /// <summary>One event from the engine.</summary>
        public void Take(string name, IDictionary<string, object> d)
        {
            lock (rows)
            {
                string id = Json.Str(d, "id"); Row row;
                switch (name)
                {
                    case "model_selected": string by = Json.Str(Json.Obj(d, "model"), "name"); if (by != "") model = by; return;
                    case "plan":
                        object steps; if (!d.TryGetValue("steps", out steps) || !(steps is IEnumerable)) return; planned = true;
                        foreach (object o in (IEnumerable)steps) { var s = o as IDictionary<string, object>; if (s != null && rows.All(r => r.Id != Json.Str(s, "id"))) rows.Add(new Row { Id = Json.Str(s, "id"), Text = Json.Str(s, "title") }); }
                        break;
                    case "subtask":
                        row = rows.FirstOrDefault(r => r.Id == id); if (row == null) rows.Add(row = new Row { Id = id, Text = id == "polish" ? "Polish the design" : id == "check" ? "Fix what doesn't work" : Json.Str(d, "role") });
                        string how = Json.Str(d, "status"); row.Now = how == "done" ? State.Done : how == "failed" ? State.Failed : State.Going; break;
                    case "tool_call":
                        var input = Json.Obj(d, "input"); string tool = Json.Str(d, "tool"), url = Json.Str(input, "url");
                        if (planned && tool == "browse") { if (sites.Count < 12) sites.Add(new Site { Url = url, Host = Hands.Host(url), Now = State.Going }); break; }
                        if (planned && tool == "search") return;
                        rows.Add(new Row { Id = id, Text = Doing(tool, input), Now = State.Going }); break;
                    case "tool_result":
                        State end = Json.Str(d, "ok") == "True" ? State.Done : State.Failed;
                        foreach (Row r in rows.Where(r => r.Id == id && id != "")) r.Now = end;
                        string was = Json.Str(Json.Obj(d, "input"), "url"); Site site = sites.FirstOrDefault(s => s.Url == was && was != ""); if (site != null) { site.Now = end; site.Title = Json.Str(Json.Obj(d, "page"), "title"); } break;
                    case "fallback": string to = Json.Str(Json.Obj(d, "to"), "name"); if (to != "") model = to; return;
                    case "done": foreach (Row r in rows) if (r.Now == State.Going) r.Now = State.Done; break;
                    default: return;
                }
                Version++;
            }
        }

        static string Cut(string s, int most) { s = Regex.Replace(s ?? "", @"\s+", " ").Trim(); return s.Length > most ? s.Substring(0, most - 1) + "…" : s; }
        static string Leaf(string path) { string p = (path ?? "").TrimEnd('\\', '/'); int i = p.LastIndexOfAny(new[] { '\\', '/' }); return i >= 0 ? p.Substring(i + 1) : p; }

        /// <summary>A step in a few plain words.</summary>
        public static string Doing(string tool, IDictionary<string, object> a)
        {
            string on = Cut(Json.Str(a, "on"), 40), text = Cut(Json.Str(a, "text"), 40), path = Leaf(Json.Str(a, "path"));
            if (tool == "search") return "Search “" + Cut(Json.Str(a, "query"), 50) + "”"; if (tool == "browse") return "Read " + Hands.Host(Json.Str(a, "url"));
            if (tool == "run") return "Run " + Cut(Json.Str(a, "command"), 60); if (tool == "write") return "Write " + path; if (tool == "read") return "Read " + path;
            if (tool != "pc") return "Use " + (Json.Str(a, "tool") == "" ? tool : Json.Str(a, "tool"));
            switch (Json.Str(a, "action"))
            {
                case "see": return "Look at the window"; case "screen": return "Look at the screen"; case "page": return "Read the page"; case "windows": return "See what's open";
                case "press": return "Press “" + on + "”"; case "fill": return "Write “" + text + "” in " + on; case "type": return "Type “" + text + "”"; case "keys": return "Press " + Cut(Json.Str(a, "keys"), 30);
                case "click": return "Click"; case "scroll": return "Scroll " + Json.Str(a, "to"); case "wait": return "Wait a moment"; case "focus": return "Switch to " + Cut(Json.Str(a, "title"), 40);
                case "open": string target = Json.Str(a, "target"), host = Hands.Host(target); return "Open " + (host != "" ? host : Cut(Leaf(target), 50));
                case "run": return "Run " + Cut(Json.Str(a, "command"), 60); case "write": return "Write " + path; case "read": return "Read " + path; case "list": return "Look in " + path;
                case "mkdir": return "Make the folder " + path; case "move": return "Move " + Leaf(Json.Str(a, "from")); case "delete": return "Move " + path + " to the Recycle Bin";
            }
            return "Work on this laptop";
        }
    }

    /// <summary>What was made, kept in Documents, Lumisk Projects.</summary>
    public static class Keep
    {
        public static string Folder { get { return Environment.GetEnvironmentVariable("LUMISK_PROJECTS") ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "Lumisk Projects"); } }

        public static string Name(string title)
        {
            string n = Regex.Replace(Regex.Replace(title ?? "", @"[^\p{L}\p{M}\p{N} _-]+", " "), @"\s+", " ").Trim(); if (n.Length > 50) n = n.Substring(0, 50).Trim();
            return n == "" || Regex.IsMatch(n, @"^(?:con|prn|aux|nul|com\d|lpt\d)$", RegexOptions.IgnoreCase) ? "Project" : n;
        }

        /// <summary>The page inside an answer, or null.</summary>
        public static string Page(string answer)
        {
            Match m = Regex.Match(answer ?? "", @"```(?:html)?\s*\n([\s\S]*?<html[\s\S]*?)(?:\n```|$)", RegexOptions.IgnoreCase); if (m.Success) return m.Groups[1].Value.Trim();
            m = Regex.Match(answer ?? "", @"(?:<!doctype html[^>]*>\s*)?<html[\s\S]*?(?:</html>|$)", RegexOptions.IgnoreCase); return m.Success ? m.Value.Trim() : null;
        }

        /// <summary>Save a page as a project of its own. again: the file of an earlier version, which stays next to it as "previous.html".</summary>
        public static string Build(string title, string html, string again = null)
        {
            string file = again;
            if (file == null || !File.Exists(file))
            {
                string dir = Path.Combine(Folder, Name(title)), free = dir; for (int i = 2; Directory.Exists(free); i++) free = dir + " " + i;
                Directory.CreateDirectory(free); file = Path.Combine(free, "index.html");
            }
            else File.Copy(file, Path.Combine(Path.GetDirectoryName(file), "previous.html"), true);
            File.WriteAllText(file, html, new UTF8Encoding(false)); return file;
        }

        public static string Report(string title, string html)
        {
            string dir = Path.Combine(Folder, "Research"); Directory.CreateDirectory(dir); string name = Path.Combine(dir, Name(title)), file = name + ".html"; for (int i = 2; File.Exists(file); i++) file = name + " " + i + ".html";
            File.WriteAllText(file, html, new UTF8Encoding(false)); return file;
        }

        // ------------------------------------------------------------------ the report as a page
        static string E(string s) { return WebUtility.HtmlEncode(s ?? ""); }

        /// <summary>Bold, code, links and [2]. The text is made safe first: it was written from web pages.</summary>
        static string Inline(string s, int sources)
        {
            s = E(s); s = Regex.Replace(s, @"`([^`]+)`", "<code>$1</code>"); s = Regex.Replace(s, @"\*\*(.+?)\*\*", "<strong>$1</strong>"); s = Regex.Replace(s, @"(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])", "<em>$1</em>");
            s = Regex.Replace(s, @"\[([^\]]+)\]\((https?://[^\s)""'<>]+)\)", "<a href=\"$2\" rel=\"noopener noreferrer\">$1</a>");
            return Regex.Replace(s, @"\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]", m => string.Concat(m.Groups[1].Value.Split(',').Select(x => { int n; return int.TryParse(x.Trim(), out n) && n >= 1 && n <= sources ? "<a class=\"n\" href=\"#s" + n + "\">" + n + "</a>" : ""; })));
        }

        public static string Html(string markdown, int sources)
        {
            var o = new StringBuilder(); string[] lines = (markdown ?? "").Replace("\r", "").Split('\n'); string list = ""; var para = new List<string>();
            Action flush = () => { if (para.Count > 0) { o.Append("<p>" + Inline(string.Join(" ", para), sources) + "</p>\n"); para.Clear(); } if (list != "") { o.Append("</" + list + ">\n"); list = ""; } };
            for (int i = 0; i < lines.Length; i++)
            {
                string l = lines[i].Trim(); Match m;
                if (l.StartsWith("```")) { flush(); o.Append("<pre>"); for (i++; i < lines.Length && !lines[i].Trim().StartsWith("```"); i++) o.Append(E(lines[i]) + "\n"); o.Append("</pre>\n"); continue; }
                if (l == "" || Regex.IsMatch(l, @"^(?:-{3,}|\*{3,})$")) { flush(); continue; }
                if ((m = Regex.Match(l, @"^(#{1,4})\s+(.+?)#*$")).Success) { flush(); int n = Math.Max(2, m.Groups[1].Length); o.Append("<h" + n + ">" + Inline(m.Groups[2].Value, sources) + "</h" + n + ">\n"); continue; }
                if (l.StartsWith("|") && i + 1 < lines.Length && Regex.IsMatch(lines[i + 1], @"^\s*\|?[\s:|-]*-[\s:|-]*$"))
                {
                    flush(); Func<string, string, string> row = (x, tag) => "<tr>" + string.Concat(x.Trim().Trim('|').Split('|').Select(c => "<" + tag + ">" + Inline(c.Trim(), sources) + "</" + tag + ">")) + "</tr>\n";
                    o.Append("<div class=\"t\"><table>" + row(l, "th")); for (i += 2; i < lines.Length && lines[i].Trim().StartsWith("|"); i++) o.Append(row(lines[i], "td")); o.Append("</table></div>\n"); i--; continue;
                }
                if ((m = Regex.Match(l, @"^(?:([-*•])|\d+[.)])\s+(.+)$")).Success)
                {
                    string want = m.Groups[1].Success ? "ul" : "ol"; if (list != want) { flush(); o.Append("<" + want + ">\n"); list = want; } o.Append("<li>" + Inline(m.Groups[2].Value, sources) + "</li>\n"); continue;
                }
                if (l.StartsWith(">")) { flush(); o.Append("<blockquote>" + Inline(l.TrimStart('>', ' '), sources) + "</blockquote>\n"); continue; }
                if (list != "") flush(); para.Add(l);
            }
            flush(); return o.ToString();
        }

        const string Style = @"
:root{color-scheme:dark;--ink:#121211;--panel:#1b1a18;--line:#3a3834;--paper:#edebe5;--soft:#b9b6ae;--gold:#e9b44c}
*{box-sizing:border-box}body{margin:0;background:var(--ink);color:var(--paper);font:17px/1.65 'Segoe UI',system-ui,sans-serif}
main{max-width:1080px;margin:0 auto;padding:56px 28px 96px;display:grid;grid-template-columns:minmax(0,1fr) 270px;gap:56px}
header{grid-column:1/-1;border-bottom:1px solid var(--line);padding-bottom:36px}h1{font:600 clamp(30px,4.6vw,50px)/1.1 'Segoe UI',system-ui,sans-serif;margin:0 0 20px;max-width:20ch;text-wrap:balance}
.sum{font-size:21px;line-height:1.55;max-width:60ch;margin:0;color:var(--paper)}.meta{color:var(--soft);font-size:14px;margin:0 0 22px}
article{max-width:68ch}h2{font:600 25px/1.25 'Segoe UI',system-ui,sans-serif;margin:44px 0 12px}h3{font-size:19px;margin:28px 0 8px}h2:first-child{margin-top:0}
a{color:var(--gold);text-underline-offset:3px}.n{font:600 12px Consolas,monospace;text-decoration:none;border:1px solid var(--line);border-radius:4px;padding:1px 5px;margin-left:3px;vertical-align:2px}.n:hover,.n:focus-visible{background:var(--gold);color:var(--ink)}
.t{overflow-x:auto;margin:20px 0}table{border-collapse:collapse;width:100%;font-size:15.5px}th,td{text-align:left;padding:10px 14px 10px 0;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--soft);font-weight:600}
code,pre{font:14.5px Consolas,monospace;background:var(--panel);border-radius:4px}code{padding:2px 5px}pre{padding:16px;overflow-x:auto}blockquote{margin:20px 0;color:var(--soft);font-style:italic}
aside{font-size:14.5px;line-height:1.45}aside h2{font-size:16px;margin:0 0 14px}aside ol{list-style:none;margin:0;padding:0;position:sticky;top:24px}aside li{padding:12px 0;border-top:1px solid var(--line);display:grid;grid-template-columns:26px 1fr}aside li:target{background:var(--panel)}
aside b{font:600 12px Consolas,monospace;color:var(--gold);padding-top:3px}aside a{color:var(--paper);text-decoration:none}aside a:hover{text-decoration:underline}aside span{display:block;color:var(--soft);font-size:13px;overflow-wrap:anywhere}
@media(max-width:860px){main{grid-template-columns:1fr;gap:36px;padding:32px 20px 64px}}
@media print{:root{color-scheme:light;--ink:#fff;--panel:#f3f1ec;--line:#ccc;--paper:#111;--soft:#555;--gold:#7a5410}}";

        public static string ReportPage(string title, string summary, string markdown, List<Found> sources, string model, DateTime when)
        {
            var o = new StringBuilder("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\"><title>" + E(title) + "</title><style>" + Style + "</style></head>\n<body><main><header>");
            o.Append("<p class=\"meta\">" + E(when.ToString("d MMMM yyyy, h:mm tt")) + (sources.Count > 0 ? ", from " + sources.Count + (sources.Count == 1 ? " page" : " pages") : "") + (model == "" ? "" : ", written by " + E(model)) + "</p><h1>" + E(title) + "</h1><p class=\"sum\">" + Inline(summary, sources.Count) + "</p></header>\n<article>" + Html(markdown, sources.Count) + "</article>\n");
            if (sources.Count > 0) o.Append("<aside><h2 id=\"sources\">Read for this</h2><ol>" + string.Concat(sources.Select((s, i) => "<li id=\"s" + (i + 1) + "\"><b>" + (i + 1) + "</b><div><a href=\"" + (Hands.Host(s.Url) == "" ? "#" : E(s.Url)) + "\" rel=\"noopener noreferrer\">" + E(s.Title) + "</a><span>" + E(Hands.Host(s.Url)) + "</span></div></li>")) + "</ol></aside>");
            return o.Append("</main></body></html>\n").ToString();
        }

        /// <summary>The part to say out loud, and the rest. The engine puts a line with --- between them.</summary>
        public static string[] Split(string answer)
        {
            Match m = Regex.Match((answer ?? "").Replace("\r", ""), @"^([\s\S]{20,1200}?)\n\s*(?:-{3,}|\*{3,})\s*\n([\s\S]+)$"); if (m.Success) return new[] { Mouth.Clean(m.Groups[1].Value), m.Groups[2].Value.Trim() };
            string words = Mouth.Clean(Regex.Replace(answer ?? "", @"(?m)^#+.*$", "")); Match two = Regex.Match(words, @"^(?:.+?[.!?](?:\s+|$)){1,2}"); return new[] { two.Success ? two.Value.Trim() : words, (answer ?? "").Trim() };
        }
    }
}
