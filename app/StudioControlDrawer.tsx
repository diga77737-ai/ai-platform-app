"use client";

import React from "react";

export interface StudioSettings {
  aspectRatio: "1:1" | "9:16" | "16:9" | "4:5";
  style: string;
  lighting: string;
  videoDuration: 5 | 15 | 30;
  includeVoiceover: boolean;
  voiceLang: "ar" | "en";
}

interface Props {
  lang: "ar" | "en";
  settings: StudioSettings;
  onChange: (updated: StudioSettings) => void;
}

export default function StudioControlDrawer({ lang, settings, onChange }: Props) {
  const isRTL = lang === "ar";

  return (
    <div
      dir={isRTL ? "rtl" : "ltr"}
      className="grid grid-cols-2 sm:grid-cols-4 gap-3 p-3.5 rounded-2xl bg-zinc-900/90 border border-zinc-800 text-xs"
    >
      <div className="space-y-1">
        <label className="text-zinc-400 block">{isRTL ? "الأبعاد والمقاس" : "Aspect Ratio"}</label>
        <select
          value={settings.aspectRatio}
          onChange={(e) => onChange({ ...settings, aspectRatio: e.target.value as StudioSettings["aspectRatio"] })}
          className="w-full bg-zinc-950 border border-zinc-700 rounded-lg px-2.5 py-1.5 text-zinc-100"
        >
          <option value="1:1">1:1 (Square / Post)</option>
          <option value="9:16">9:16 (Reels / TikTok)</option>
          <option value="16:9">16:9 (YouTube / Cinema)</option>
          <option value="4:5">4:5 (Instagram Ad)</option>
        </select>
      </div>

      <div className="space-y-1">
        <label className="text-zinc-400 block">{isRTL ? "الأسلوب الفني" : "Visual Style"}</label>
        <select
          value={settings.style}
          onChange={(e) => onChange({ ...settings, style: e.target.value })}
          className="w-full bg-zinc-950 border border-zinc-700 rounded-lg px-2.5 py-1.5 text-zinc-100"
        >
          <option value="commercial photorealistic">{isRTL ? "تصوير إعلاني واقعي" : "Commercial Realistic"}</option>
          <option value="cinematic 35mm film">{isRTL ? "سينمائي 35mm" : "Cinematic Film"}</option>
          <option value="3d animation pixar style">{isRTL ? "كرتون ثلاثي الأبعاد 3D" : "3D Animation"}</option>
          <option value="minimalist vector logo">{isRTL ? "تصميم شعار Vector" : "Vector Logo"}</option>
        </select>
      </div>

      <div className="space-y-1">
        <label className="text-zinc-400 block">{isRTL ? "الإضاءة" : "Lighting"}</label>
        <select
          value={settings.lighting}
          onChange={(e) => onChange({ ...settings, lighting: e.target.value })}
          className="w-full bg-zinc-950 border border-zinc-700 rounded-lg px-2.5 py-1.5 text-zinc-100"
        >
          <option value="studio softbox">{isRTL ? "إضاءة استوديو ناعمة" : "Studio Softbox"}</option>
          <option value="golden hour dramatic">{isRTL ? "إضاءة ذهبية درامية" : "Golden Hour"}</option>
          <option value="neon cyberpunk">{isRTL ? "إضاءة نيون حديثة" : "Modern Neon"}</option>
        </select>
      </div>

      <div className="space-y-1">
        <label className="text-zinc-400 block">{isRTL ? "مدة الفيديو والصوت" : "Video & Voice"}</label>
        <div className="flex items-center gap-1.5">
          <select
            value={settings.videoDuration}
            onChange={(e) =>
              onChange({ ...settings, videoDuration: Number(e.target.value) as StudioSettings["videoDuration"] })
            }
            className="bg-zinc-950 border border-zinc-700 rounded-lg px-2 py-1.5 text-zinc-100"
          >
            <option value={5}>5s</option>
            <option value={15}>15s</option>
            <option value={30}>30s</option>
          </select>
          <button
            type="button"
            onClick={() => onChange({ ...settings, includeVoiceover: !settings.includeVoiceover })}
            className={`flex-1 py-1.5 px-2 rounded-lg border font-medium transition ${
              settings.includeVoiceover
                ? "bg-emerald-600/20 border-emerald-500 text-emerald-300"
                : "bg-zinc-950 border-zinc-700 text-zinc-400"
            }`}
          >
            {settings.includeVoiceover ? (isRTL ? "🎙️ تعليق مفعّل" : "🎙️ Voice ON") : isRTL ? "🔇 بدون صوت" : "🔇 No Voice"}
          </button>
        </div>
      </div>
    </div>
  );
}
