import { Code2, Columns3, FileText, Globe, ImageIcon, Languages, MessageSquare, Search, SquareTerminal, Bug, Users, Waypoints } from "lucide-react";

/** Composer modes (mirror engine/app/routes/chat.py MODES). "auto" lets the classifier decide. */
export const MODES = [
  { id: "auto", label: "Auto", icon: Waypoints, hint: "The engine decides" },
  { id: "agent", label: "Agent", icon: SquareTerminal, hint: "Plans, then does it" },
  { id: "chat", label: "Chat", icon: MessageSquare, hint: "Conversation" },
  { id: "website", label: "Website", icon: Globe, hint: "Build a full website" },
  { id: "code", label: "Code", icon: Code2, hint: "Write code" },
  { id: "debug", label: "Debug", icon: Bug, hint: "Fix errors" },
  { id: "image", label: "Image", icon: ImageIcon, hint: "Create an image" },
  { id: "research", label: "Research", icon: Search, hint: "Sources and facts" },
  { id: "document", label: "Write", icon: FileText, hint: "Docs, emails, essays" },
  { id: "translation", label: "Translate", icon: Languages, hint: "Any language" },
  { id: "compare", label: "Compare", icon: Columns3, hint: "Models side by side" },
] as const;

export type ModeId = (typeof MODES)[number]["id"];

export const SLASH_COMMANDS = [
  { cmd: "/website", mode: "website", text: "Build a website with a team of models", icon: Globe },
  { cmd: "/code", mode: "code", text: "Write code with the best coding model", icon: Code2 },
  { cmd: "/debug", mode: "debug", text: "Debug an error or stack trace", icon: Bug },
  { cmd: "/image", mode: "image", text: "Create an image", icon: ImageIcon },
  { cmd: "/research", mode: "research", text: "Research with sources", icon: Search },
  { cmd: "/compare", mode: "compare", text: "Compare models side by side", icon: Columns3 },
  { cmd: "/team", mode: "team", text: "Team mode: several models on one task", icon: Users },
  { cmd: "/translate", mode: "translation", text: "Translate text", icon: Languages },
  { cmd: "/agent", mode: "agent", text: "Agent: runs commands, edits files and reads the web in a sandbox", icon: SquareTerminal },
] as const;
