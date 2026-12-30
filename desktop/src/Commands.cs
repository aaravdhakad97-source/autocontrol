// Understands everyday commands on this computer, with no AI and no internet: "open Claude and type hi",
// "volume 40", "remind me in 10 minutes to call mum". Anything it doesn't know goes to the Lumisk engine.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.RegularExpressions;

namespace Lumisk
{
    /// <summary>One thing to do. A and B are its words (an app name, the text to type); N is a number (volume, or 1 = press Enter).</summary>
    public class Step
    {
        public string Kind = "", A = "", B = "";
        public int N = -1;
        public DateTime When;
        public Step(string kind, string a = "", string b = "", int n = -1) { Kind = kind; A = a; B = b; N = n; }
        public override string ToString()
        {
            return Kind + (A != "" ? "(" + A + (B != "" ? " | " + B : "") + ")" : B != "" ? "( | " + B + ")" : "") + (N >= 0 ? "#" + N : "");
        }
    }

    public static class Commands
    {
        const RegexOptions IC = RegexOptions.IgnoreCase | RegexOptions.CultureInvariant;
        const string Wake = @"^\W*(?:hey|hi|okay|ok|hay|a)\W+(?:l[uoe]+(?:m|n|w)?\w*)(?:\W+(?:m[aeiou]+[sx]\w{0,2}|meeks?|nisk|risk|disk)\b)?[\s,.!?:;-]*";
        const string Verbs = "open|launch|start|run|close|quit|exit|type|write|press|hit|search|google|play|pause|resume|skip|mute|unmute|turn|set|"
            + "take|lock|switch|minimi[sz]e|maximi[sz]e|show|remind|volume|brightness|go to|go back|go forward|tell me|what(?:'s| is)|click|tap|double[- ]click|right[- ]click|refresh|reload|copy|paste|undo|redo|select all|save|scroll|zoom|new tab|visit|fill";

        /// <summary>Words said after "hey Lumisk", however the transcript spelled the name.</summary>
        public static string StripWake(string text)
        {
            return Regex.Replace(text ?? "", Wake, "", IC).Trim();
        }

        /// <summary>The same when it's certain the name was said (it matched your voice): any spelling of it goes.</summary>
        public static string StripName(string text)
        {
            string t = StripWake(text);
            return t != (text ?? "").Trim() ? t : Regex.Replace(t, @"^\W*(?:hey|hi|okay|ok|hay|a|he)\W+[\w']+(?:\s+[\w']+)?\s*(?:[,.!?;:]+\s*|$)", "", IC).Trim();
        }

        /// <summary>Does this transcript really start by calling Lumisk? (The second check, after the sound of it.)</summary>
        public static bool HasWake(string text)
        {
            return Regex.IsMatch(text ?? "", @"^\W*(?:\w+\W+)?(?:l(?:u|oo|ou|o|e)m\w*|l(?:u|oo|ou|ew)\W?mi\w+|al+umi\w*)\b", IC);
        }

        /// <summary>A clear yes or a clear no, and nothing else. done: it's the user's turn, so "done" and "finished" are a yes too.</summary>
        public static bool? YesNo(string text, bool done = false)
        {
            string t = Regex.Replace((text ?? "").ToLowerInvariant(), @"[^\w' ]+", " ").Trim(); t = Regex.Replace(t, @"\s+", " ");
            if (done && Regex.IsMatch(t, @"^(?:(?:ok(?:ay)?|yes|yeah|right|so) )?(?:i'?m |i am |it'?s |i'?ve |i have |all )?(?:done|finished|signed in|logged in|ready)(?: now| it)?$")) return true;
            if (Regex.IsMatch(t, @"^(?:(?:yes|yeah|yep|yup|sure|okay|ok|please|do it|go ahead|allow(?: it)?|yes i do|of course)(?: |$))+$")) return true;
            if (Regex.IsMatch(t, @"^(?:no|nope|don't|stop|cancel|deny|never)\b")) return false;
            return null;
        }

        /// <summary>"go back", "that's all", "bye": stop staying and wait for "hey Lumisk" again.</summary>
        public static bool GoBack(string text)
        {
            string t = Clean(StripWake(text ?? ""));
            return Regex.IsMatch(t, @"^(?:(?:ok(?:ay)?|thanks|thank you|alright|no)[ ,]*)*(?:go back|you can go(?: back)?|go to sleep|sleep|stop listening|that'?s all(?: for now)?|that'?s it(?: for now)?|bye(?: bye)?|goodbye|see you(?: later)?|nothing(?: else)?|i'?m good|we'?re done|dismiss|hide)(?:[ ,]*(?:thanks|thank you|lumisk))*$", IC);
        }

        /// <summary>Said while it waits for the next thing but not for it: one stray word or a sound ("hmm", "yeah").</summary>
        public static bool Chatter(string text)
        {
            string t = Clean(StripWake(text ?? "")); if (t == "") return true;
            if (YesNo(t) != null || Regex.IsMatch(t, @"^(?:thanks|thank you|stop|wait|pause|cancel)$", IC)) return false;
            return Regex.Split(t, @"\s+").Length < 2 && Parse(t, DateTime.Now) == null;
        }

        /// <summary>"open Claude and type hi", said so far: the app to open at once, while the rest is still being said. Only when
        /// more words came after its name (so the name is complete), and never something that closes or deletes.</summary>
        public static string HeadStart(string words)
        {
            string t = Clean(StripWake(words));
            Match m = Regex.Match(t, @"^(?:(?:please |can you |could you |i want (?:you )?to |let'?s )*)(?:open|launch|start|go to|bring up)(?: up)?(?: the| my)? (.{2,40}?)(?: app| website| site)?(?:,|\s+(?:and|then|so|to)(?:\s|$))", IC);
            if (!m.Success) return null;
            string name = m.Groups[1].Value.Trim(' ', ',', '.');
            return Regex.IsMatch(name, @"\b(?:latest|last|recent|file|folder called|email|about|with|that|which|new tab|all)\b", IC) ? null : name;
        }

