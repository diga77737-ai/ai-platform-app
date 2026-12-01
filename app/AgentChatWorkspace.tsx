"use client";

import React, { useState, useRef } from "react";
import StudioControlDrawer, { StudioSettings } from "./StudioControlDrawer";

interface AgentStep {
  step_id: number;
  tool: string;
  title_ar: string;
}

interface Artifact {
  type: "image" | "video" | "audio" | "file";
  url: string;
  filename: string;
}

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  steps?: AgentStep[];
  progress?: number;
  artifacts?: Artifact[];
}

export default function AgentChatWorkspace({ lang = "ar" }: { lang?: "ar" | "en" }) {
  const isRTL = lang === "ar";
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [prompt, setPrompt] = useState("");
  const [taskMode, setTaskMode] = useState<"auto" | "image" | "video" | "code">("auto");
  const [files, setFiles] = useState<File[]>([]);
  const [isExecuting, setIsExecuting] = useState(false);
  const [studioSettings, setStudioSettings] = useState<StudioSettings>({
    aspectRatio: "1:1",
    style: "commercial photorealistic",
    lighting: "studio softbox",
    videoDuration: 15,
    includeVoiceover: true,
    voiceLang: "ar",
  });
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleSendCommand = async () => {
    if (!prompt.trim() && files.length === 0) return;

    const userMsgId = crypto.randomUUID();
    const assistantMsgId = crypto.randomUUID();

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: prompt },
      {
        id: assistantMsgId,
        role: "assistant",
        content: isRTL ? "جاري تحليل الطلب وبناء خطة التنفيذ الذكية..." : "Analyzing request & building execution DAG...",
        progress: 5,
        steps: [],
      },
    ]);

    const currentPrompt = prompt;
    setPrompt("");
    setFiles([]);
    setIsExecuting(true);

    try {
      const apiBase = process.env.NEXT_PUBLIC_API_URL ?? "";
      const token = localStorage.getItem("ai_platform_token") || "";
      const res = await fetch(`${apiBase}/api/v1/agent/execute`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ prompt: currentPrompt, mode: taskMode }),
      });

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || "فشل بدء المهمة");
      }

      const { steps, result } = await res.json();
      const ok = result?.status === "COMPLETED";
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantMsgId
            ? { ...m, steps, progress: ok ? 100 : 0, content: result?.summary || (ok ? "تم" : "فشل التنفيذ"), artifacts: result?.artifacts || [] }
            : m
        )
      );
      setIsExecuting(false);
    } catch (error: unknown) {
      const errorMessage = error instanceof Error ? error.message : "حدث خطأ غير متوقع";
      setMessages((prev) =>
        prev.map((m) => (m.id === assistantMsgId ? { ...m, content: `⚠️ ${errorMessage}`, progress: 0 } : m))
      );
      setIsExecuting(false);
    }
  };

  return (
    <div dir={isRTL ? "rtl" : "ltr"} className="flex flex-col h-screen bg-zinc-950 text-zinc-100">
      <header className="flex items-center justify-between px-6 py-4 border-b border-zinc-800 bg-zinc-900/60 backdrop-blur">
        <div className="flex items-center gap-3">
          <span className="h-3 w-3 rounded-full bg-emerald-400 animate-pulse" />
          <h1 className="text-lg font-bold tracking-tight">
            {isRTL ? "استوديو الذكاء الاصطناعي المتكامل" : "All-in-One Agentic AI Studio"}
          </h1>
        </div>
        <a href="/admin" className="text-xs bg-zinc-800 hover:bg-zinc-700 px-3 py-1.5 rounded-full text-indigo-400">
          {isRTL ? "لوحة تحكم الإدارة" : "Admin Dashboard"}
        </a>
      </header>

      <main className="flex-1 overflow-y-auto p-4 md:p-8 space-y-6 max-w-4xl w-full mx-auto">
        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex flex-col rounded-2xl p-5 ${
              msg.role === "user"
                ? "bg-indigo-600/20 border border-indigo-500/30 self-end max-w-2xl"
                : "bg-zinc-900 border border-zinc-800 w-full"
            }`}
          >
            <p className="text-sm md:text-base leading-relaxed whitespace-pre-wrap">{msg.content}</p>
            {msg.artifacts && msg.artifacts.length > 0 && (
              <div className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-4">
                {msg.artifacts.map((art, idx) => (
                  <div key={idx} className="rounded-xl overflow-hidden border border-zinc-700 bg-zinc-950">
                    {art.type === "image" && <img src={art.url} alt={art.filename} className="w-full h-auto" />}
                    {art.type === "video" && <video src={art.url} controls className="w-full h-auto" />}
                    <div className="p-3 flex items-center justify-between text-xs">
                      <span className="truncate text-zinc-400">{art.filename}</span>
                      <a
                        href={art.url}
                        download={art.filename}
                        className="px-3 py-1 bg-indigo-600 hover:bg-indigo-500 rounded-md font-medium text-white"
                      >
                        {isRTL ? "تحميل" : "Download"}
                      </a>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        ))}
      </main>

      <footer className="p-4 border-t border-zinc-800 bg-zinc-900/80 backdrop-blur">
        <div className="max-w-4xl mx-auto space-y-3">
          {(taskMode === "image" || taskMode === "video") && (
            <StudioControlDrawer lang={lang} settings={studioSettings} onChange={setStudioSettings} />
          )}
          <div className="flex flex-wrap gap-2">
            {[
              { id: "auto", label: isRTL ? "✨ وكيل ذكي شامل" : "✨ Auto Agent" },
              { id: "image", label: isRTL ? "🎨 استوديو الصور" : "🎨 Image Studio" },
              { id: "video", label: isRTL ? "🎬 استوديو الفيديو" : "🎬 Video Studio" },
              { id: "code", label: isRTL ? "💻 برمجة وتحليل" : "💻 Code & Docs" },
            ].map((tab) => (
              <button
                key={tab.id}
                onClick={() => setTaskMode(tab.id as typeof taskMode)}
                className={`px-3 py-1 rounded-full text-xs font-medium transition ${
                  taskMode === tab.id ? "bg-indigo-600 text-white" : "bg-zinc-800 text-zinc-400"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="flex items-end gap-2 bg-zinc-950 border border-zinc-700 rounded-2xl p-2">
            <input type="file" ref={fileInputRef} multiple className="hidden" onChange={(e) => setFiles(Array.from(e.target.files || []))} />
            <button type="button" onClick={() => fileInputRef.current?.click()} className="p-2.5 text-zinc-400 hover:text-white rounded-xl">
              📎
            </button>
            <textarea
              rows={2}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder={isRTL ? "اكتب طلبك هنا..." : "Describe your task..."}
              className="flex-1 bg-transparent resize-none border-0 focus:outline-none text-sm p-2"
            />
            <button
              type="button"
              disabled={isExecuting}
              onClick={handleSendCommand}
              className="px-5 py-2.5 bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 rounded-xl text-sm font-semibold text-white"
            >
              {isExecuting ? (isRTL ? "ينفذ..." : "Running...") : isRTL ? "تنفيذ" : "Execute"}
            </button>
          </div>
        </div>
      </footer>
    </div>
  );
}
