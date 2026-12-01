"use client";

import React, { useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL ?? "";

export default function AuthGate({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setToken(localStorage.getItem("ai_platform_token"));
    setReady(true);
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const body = mode === "login" ? { email, password } : { email, password, full_name: fullName || email.split("@")[0], preferred_lang: "ar" };
      const res = await fetch(`${API}/api/v1/auth/${mode}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const d = data.detail;
        throw new Error(typeof d === "string" ? d : Array.isArray(d) ? d.map((x: any) => x.msg).join("، ") : "حدث خطأ");
      }
      localStorage.setItem("ai_platform_token", data.access_token);
      setToken(data.access_token);
    } catch (err: any) {
      setError(err.message || "حدث خطأ");
    } finally {
      setBusy(false);
    }
  };

  if (!ready) return null;
  if (token) {
    return (
      <>
        <div className="fixed bottom-3 left-3 z-50">
          <button
            onClick={() => { localStorage.removeItem("ai_platform_token"); setToken(null); }}
            className="text-xs bg-zinc-800 hover:bg-zinc-700 px-3 py-1.5 rounded-full text-zinc-300"
          >
            تسجيل الخروج
          </button>
        </div>
        {children}
      </>
    );
  }

  return (
    <div dir="rtl" className="min-h-screen flex items-center justify-center bg-zinc-950 p-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 bg-zinc-900 border border-zinc-800 rounded-2xl p-6">
        <h1 className="text-xl font-bold">استوديو الذكاء الاصطناعي</h1>
        <p className="text-sm text-zinc-400">{mode === "login" ? "تسجيل الدخول" : "إنشاء حساب جديد (رصيد ترحيبي مجاني)"}</p>
        {mode === "register" && (
          <input className="w-full rounded-lg bg-zinc-800 px-3 py-2 text-sm" placeholder="الاسم" value={fullName} onChange={(e) => setFullName(e.target.value)} />
        )}
        <input className="w-full rounded-lg bg-zinc-800 px-3 py-2 text-sm" type="email" dir="ltr" placeholder="البريد الإلكتروني" value={email} onChange={(e) => setEmail(e.target.value)} required />
        <input className="w-full rounded-lg bg-zinc-800 px-3 py-2 text-sm" type="password" dir="ltr" placeholder="كلمة المرور (8 أحرف على الأقل)" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={8} />
        {error && <p className="text-sm text-red-400">{error}</p>}
        <button disabled={busy} className="w-full rounded-lg bg-indigo-600 hover:bg-indigo-500 py-2 text-sm font-semibold disabled:opacity-50">
          {busy ? "..." : mode === "login" ? "دخول" : "إنشاء الحساب"}
        </button>
        <button type="button" onClick={() => { setMode(mode === "login" ? "register" : "login"); setError(""); }} className="w-full text-xs text-indigo-400">
          {mode === "login" ? "ما عندك حساب؟ سجّل" : "عندك حساب؟ سجّل دخول"}
        </button>
      </form>
    </div>
  );
}