        static string Clean(string text)
        {
            string t = Regex.Replace(text ?? "", @"\s+", " ").Trim();
            t = Regex.Replace(t, @"^(?:please|now|then|so|um+|uh+|and|lumisk)[\s,]+", "", IC);
            t = Regex.Replace(t, @"^(?:can|could|would|will) you (?:please )?|^i want you to |^i(?:'d| would) like you to |^go ahead and ", "", IC);
            t = Regex.Replace(t, @"[\s,]+(?:please|for me|now|right now)[.!?]*$", "", IC);
            return t.Trim().TrimEnd('.', '!', '?', ',', ';').Trim();
        }

        const string Look4 = @"(?:(?:do|start) (?:some |a )?(?:deep |quick )?research (?:on|about|into)|research(?: on| about| into| for)?|investigate|look into|dig into|do (?:a |some )?deep dive (?:on|into)|find out (?:all |everything |more )?about|find out|tell me everything (?:you can find )?about|(?:search|browse) (?:the web|online|the internet) (?:for|about)|find (?:me )?(?:the )?(?:latest|best) (?:info|information|news) (?:on|about))\s+";

        /// <summary>"build me a website for a cafe": "website" (one page or app, designed and opened at once), "code" (a project with files, on this computer), or null.</summary>
        /// <summary>"make a picture of a tiger", "create a short video about rain": "picture" or "video", else null.</summary>
        public static string Media(string t)
        {
            Match m = Regex.Match(t, @"^(?:please )?(?:make|create|generate|draw|paint|render|produce|design|animate)(?: me| us)?(?: an?| the| some| one| another)?(?: (?:short|quick|little|small|nice|cool|beautiful|simple|new|realistic|funny|cute|\d+[- ]second))*\s+(?:(videos?|clips?|reels?|short films?|movies?|trailers?|slideshows?|(?:youtube |instagram |tiktok )?shorts? videos?|intro videos?)|(images?|pictures?|photos?|drawings?|paintings?|illustrations?|logos?|posters?|wallpapers?|thumbnails?|artworks?|icons?))\b(?! (?:folder|album|editor|app)\b)", IC);
            if (m.Success) return m.Groups[1].Success ? "video" : "picture";
            // "draw me a cute cat": drawing and painting are always pictures (but not drawing in the Paint app, or with the mouse).
            if (Regex.IsMatch(t, @"^(?:please )?(?:draw|paint|sketch|illustrate)(?: me| us)? \S", IC) && !Regex.IsMatch(t, @"\b(?:in (?:ms )?paint|with the (?:mouse|pointer|cursor)|on (?:the|my) screen|attention)\b", IC)) return "picture";
            return null;
        }

        public static string Making(string t)
        {
            if (!Regex.IsMatch(t, @"^(?:build|make|create|design|code|develop|program|write)\b(?: me| us)?(?: an?| the| my| some| another| one)?\b", IC) || Regex.IsMatch(t, @"\b(?:folder|playlist|reminder|appointment|event|shortcut|list of|notepad|in word|excel|document|spreadsheet|presentation)\b", IC)) return null;
            const string thing = @"(?:web ?sites?|web ?pages?|landing pages?|home ?page|portfolio|web ?app|online (?:store|shop)|apps?|application|dashboard|game|calculator|tracker|planner|to-?do list|quiz|timer|stopwatch|clock|converter|animation|simulation|visuali[sz](?:er|ation))";
            bool files = Regex.IsMatch(t, @"\b(?:python|node(?:\.?js)?|java|kotlin|flutter|c\+\+|c#|\.net|rust|golang|php|django|flask|fastapi|react native|script|(?:discord|telegram|whatsapp) bot|bot|extension|command[- ]line|cli|desktop app|windows app|program|exe|api|back ?end|server|code|project|repo)\b", IC);
            if (files && Regex.IsMatch(t, @"\b(?:python|java|kotlin|flutter|c\+\+|c#|\.net|rust|golang|php|script|bot|extension|cli|program|app|api|server|project|game|tool|node(?:\.?js)?|website|function)\b", IC)) return "code";
            return Regex.IsMatch(t, @"\b" + thing + @"\b", IC) ? "website" : null;
        }

        /// <summary>Said after something was built: a change to it, not a new job.</summary>
        public static bool IsChange(string text)
        {
            string t = Clean(StripWake(text));
            return Making(t) == null && Regex.IsMatch(t, @"^(?:now |and |also |but )*(?:make (?:it|the|that|its|this|another|one more)|change|add|remove|replace|fix (?:it|the)|improve|give it|put|use|move the|turn it|i want it|try (?:it )?again|do it again|redo it|(?:a bit |much )?(?:shorter|longer|brighter|darker)(?: please)?$)\b", IC) && !Regex.IsMatch(t, @"\b(?:folders?|files?|volume|brightness|reminder|laptop|computer|wallpaper|on my screen|tomorrow|tonight|every (?:day|morning|evening|night|week)|at \d{1,2}|in \d+ (?:minutes?|hours?))\b", IC);
        }

        static readonly string[] Order = { "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth" };

