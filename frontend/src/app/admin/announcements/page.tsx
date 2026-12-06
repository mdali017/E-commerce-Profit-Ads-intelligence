"use client";

import { useEffect, useState } from "react";
import { Megaphone, Plus, Trash2, Power } from "lucide-react";
import { superadminApi, PlatformAnnouncement } from "@/lib/superadmin";

export default function AdminAnnouncementsPage() {
  const [items, setItems] = useState<PlatformAnnouncement[]>([]);
  const [loading, setLoading] = useState(true);
  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  const [severity, setSeverity] = useState("info");
  const [submitting, setSubmitting] = useState(false);

  const loadItems = async () => {
    setLoading(true);
    try {
      const res = await superadminApi.listAnnouncements();
      setItems(res);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadItems();
  }, []);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !message.trim()) return;
    setSubmitting(true);
    try {
      await superadminApi.createAnnouncement({
        title: title.trim(),
        message: message.trim(),
        severity,
        is_active: true,
      });
      setTitle("");
      setMessage("");
      await loadItems();
    } finally {
      setSubmitting(false);
    }
  };

  const handleToggle = async (item: PlatformAnnouncement) => {
    await superadminApi.updateAnnouncement(item.id, { is_active: !item.is_active });
    await loadItems();
  };

  const handleDelete = async (id: string) => {
    await superadminApi.deleteAnnouncement(id);
    await loadItems();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          Platform Announcements
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
          Broadcast maintenance alerts, release updates, or billing reminders to all active workspaces.
        </p>
      </div>

      {/* Create Form */}
      <form
        onSubmit={handleCreate}
        className="p-6 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 space-y-4"
      >
        <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
          <Megaphone className="w-4 h-4" />
          <span>Publish New Global Banner</span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs">
          <div className="sm:col-span-2">
            <label className="block text-slate-500 font-semibold mb-1">Banner Title</label>
            <input
              type="text"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Pathao Webhook Maintenance Tonight"
              className="w-full px-3.5 py-2 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800"
            />
          </div>
          <div>
            <label className="block text-slate-500 font-semibold mb-1">Severity</label>
            <select
              value={severity}
              onChange={(e) => setSeverity(e.target.value)}
              className="w-full px-3.5 py-2 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800"
            >
              <option value="info">Info (Indigo)</option>
              <option value="success">Success (Emerald)</option>
              <option value="warning">Warning (Amber)</option>
              <option value="critical">Critical (Rose)</option>
            </select>
          </div>
        </div>

        <div className="text-xs">
          <label className="block text-slate-500 font-semibold mb-1">Message</label>
          <textarea
            required
            rows={2}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            placeholder="Write the message merchants will see across their workspace dashboard..."
            className="w-full px-3.5 py-2 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800"
          />
        </div>

        <button
          type="submit"
          disabled={submitting}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
        >
          <Plus className="w-3.5 h-3.5" />
          <span>{submitting ? "Publishing..." : "Publish Announcement"}</span>
        </button>
      </form>

      {/* Existing Announcements */}
      <div className="space-y-3">
        {items.map((item) => (
          <div
            key={item.id}
            className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
          >
            <div className="space-y-1">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="font-bold text-sm text-slate-900 dark:text-white">
                  {item.title}
                </span>
                <span className="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase bg-slate-100 dark:bg-slate-800">
                  {item.severity}
                </span>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase ${
                    item.is_active
                      ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300"
                      : "bg-slate-100 text-slate-500 dark:bg-slate-800"
                  }`}
                >
                  {item.is_active ? "Active" : "Paused"}
                </span>
              </div>
              <p className="text-xs text-slate-600 dark:text-slate-300">{item.message}</p>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() => handleToggle(item)}
                className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 inline-flex items-center gap-1.5 cursor-pointer"
              >
                <Power className="w-3.5 h-3.5" />
                <span>{item.is_active ? "Pause" : "Activate"}</span>
              </button>
              <button
                type="button"
                onClick={() => handleDelete(item.id)}
                className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-rose-50 hover:bg-rose-100 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300 inline-flex items-center gap-1.5 cursor-pointer"
              >
                <Trash2 className="w-3.5 h-3.5" />
                <span>Delete</span>
              </button>
            </div>
          </div>
        ))}

        {!loading && items.length === 0 && (
          <div className="p-8 text-center text-xs text-slate-400 rounded-2xl border border-dashed border-slate-200 dark:border-slate-800">
            No announcements published yet.
          </div>
        )}
      </div>
    </div>
  );
}
