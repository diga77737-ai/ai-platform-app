"use client";

import React, { useEffect, useState } from "react";

interface AdminOverview {
  metrics: {
    total_users: number;
    active_subscriptions: number;
    gross_revenue_usd: number;
    total_ai_cost_usd: number;
    net_profit_usd: number;
    failed_jobs_count: number;
  };
  telemetry: {
    cpu_percent: number;
    ram_percent: number;
    disk_free_gb: number;
    redis_default_queue: number;
    redis_priority_queue: number;
  };
}

export default function SuperAdminDashboard() {
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [targetUserId, setTargetUserId] = useState("");
  const [creditDelta, setCreditDelta] = useState<number>(100);
  const [creditReason, setCreditReason] = useState("");
  const [statusBanner, setStatusBanner] = useState("");

  const fetchAdminData = async () => {
    const apiBase = process.env.NEXT_PUBLIC_API_URL ?? "";
    const token = localStorage.getItem("ai_platform_token");
    const ovRes = await fetch(`${apiBase}/api/v1/admin/overview`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (ovRes.ok) setOverview(await ovRes.json());
  };

  useEffect(() => {
    fetchAdminData();
  }, []);

  const handleCreditAdjustment = async (e: React.FormEvent) => {
    e.preventDefault();
    const apiBase = process.env.NEXT_PUBLIC_API_URL ?? "";
    const token = localStorage.getItem("ai_platform_token");
    const res = await fetch(`${apiBase}/api/v1/admin/users/${targetUserId}/credits`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({ amount: creditDelta, reason: creditReason }),
    });
    if (res.ok) {
      setStatusBanner("تم تحديث رصيد المستخدم وتسجيل العملية في Audit Log بنجاح.");
      fetchAdminData();
    }
  };

  return (
    <div dir="rtl" className="min-h-screen bg-zinc-950 text-zinc-100 p-6 md:p-10 space-y-8">
      <header className="flex items-center justify-between border-b border-zinc-800 pb-6">
        <h1 className="text-2xl font-bold">لوحة تحكم المالك — Super Admin Control Plane</h1>
        <a href="/" className="px-4 py-2 bg-zinc-800 rounded-xl text-sm">العودة للاستوديو</a>
      </header>
      {statusBanner && <div className="p-4 rounded-xl bg-indigo-600/20 border border-indigo-500/40 text-sm">{statusBanner}</div>}
      {overview && (
        <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="p-5 rounded-2xl bg-zinc-900 border border-zinc-800">
            <span className="text-xs text-zinc-400">إجمالي الإيرادات</span>
            <p className="text-2xl font-bold text-emerald-400 mt-2">${Number(overview.metrics.gross_revenue_usd).toFixed(2)}</p>
          </div>
          <div className="p-5 rounded-2xl bg-zinc-900 border border-zinc-800">
            <span className="text-xs text-zinc-400">صافي الربح</span>
            <p className="text-2xl font-bold text-indigo-400 mt-2">${Number(overview.metrics.net_profit_usd).toFixed(2)}</p>
          </div>
          <div className="p-5 rounded-2xl bg-zinc-900 border border-zinc-800">
            <span className="text-xs text-zinc-400">المستخدمون / الاشتراكات</span>
            <p className="text-2xl font-bold mt-2">{overview.metrics.total_users} / {overview.metrics.active_subscriptions}</p>
          </div>
          <div className="p-5 rounded-2xl bg-zinc-900 border border-zinc-800">
            <span className="text-xs text-zinc-400">حمل الخادم</span>
            <p className="text-sm font-mono mt-2">CPU: {overview.telemetry.cpu_percent}% | RAM: {overview.telemetry.ram_percent}%</p>
          </div>
        </section>
      )}
      <section className="p-6 rounded-2xl bg-zinc-900 border border-zinc-800 space-y-4">
        <h2 className="text-lg font-semibold">إدارة رصيد المستخدمين</h2>
        <form onSubmit={handleCreditAdjustment} className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <input type="text" required value={targetUserId} onChange={(e) => setTargetUserId(e.target.value)} placeholder="UUID المستخدم" className="bg-zinc-950 border border-zinc-700 rounded-xl px-3.5 py-2.5 text-sm" />
          <input type="number" required value={creditDelta} onChange={(e) => setCreditDelta(Number(e.target.value))} placeholder="الكمية" className="bg-zinc-950 border border-zinc-700 rounded-xl px-3.5 py-2.5 text-sm" />
          <input type="text" required value={creditReason} onChange={(e) => setCreditReason(e.target.value)} placeholder="السبب" className="bg-zinc-950 border border-zinc-700 rounded-xl px-3.5 py-2.5 text-sm" />
          <button type="submit" className="bg-indigo-600 hover:bg-indigo-500 rounded-xl font-semibold text-sm py-2.5 text-white">تنفيذ التعديل</button>
        </form>
      </section>
    </div>
  );
}