        /// <summary>The window in front or the browser: what people say while looking at a page.</summary>
        static Step OnPage(string p)
        {
            Match m;
            string[,] tabs = { { @"go back|back|(?:the )?previous page|go to the previous page", "alt+left" }, { @"go forward|forward|(?:the )?next page in history", "alt+right" }, { @"(?:refresh|reload)(?: (?:the|this) (?:page|tab|site|website))?", "f5" }, { @"(?:open )?(?:a )?new tab", "ctrl+t" },
                { @"close (?:the |this |that |current )*tab", "ctrl+w" }, { @"(?:go to |switch to )?(?:the )?next tab", "ctrl+tab" }, { @"(?:go to |switch to )?(?:the )?(?:previous|last) tab", "ctrl+shift+tab" }, { @"(?:reopen|bring back|open) (?:the |that |my )?(?:last |closed |last closed )tab", "ctrl+shift+t" } };
            for (int i = 0; i < tabs.GetLength(0); i++) if (M(p, tabs[i, 0]).Success) return new Step("browser", tabs[i, 1]);
            string[,] keys = { { @"scroll (?:all the way )?(?:up )?to the top|go to the top(?: of (?:the|this) page)?", "ctrl+home" }, { @"scroll (?:all the way )?(?:down )?to the (?:bottom|end)|go to the (?:bottom|end)(?: of (?:the|this) page)?", "ctrl+end" }, { @"zoom in", "ctrl+plus" }, { @"zoom out", "ctrl+minus" }, { @"(?:go |make it )?full ?screen|exit full ?screen", "f11" },
                { @"copy(?: (?:this|that|it|the selection))?", "ctrl+c" }, { @"paste(?: (?:this|that|it))?(?: here)?", "ctrl+v" }, { @"cut(?: (?:this|that|it))?", "ctrl+x" }, { @"undo(?: (?:this|that|it))?", "ctrl+z" }, { @"redo(?: (?:this|that|it))?", "ctrl+y" }, { @"select (?:all|everything)", "ctrl+a" }, { @"save(?: (?:this|that|it|the file|this file))?", "ctrl+s" } };
            for (int i = 0; i < keys.GetLength(0); i++) if (M(p, keys[i, 0]).Success) return new Step("keys", keys[i, 1], "", 1);
            m = M(p, @"(?:open|click(?: on)?|play|press|tap)(?: on)? (?:the )?(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|top) (?:one|link|result|video|song|search result|website|site)(?: on (?:the|this) (?:page|screen))?");
            if (m.Success) return new Step("link", "", "", Math.Max(1, Array.IndexOf(Order, m.Groups[1].Value.ToLowerInvariant()) + 1));
            m = M(p, @"(?:open|click(?: on)?|play) the (?:link|result|video|article|page|one) (?:about|for|called|named|that says|with|from) (.+)");
            if (m.Success) return new Step("link", m.Groups[1].Value);
            m = M(p, @"(?:type|write|enter|put) (.+?) (?:in|into) (?:the )?(.+?) (?:box|field|bar)(?:(?: and|,)?(?: then)? (?:press|hit) enter| and search)?");
            if (m.Success) return new Step("fill", m.Groups[2].Value, Unquote(m.Groups[1].Value), Regex.IsMatch(p, @"(?:enter|and search)$", IC) ? 1 : 0);
            m = M(p, @"(click|tap|press|push|double[- ]click|right[- ]click)(?: on)?(?: the)? (.+?)(?: on (?:my|the|this) (?:screen|page|window))?");
            if (m.Success && !Regex.IsMatch(m.Groups[2].Value, @"\b(?:and|then|every|each|all|if|until)\b", IC)) return new Step("click", m.Groups[2].Value.Trim(), Regex.IsMatch(m.Groups[1].Value, "^double", IC) ? "double" : Regex.IsMatch(m.Groups[1].Value, "^right", IC) ? "right" : "");
            return null;
        }

        static Match M(string text, string pattern) { return Regex.Match(text, "^(?:" + pattern + ")$", IC); }

        /// <summary>The steps this sentence asks for, or null when any part of it needs the engine.</summary>
        public static List<Step> Parse(string text, DateTime now, ICollection<string> routines = null)
        {
            string t = Clean(StripWake(text));
            if (t.Length == 0) return null;
            string key = Key(t);
            if (routines != null && routines.Any(r => Key(r) == key)) return One(new Step("routine", t));

            // "When I say movie time, open Netflix and set the volume to 60": teach it a routine.
            Match m = M(t, @"(?:when|whenever|if) i say [""“']?(.+?)[""”']?(?:,|\s+then|,\s*then| you(?: should)?)\s+(.+)");
            if (m.Success) return One(new Step("learn", m.Groups[1].Value.Trim(' ', ',', '"'), Clean(m.Groups[2].Value)));
            m = M(t, @"(?:forget|delete|remove) (?:the )?(?:routine|command) (.+)");
            if (m.Success) return One(new Step("unlearn", m.Groups[1].Value));
            Step reminder = Reminder(t, now);
            if (reminder != null) return One(reminder);
            // Its own work, its ears and its eyes.
            if (M(t, @"(?:stop|cancel|abort|quit)(?: doing| working on)? (?:the |that |this |your |my )?(?:task|job|work)|stop (?:working|doing that|what you(?:'re| are) doing)").Success) return One(new Step("stopjob"));
            if (M(t, @"what are you (?:working on|doing)(?: right now)?|(?:how(?:'s| is) (?:it|the task|the job|that|your work) (?:going|coming along)|are you (?:done|finished|still working)(?: yet| on it| with (?:it|that))?|(?:what(?:'s| is) the )?(?:status|progress) (?:of|on) (?:the|that|your) (?:task|job|work))").Success) return One(new Step("jobstatus"));
            if (M(t, @"(?:learn|train|remember|teach(?: yourself)?|listen to|set up)(?: on| to)? (?:my voice|how i (?:talk|speak|sound))|(?:i want to )?teach you my voice|voice (?:training|setup)").Success) return One(new Step("teach"));
            if (M(t, @"(?:forget|delete|remove) my voice").Success) return One(new Step("forgetvoice"));
            if (M(t, @"(?:start |open )?(?:a )?(?:new|fresh) (?:conversation|chat)|start over|forget (?:this|the|our) conversation").Success) return One(new Step("fresh"));
            // Looking things up properly, and making things: longer work, done by the engine while you watch.
            m = M(t, Look4 + @"(.{3,})");
            if (m.Success && !Regex.IsMatch(t, @"^research (?:papers?|questions?|proposals?|methods?)\b", IC)) return One(new Step("research", Regex.Replace(m.Groups[1].Value, @"(?:,? and|,)? (?:then )?(?:tell|show|give|report|explain)(?: it| back)?(?: to)? me\b.*$|\s+(?:in|on|using) (?:my|the) browser$|\s+(?:on|in) the (?:web|internet)$", "", IC).Trim(), t));
            if (M(t, @"(?:open|show)(?: me)?(?: the| your)? (?:sources?|links)(?: again)?").Success) return One(new Step("sources"));
            m = M(t, @"(?:open|show|start|use|launch)(?: me| up)? (?:your|lumisk(?:'s)?) (?:own )?(?:browser|web browser)(?: (?:and )?(?:go to|open|at|on) (.+))?");
            if (m.Success) return One(new Step("ownbrowser", m.Groups[1].Value.Trim()));
            m = M(t, @"(?:open|show)(?: me)?(?: the| my| your)? (?:last )?(report|research|website|web ?site|app|game|project|page) (?:you (?:made|built|wrote|just made|created)|again|we made)|(?:open|show)(?: me)? (?:the|my) (?:last )?(report|research|project)");
            if (m.Success) return One(new Step("openlast", Regex.IsMatch(m.Value, "report|research", IC) ? "research" : "build"));
            string media = Media(t); if (media != null) return One(new Step("media", media, t));
            string make = Making(t); if (make != null) return One(new Step("build", make, t));
            string eyes = Eyes(t);
            if (eyes != null) return One(new Step("look", eyes, t));
            m = M(t, @"(?:remember|note|make a note)(?: that)?[,:]? (.+)");
            if (m.Success) return One(new Step("remember", m.Groups[1].Value));

            var steps = new List<Step>();
            string rest = t;
            while (rest.Length > 0)
            {
                string piece; string after;
                if (Regex.IsMatch(rest, @"^(?:type|write|say)\b", IC)) { piece = rest; after = ""; }  // what to type runs to the end
                else
                {
                    Match cut = Regex.Match(rest, @"\s*,?\s*(?:and then|then|and|,)\s+(?=(?:" + Verbs + @")\b)", IC);
                    piece = cut.Success ? rest.Substring(0, cut.Index) : rest;
                    after = cut.Success ? rest.Substring(cut.Index + cut.Length) : "";
                }
                List<Step> found = Piece(Clean(piece), steps.LastOrDefault());
                if (found == null) return null;
                steps.AddRange(found);
                rest = after.Trim();
            }
            // "open YouTube and search for lofi": one page, not two.
            for (int i = 1; i < steps.Count; i++)
                if (steps[i].Kind == "search" && steps[i].A == "" && steps[i - 1].Kind == "open" && Sites.CanSearch(steps[i - 1].A))
                {
                    steps[i].A = steps[i - 1].A; steps.RemoveAt(i - 1); i--;
                }
            foreach (Step s in steps) if (s.Kind == "search" && s.A == "") s.A = "google";
            return steps.Count > 0 && steps.Count <= 8 ? steps : null;
        }

        /// <summary>Does this need to see? "screen", "camera" or null. Doing something ON the screen (click, close…) is a job, not a look.</summary>
        static string Eyes(string t)
        {
            if (Regex.IsMatch(t, @"^(?:open|close|launch|start|turn|switch|click|press|type|scroll|drag|move|lock|record|take|share|clean|set|minimi[sz]e|maximi[sz]e|send|make|create|copy|fill|delete|download|install|find|change|go)\b", IC)) return null;
            if (Regex.IsMatch(t, @"\b(?:(?:through|with|using|use|on|in|from|at|see) (?:my |the |your )?(?:camera|webcam)|look at me|(?:can|do) you see me|how do i look(?: today| now| in this\b.*)?[?.!]*$|what am i (?:holding|wearing|showing you)|(?:in|on) my hands?\b|open your eyes|look (?:around|in front of)|i(?:'m| am) (?:holding|showing you))", IC)) return "camera";
            if (M(t, @"what (?:do|can) you see|look at (?:this|it) (?:through|with) .+").Success) return "camera";
            if (Regex.IsMatch(t, @"\b(?:my|the|this) (?:screen|display|monitor)\b", IC) && Regex.IsMatch(t, @"\b(?:look|see|read|what|what's|explain|check|describe|tell|help|watch|summari[sz]e|translate|why|how|who|which|is|find|scan|analy[sz]e)\b", IC)) return "screen";
            if (Regex.IsMatch(t, @"\b(?:on (?:the )?screen|what am i looking at)\b|^(?:please )?(?:look|have a look|take a look) at (?:this|that|it)\b|^what(?:'s| is| does) (?:this|that) (?:error|message|page|website|window|code|picture|image|email)\b", IC)) return "screen";
            return null;
        }

        /// <summary>An instruction, not a question: it should wait its turn behind a job that's running.</summary>
        public static bool IsWork(string text)
        {
            return Regex.IsMatch(Clean(StripWake(text)), @"^(?:\w+ly )?(?:open|close|send|make|create|build|write|move|copy|rename|delete|organi[sz]e|sort|download|install|find|click|type|fill|book|clean|convert|edit|fix|change|set|go|run|update|prepare|collect|research)\b", IC);
        }

        static List<Step> One(Step s) { return new List<Step> { s }; }

        static List<Step> Piece(string p, Step before)
        {
            Match m;
            // ---- web addresses, however they're said
            m = M(p, @"(?:open|go to|visit|browse(?: to)?|launch|show me|take me to|load)(?: up)?(?: the)?(?: (?:website|site|page|link|url|address))? (\S.*)");
            if (m.Success && Sites.Url(m.Groups[1].Value) != null && Sites.Address(m.Groups[1].Value) != null) return One(new Step("open", m.Groups[1].Value.Trim()));
            Match shortcut = M(p, @"(?:press|hit)(?: the)? (.+?)(?: keys?| button)?(?: (twice|\d+ times))?");
            if (!(shortcut.Success && Keys(shortcut.Groups[1].Value) != null)) { Step page = OnPage(p); if (page != null) return One(page); }
            // ---- typing
            m = M(p, @"(type|write|say)(?: in| out)?[,:]? (.+)");
            if (m.Success)
            {
                string verb = m.Groups[1].Value.ToLowerInvariant(), body = m.Groups[2].Value.Trim();
                bool afterOpen = before != null && (before.Kind == "open" || before.Kind == "focus");
                if (verb == "say" && !afterOpen) return null;
                int enter = 0;
                Match send = Regex.Match(body, @"[\s,.]*\b(?:and|then|and then)\s+(?:(?:press|hit)\s+(?:enter|return|send)|send(?:\s+(?:it|that|this|the message))?|enter)\s*[.!]*$", IC);
                if (send.Success) { body = body.Substring(0, send.Index); enter = 1; }
                if (verb == "write" && Regex.IsMatch(body, @"^(?:an?|the|some|me|about|down|my|two|three|\d+)\b", IC))
                    return afterOpen ? One(new Step("compose", body, "", enter)) : null;  // "write a poem about rain": the engine writes, then it's typed
                return One(new Step("type", Unquote(body), "", enter));
            }
            m = M(p, @"(?:press|hit)(?: the)? (.+?)(?: keys?| button)?(?: (twice|\d+ times))?");
            if (m.Success)
            {
                string keys = Keys(m.Groups[1].Value);
                return keys == null ? null : One(new Step("keys", keys, "", m.Groups[2].Success ? Math.Min(20, Number(m.Groups[2].Value.Split(' ')[0].Replace("twice", "2"))) : 1));
            }
            if (M(p, @"send(?: it| that| this| the message)?").Success) return One(new Step("keys", "enter", "", 1));
            m = M(p, @"scroll(?: (up|down))?(?: a (?:bit|little))?");
            if (m.Success) return One(new Step("keys", m.Groups[1].Value.ToLowerInvariant() == "up" ? "pageup" : "pagedown", "", 1));
            // ---- searching and playing
            m = M(p, @"(?:search|look up|google)(?: on)? (?:(youtube|google|amazon|flipkart|wikipedia|github|maps|google maps|spotify|bing|reddit) )?(?:for )?(.+?)(?: on (youtube|google|amazon|flipkart|wikipedia|github|maps|google maps|spotify|bing|reddit))?");
            if (m.Success) return One(new Step("search", (m.Groups[1].Value + m.Groups[3].Value).ToLowerInvariant(), m.Groups[2].Value));
            m = M(p, @"play (.+?)(?: on (youtube|spotify))");
            if (m.Success) return One(new Step("search", m.Groups[2].Value.ToLowerInvariant(), m.Groups[1].Value));
            if (M(p, @"(?:play|pause|resume|stop)(?: the)?(?: music| song| video| playback| it)?").Success && !M(p, "stop(?: it)?").Success) return One(new Step("media", "playpause"));
            if (M(p, @"(?:next|skip)(?: the| this| to the next)?(?: song| track| video| one)?").Success) return One(new Step("media", "next"));
            if (M(p, @"(?:previous|last|go back a)(?: song| track| video| one)").Success) return One(new Step("media", "previous"));
            // ---- sound and light
            if (M(p, @"mute(?: the)?(?: volume| sound| computer| pc| laptop| it)?|turn off the sound").Success) return One(new Step("volume", "mute"));
            if (M(p, @"unmute(?: the)?(?: volume| sound| computer| pc| laptop| it)?|turn on the sound").Success) return One(new Step("volume", "unmute"));
            m = M(p, @"(?:set |turn |change |put )?(?:the |my )?(volume|sound|brightness|screen brightness)(?: level)?(?: up| down)?(?: to| at)? (.+?)(?: ?%| percent)?");
            if (m.Success)
            {
                int n = m.Groups[2].Value.ToLowerInvariant() == "max" || m.Groups[2].Value.ToLowerInvariant() == "maximum" || m.Groups[2].Value.ToLowerInvariant() == "full" ? 100 : Number(m.Groups[2].Value);
                if (n >= 0 && n <= 100) return One(new Step(m.Groups[1].Value.ToLowerInvariant().Contains("bright") ? "brightness" : "volume", "set", "", n));
            }
            m = M(p, @"(?:turn (?:the |it )?)?(?:the )?(volume|sound|brightness)? ?(up|down)|turn (up|down) the (volume|sound|brightness)|(increase|raise|decrease|lower|reduce)(?: the)? (volume|sound|brightness)|(louder|quieter|brighter|dimmer)|make it (louder|quieter|brighter|dimmer)");
            if (m.Success)
            {
                string all = p.ToLowerInvariant();
                bool up = Regex.IsMatch(all, @"\bup\b|increase|raise|louder|brighter");
                return One(new Step(Regex.IsMatch(all, "bright|dimmer") ? "brightness" : "volume", up ? "up" : "down"));
            }
            // ---- the computer itself
            if (M(p, @"(?:take|grab|capture)(?: a| the)? (?:screen ?shot|picture of (?:my|the) screen)|screen ?shot").Success) return One(new Step("screenshot"));
            if (M(p, @"lock(?: (?:my|the|this))?(?: (?:pc|computer|laptop|screen))?").Success) return One(new Step("lock"));
            if (M(p, @"(?:put )?(?:(?:my|the|this) )?(?:pc|computer|laptop)(?: to| into)? sleep|sleep (?:the |my |this )?(?:pc|computer|laptop)|put (?:my|the|this) (?:pc|computer|laptop) to sleep").Success) return One(new Step("sleep"));
            if (M(p, @"(?:shut ?down|power off|turn off|switch off)(?: (?:the|my|this))?(?: (?:pc|computer|laptop|system))|shut ?down").Success) return One(new Step("shutdown"));
            if (M(p, @"(?:restart|reboot)(?: (?:the|my|this))?(?: (?:pc|computer|laptop|system))?").Success) return One(new Step("restart"));
            if (M(p, @"cancel (?:the )?(?:shut ?down|restart)").Success) return One(new Step("cancelshutdown"));
            if (M(p, @"(?:minimi[sz]e|hide) (?:all|everything|all (?:the )?windows)|show (?:me )?(?:the |my )?desktop|go to (?:the )?desktop").Success) return One(new Step("desktop"));
            if (M(p, @"minimi[sz]e(?: (?:this|it|the window|this window))?").Success) return One(new Step("window", "minimize"));
            if (M(p, @"maximi[sz]e(?: (?:this|it|the window|this window))?").Success) return One(new Step("window", "maximize"));
            if (M(p, @"(?:close|quit|exit) (?:this|it|the window|this window|this app)").Success) return One(new Step("window", "close"));
            if (M(p, @"switch (?:windows?|apps?)").Success) return One(new Step("keys", "alt+tab", "", 1));
            // ---- asking about here and now
            if (M(p, @"(?:what(?:'s| is) the |tell me the |what )?time(?: is it)?(?: right now)?").Success) return One(new Step("time"));
            if (M(p, @"(?:what(?:'s| is) (?:the |today'?s )?|tell me the )?(?:date|day)(?: is it| today| is it today| is today)?|what day is (?:it|today)(?: today)?").Success) return One(new Step("date"));
            string sum = Calc.Answer(p); if (sum != null) return One(new Step("say", sum));
            m = M(p, @"(?:turn on|switch to|enable|use|put (?:it|windows) in|go to|change to|make (?:it|windows|everything|the screen)) (dark|light)(?: mode| theme)?|(?:turn|switch) (?:off|on) (dark|light) mode|(dark|light) mode(?: on| please)?");
            if (m.Success) { string want = (m.Groups[1].Value + m.Groups[2].Value + m.Groups[3].Value).ToLowerInvariant(); if (Regex.IsMatch(p, @"(?:turn|switch) off", IC)) want = want == "dark" ? "light" : "dark"; return One(new Step("theme", want)); }
            m = M(p, @"(?:turn|switch) (on|off) (?:the |my )?(wi-?fi|wireless|bluetooth)|(?:turn|switch) (?:the |my )?(wi-?fi|wireless|bluetooth) (on|off)|(enable|disable|connect|disconnect) (?:the |my )?(wi-?fi|bluetooth)");
            if (m.Success)
            {
                string onoff = (m.Groups[1].Value + m.Groups[4].Value + m.Groups[5].Value).ToLowerInvariant(), dev = (m.Groups[2].Value + m.Groups[3].Value + m.Groups[6].Value).ToLowerInvariant();
                return One(new Step("radio", dev.StartsWith("blue") ? "bluetooth" : "wifi", onoff == "on" || onoff == "enable" || onoff == "connect" ? "on" : "off"));
            }
            if (M(p, @"how much (?:storage|disk space|disk|space|free space|room)(?: is| do i have)?(?: (?:left|free|available|remaining))*(?: on (?:my |this |the )?(?:pc|computer|laptop|disk|drive))?|(?:check|what(?:'s| is)) (?:my |the )?(?:storage|disk space|free space)|is my (?:disk|drive|storage) full").Success) return One(new Step("space"));
            if (M(p, @"(?:how much |what(?:'s| is) (?:the |my )?|check (?:the |my )?)?battery(?: level| percentage| status| do i have| is left| left)*").Success) return One(new Step("battery"));
            if (M(p, @"(?:(?:give me a |run a )?(?:system|status|diagnostics?)(?: status| report| check)?|how(?:'s| is) (?:my |the |this )?(?:pc|computer|laptop|system)(?: doing| running)?|why is (?:my |the |this )?(?:pc|computer|laptop) (?:so )?slow)").Success) return One(new Step("status"));
            if (M(p, @"good (?:morning|afternoon|evening)|(?:give me (?:my|a|the) )?(?:daily )?briefing|brief me").Success) return One(new Step("briefing"));
            if (M(p, @"(?:what are |list |show |tell me )?(?:my )?(?:reminders|timers)(?: do i have)?|what reminders do i have").Success) return One(new Step("reminders"));
            if (M(p, @"(?:cancel|clear|delete|stop)(?: all)?(?: my| the)? (?:reminders?|timers?|alarms?)").Success) return One(new Step("clearreminders"));
            if (M(p, @"what do you remember(?: about me)?|(?:read|show|list)(?: me)? my notes|what did i ask you to remember").Success) return One(new Step("recall"));
            if (M(p, @"(?:forget everything|clear my notes|delete my notes)").Success) return One(new Step("forgetnotes"));
            if (M(p, @"(?:what are |list |show )?(?:my |your )?routines").Success) return One(new Step("routines"));
            m = M(p, @"(?:call me|my name is) (.{1,30})");
            if (m.Success) return One(new Step("callme", Title(m.Groups[1].Value)));
            if (M(p, @"read (?:this|that|it|the selection|the selected text|what i selected)(?: out loud| aloud| to me)*").Success) return One(new Step("read"));
            m = M(p, @"(summari[sz]e|explain|translate|fix|correct|rewrite|improve|reply to) (?:this|that|the selection|the selected text|what i selected)(.*)");
            if (m.Success) return One(new Step("selection", m.Groups[1].Value.ToLowerInvariant(), m.Groups[2].Value.Trim()));
            // ---- Lumisk itself
            if (M(p, @"stop|cancel|never ?mind|be quiet|quiet|shut up|enough|that'?s (?:all|it)|nothing|go away|no thanks?").Success) return One(new Step("stop"));
            if (M(p, @"thanks?(?: you)?(?: so much| lumisk)?|good (?:job|night)|bye|goodbye").Success) return One(new Step("bye"));
            if (M(p, @"hi+|hello|hey|are you (?:there|awake)|you there|wake up").Success) return One(new Step("hello"));
            if (M(p, @"(?:stop|pause) listening|go to sleep|turn (?:off|yourself off)").Success) return One(new Step("deaf"));
            if (M(p, @"what can (?:you do|i say)|help(?: me)?").Success) return One(new Step("help"));
            // ---- apps and websites
            m = M(p, @"(?:open|launch|start|run|go to|show me|bring up)(?: up)?(?: the| my| a)? (.+?)(?: app| application| website| site| for me)?");
            if (m.Success && !Regex.IsMatch(m.Groups[1].Value, @"\b(?:latest|last|recent|file (?:called|named)|email from|about|with|that|which)\b", IC))
                return One(new Step("open", m.Groups[1].Value.Trim()));
            m = M(p, @"(?:close|quit|exit|kill)(?: the| my)? (.+?)(?: app| application| window)?");
            if (m.Success && !Regex.IsMatch(m.Groups[1].Value, @"\b(?:all|every|tab)", IC)) return One(new Step("close", m.Groups[1].Value.Trim()));
            m = M(p, @"(?:switch to|focus(?: on)?|bring back)(?: the| my)? (.+?)(?: app| window)?");
            if (m.Success) return One(new Step("focus", m.Groups[1].Value.Trim()));
            return null;
        }

        // ------------------------------------------------------------------ reminders
        static Step Reminder(string t, DateTime now)
        {
            Match m = M(t, @"(?:set |start |give me )?(?:a |an )?(?:timer|alarm)? ?(?:for |of )?((?:\w+[ -]?){1,3}? ?(?:seconds?|minutes?|mins?|hours?|hrs?))(?: timer)?");
            DateTime when;
            if (m.Success && Regex.IsMatch(t, @"\btimer\b", IC) && Span(m.Groups[1].Value, now, out when))
                return new Step("remind", "", m.Groups[1].Value.Trim()) { When = when };
            const string W = @"((?:in|after) .+?(?:seconds?|minutes?|mins?|hours?|hrs?|days?)|(?:(?:today|tomorrow|tonight) )?at (?:\w+(?:[: ](?:\d{2}|thirty|fifteen|forty five))?(?: ?o'?clock)?(?: ?(?:a\.?m\b\.?|p\.?m\b\.?))?)(?: tomorrow| today| tonight| in the morning| in the evening)?|tomorrow(?: morning| evening| afternoon)?|tonight|this evening)";
            m = M(t, @"remind me " + W + @"[, ]+(?:to |that |about )?(.+)");
            if (m.Success && Span(m.Groups[1].Value, now, out when)) return new Step("remind", m.Groups[2].Value) { When = when };
            m = M(t, @"remind me (?:to |that |about )?(.+?) " + W);
            if (m.Success && Span(m.Groups[2].Value, now, out when)) return new Step("remind", m.Groups[1].Value) { When = when };
            m = M(t, @"(?:wake me(?: up)?|set an? alarm(?: for)?) (?:at )?(.+)");
            if (m.Success && Span("at " + m.Groups[1].Value, now, out when)) return new Step("remind", "wake up") { When = when };
            return null;
        }

        /// <summary>"in 10 minutes", "half an hour", "at 5:30 pm", "tomorrow at 9", "tonight".</summary>
        public static bool Span(string text, DateTime now, out DateTime when)
        {
            when = now;
            string s = Regex.Replace(text.ToLowerInvariant(), @"^(?:in|after)\s+", "").Replace(".", "").Trim();
            Match m = Regex.Match(s, @"^(?:about )?(half an hour|half hour|.+?)[ -]?(seconds?|minutes?|mins?|hours?|hrs?|days?)?$");
            if (m.Groups[1].Value.StartsWith("half")) { when = now.AddMinutes(30); return true; }
            if (m.Success && m.Groups[2].Success)
            {
                string unit = m.Groups[2].Value, amount = m.Groups[1].Value.Trim();
                double n;
                Match half = Regex.Match(amount, @"^(.+?) and a half$");
                if (half.Success) n = Number(half.Groups[1].Value) + 0.5;
                else if (!double.TryParse(amount, NumberStyles.Float, CultureInfo.InvariantCulture, out n)) n = Number(amount);
                if (n <= 0) return false;
                when = unit[0] == 's' ? now.AddSeconds(n) : unit[0] == 'm' ? now.AddMinutes(n) : unit[0] == 'h' ? now.AddHours(n) : now.AddDays(n);
                return true;
            }
            bool tomorrow = s.Contains("tomorrow"), tonight = s.Contains("tonight") || s.Contains("evening");
            DateTime day = now.Date.AddDays(tomorrow ? 1 : 0);
            bool at = s.Contains("at ");
            s = Regex.Replace(s, @"\b(?:today|tomorrow|tonight|in the (?:morning|evening))\b", "").Trim();
            m = Regex.Match(s, @"(?:at |^)(?:(noon|midday|midnight)|(\d{1,2}|[a-z]+)(?:[: ](\d{2}|thirty|fifteen|forty five))?(?: ?o'?clock)?\s*(am|a m|pm|p m)?)(?:\s|$)");
            if (at && m.Success)
            {
                int hour = m.Groups[1].Success ? (m.Groups[1].Value == "midnight" ? 24 : 12) : Number(m.Groups[2].Value);
                int minute = m.Groups[3].Success ? Number(m.Groups[3].Value) : 0;
                if (hour < 0 || hour > 24 || minute < 0 || minute > 59) return false;
                string half = m.Groups[4].Value.Replace(" ", "");
                if (half == "pm" && hour < 12) hour += 12;
                if (half == "am" && hour == 12) hour = 0;
                if (half == "" && !m.Groups[1].Success && tonight && hour < 12) hour += 12;
                when = day.AddHours(hour).AddMinutes(minute);
                // "at 5" with no am or pm: the next 5 o'clock.
                if (half == "" && !tomorrow && !tonight && hour <= 12 && when <= now) when = when.AddHours(12);
                if (when <= now) when = when.AddDays(1);
                return true;
            }
            if (tomorrow) { when = day.AddHours(text.Contains("evening") ? 18 : text.Contains("afternoon") ? 14 : 9); return true; }
            if (tonight) { when = now.Date.AddHours(20); if (when <= now) when = now.AddHours(1); return true; }
            return false;
        }

        // ------------------------------------------------------------------ small helpers
        static readonly string[] Ones = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".Split(' ');
        static readonly string[] Tens = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".Split(' ');

        /// <summary>0 to 100 from digits or words, or -1.</summary>
        public static int Number(string text)
        {
            string s = text.Trim().ToLowerInvariant().Replace("-", " ").Replace("%", "").Trim();
            int n;
            if (int.TryParse(s, out n)) return n >= 0 && n <= 100000 ? n : -1;
            if (s == "a" || s == "an") return 1;
            if (s == "a couple of" || s == "a couple" || s == "couple of") return 2;
            if (s == "a hundred" || s == "one hundred" || s == "hundred") return 100;
            string[] w = s.Split(' ');
            int one = Array.IndexOf(Ones, w[0]), ten = Array.IndexOf(Tens, w[0]);
            if (w.Length == 1) return one >= 0 ? one : ten >= 0 ? ten * 10 : -1;
            int unit = Array.IndexOf(Ones, w[1]);
            return w.Length == 2 && ten >= 2 && unit >= 1 && unit <= 9 ? ten * 10 + unit : -1;
        }

        static string Unquote(string s)
        {
            s = s.Trim();
            Match q = Regex.Match(s, @"^[""“'‘](.+)[""”'’]$");
            return q.Success ? q.Groups[1].Value.TrimEnd('.', ',') : s.TrimEnd(',');
        }

        static string Title(string s) { return CultureInfo.InvariantCulture.TextInfo.ToTitleCase(s.Trim().ToLowerInvariant()); }

        /// <summary>For comparing names: lower case, letters and digits only.</summary>
        public static string Key(string s) { return Regex.Replace((s ?? "").ToLowerInvariant(), @"[^\p{L}\p{N}]+", ""); }

        static readonly Dictionary<string, string> KeyNames = new Dictionary<string, string> {
            {"enter","enter"},{"return","enter"},{"send","enter"},{"escape","esc"},{"esc","esc"},{"tab","tab"},{"space","space"},{"spacebar","space"},{"space bar","space"},
            {"backspace","backspace"},{"delete","delete"},{"up","up"},{"down","down"},{"left","left"},{"right","right"},{"up arrow","up"},{"down arrow","down"},
            {"left arrow","left"},{"right arrow","right"},{"page up","pageup"},{"page down","pagedown"},{"home","home"},{"end","end"},
            {"control","ctrl"},{"ctrl","ctrl"},{"alt","alt"},{"shift","shift"},{"windows","win"},{"win","win"},{"start","win"} };

        /// <summary>"control c", "alt and f4", "enter" as "ctrl+c"; null when it isn't a key.</summary>
        public static string Keys(string said)
        {
            string s = said.Trim().ToLowerInvariant();
            if (KeyNames.ContainsKey(s)) return KeyNames[s];
            var parts = new List<string>();
            foreach (string w in Regex.Split(s, @"\s*(?:\+|\bplus\b|\band\b|-|\s)\s*").Where(x => x.Length > 0))
            {
                if (KeyNames.ContainsKey(w)) parts.Add(KeyNames[w]);
                else if (Regex.IsMatch(w, "^(?:[a-z0-9]|f(?:[1-9]|1[0-2]))$")) parts.Add(w);
                else return null;
            }
            return parts.Count > 0 && parts.Count <= 4 ? string.Join("+", parts) : null;
        }
    }

    /// <summary>Well-known websites, for names that aren't installed as apps, and how to search them.</summary>
    public static class Sites
    {
        static readonly Dictionary<string, string[]> Known = new Dictionary<string, string[]> {
            {"youtube", new[]{"https://www.youtube.com/","https://www.youtube.com/results?search_query="}},
            {"google", new[]{"https://www.google.com/","https://www.google.com/search?q="}},
            {"bing", new[]{"https://www.bing.com/","https://www.bing.com/search?q="}},
            {"amazon", new[]{"https://www.amazon.in/","https://www.amazon.in/s?k="}},
            {"flipkart", new[]{"https://www.flipkart.com/","https://www.flipkart.com/search?q="}},
            {"wikipedia", new[]{"https://en.wikipedia.org/","https://en.wikipedia.org/w/index.php?search="}},
            {"github", new[]{"https://github.com/","https://github.com/search?q="}},
            {"googlemaps", new[]{"https://www.google.com/maps","https://www.google.com/maps/search/"}},
            {"maps", new[]{"https://www.google.com/maps","https://www.google.com/maps/search/"}},
            {"spotify", new[]{"https://open.spotify.com/","https://open.spotify.com/search/"}},
            {"reddit", new[]{"https://www.reddit.com/","https://www.reddit.com/search/?q="}},
            {"gmail", new[]{"https://mail.google.com/"}}, {"email", new[]{"https://mail.google.com/"}}, {"mail", new[]{"https://mail.google.com/"}},
            {"claude", new[]{"https://claude.ai/"}}, {"chatgpt", new[]{"https://chatgpt.com/"}}, {"gemini", new[]{"https://gemini.google.com/"}},
            {"instagram", new[]{"https://www.instagram.com/"}}, {"facebook", new[]{"https://www.facebook.com/"}}, {"linkedin", new[]{"https://www.linkedin.com/"}},
            {"twitter", new[]{"https://x.com/"}}, {"x", new[]{"https://x.com/"}}, {"whatsapp", new[]{"https://web.whatsapp.com/"}}, {"netflix", new[]{"https://www.netflix.com/"}},
            {"googledrive", new[]{"https://drive.google.com/"}}, {"googledocs", new[]{"https://docs.google.com/"}}, {"calendar", new[]{"https://calendar.google.com/"}},
            {"googlecalendar", new[]{"https://calendar.google.com/"}}, {"translate", new[]{"https://translate.google.com/"}}, {"googletranslate", new[]{"https://translate.google.com/"}},
            {"canva", new[]{"https://www.canva.com/"}}, {"hotstar", new[]{"https://www.hotstar.com/"}}, {"primevideo", new[]{"https://www.primevideo.com/"}},
        };

        public static string Url(string name)
        {
            string key = Commands.Key(name);
            string[] v;
            if (Known.TryGetValue(key, out v)) return v[0];
            return Address(name);
        }

        /// <summary>"github.com/anthropics", "example dot com slash about", "localhost:3000": a full address, or null when it isn't one ("report.pdf").</summary>
        public static string Address(string said)
        {
            string s = Regex.Replace(Regex.Replace((said ?? "").Trim().TrimEnd('.', ',', '!', '?'), @"\s+dot\s+", ".", RegexOptions.IgnoreCase), @"\s+(?:forward )?slash\s+", "/", RegexOptions.IgnoreCase);
            Match m = Regex.Match(s, @"^(https?://)?((?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+([a-z]{2,24})|localhost|127\.0\.0\.1)(:\d{2,5})?([/?#]\S*)?$", RegexOptions.IgnoreCase);
            if (!m.Success) return null; string top = m.Groups[3].Value.ToLowerInvariant();
            if (!m.Groups[1].Success && !m.Groups[5].Success && Regex.IsMatch(top, "^(?:pdf|docx?|xlsx?|pptx?|txt|md|csv|json|png|jpe?g|gif|webp|svg|mp[34]|mkv|wav|zip|rar|exe|msi|bat|cmd|ps|py|js|ts|tsx|jsx|cs|cpp|java|html?|css|xml|log|ini|lnk|dll|apk|iso)$")) return null;
            return (m.Groups[1].Success ? m.Groups[1].Value.ToLowerInvariant() : top == "" ? "http://" : "https://") + m.Groups[2].Value.ToLowerInvariant() + m.Groups[4].Value + (m.Groups[5].Success ? m.Groups[5].Value : "/");
        }

        public static bool IsKnown(string name) { return Known.ContainsKey(Commands.Key(name)); }
        public static bool CanSearch(string name) { string[] v; return Known.TryGetValue(Commands.Key(name), out v) && v.Length > 1; }

        public static string Search(string site, string query)
        {
            string[] v;
            if (!Known.TryGetValue(Commands.Key(site), out v) || v.Length < 2) v = Known["google"];
            return v[1] + Uri.EscapeDataString(query);
        }

        public static IEnumerable<string> Names { get { return new[] { "youtube", "google", "gmail", "instagram", "facebook", "netflix", "amazon", "wikipedia", "github", "chat g p t", "claude", "google maps", "linked in", "flipkart", "reddit", "spotify" }; } }
    }
}
