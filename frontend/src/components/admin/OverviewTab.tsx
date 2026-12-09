"use client";

import { AlertTriangle, CarTaxiFront, Megaphone, Send, TrendingUp, Users } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import {
  Badge,
  Button,
  Card,
  EmptyState,
  Field,
  Input,
  Pill,
  Skeleton,
  Textarea,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useStore } from "@/lib/store";
import type { AdminOverview } from "@/lib/types";

export function OverviewTab() {
  const showToast = useStore((s) => s.showToast);
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [poolId, setPoolId] = useState("");
  const [sendPush, setSendPush] = useState(true);
  const [sendEmail, setSendEmail] = useState(false);
  const [sending, setSending] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setFailed(false);
    try {
      setOverview(await api.adminOverview());
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const sendAnnouncement = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !body.trim()) return;
    setSending(true);
    try {
      await api.createAnnouncement({
        title: title.trim(),
        body: body.trim(),
        pool_id: poolId.trim() || null,
        send_push: sendPush,
        send_email: sendEmail,
      });
      setTitle("");
      setBody("");
      setPoolId("");
      showToast("Announcement sent", "success");
    } catch (err) {
      showToast(errorMessage(err, "Couldn't send announcement"), "error");
    } finally {
      setSending(false);
    }
  };

  if (loading) {
    return (
      <div className="space-y-4">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-28 rounded-card" />
          ))}
        </div>
        <Skeleton className="h-44 rounded-card" />
        <Skeleton className="h-64 rounded-card" />
      </div>
    );
  }

  if (failed || !overview) {
    return (
      <EmptyState
        title="Couldn't load overview"
        body="Check your admin permissions or connection and try again."
        action={<Button onClick={() => void load()}>Retry</Button>}
      />
    );
  }

  const fillPct =
    overview.total_seats > 0
      ? Math.round((overview.seats_taken / overview.total_seats) * 100)
      : Math.round(overview.seat_fill_rate <= 1 ? overview.seat_fill_rate * 100 : overview.seat_fill_rate);

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Card tone="dark" pad="sm" className="space-y-2">
          <div className="flex items-center justify-between text-ondark2">
            <span className="text-label">Active pools</span>
            <CarTaxiFront size={18} strokeWidth={1.75} aria-hidden />
          </div>
          <p className="tnum text-2xl font-semibold text-ondark">{overview.active_pools}</p>
        </Card>

        <Card tone="surface" pad="sm" className="space-y-2">
          <div className="flex items-center justify-between text-ink3">
            <span className="text-label">Seat fill rate</span>
            <TrendingUp size={18} strokeWidth={1.75} aria-hidden />
          </div>
          <p className="tnum text-2xl font-semibold">{fillPct}%</p>
          <p className="tnum text-label text-ink3">
            {overview.seats_taken}/{overview.total_seats} seats
          </p>
        </Card>

        <Card tone="surface" pad="sm" className="space-y-2">
          <div className="flex items-center justify-between text-ink3">
            <span className="text-label">Recent signups</span>
            <Users size={18} strokeWidth={1.75} aria-hidden />
          </div>
          <p className="tnum text-2xl font-semibold">{overview.recent_signups}</p>
        </Card>

        <Card tone={overview.open_reports > 0 ? "warn" : "surface"} pad="sm" className="space-y-2">
          <div className="flex items-center justify-between opacity-80">
            <span className="text-label">Open reports</span>
            <AlertTriangle size={18} strokeWidth={1.75} aria-hidden />
          </div>
          <p className="tnum text-2xl font-semibold">{overview.open_reports}</p>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card tone="surface" className="space-y-3">
          <h2 className="text-lg font-semibold">Top routes</h2>
          {overview.top_routes.length === 0 ? (
            <p className="text-label text-ink3">No route data yet.</p>
          ) : (
            <ul className="space-y-2">
              {overview.top_routes.map((r, i) => (
                <li key={`${r.origin}-${r.destination}-${i}`} className="flex items-center justify-between gap-3 rounded-inner bg-soft px-3.5 py-2.5">
                  <span className="min-w-0 truncate text-sm font-medium">
                    {r.origin} → {r.destination}
                  </span>
                  <Badge tone="neutral" size="sm" className="tnum shrink-0">
                    {r.count}
                  </Badge>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card tone="surface" className="space-y-4">
          <div className="flex items-center gap-2">
            <Megaphone size={18} strokeWidth={1.75} className="text-ink2" aria-hidden />
            <h2 className="text-lg font-semibold">Send announcement</h2>
          </div>
          <form onSubmit={(e) => void sendAnnouncement(e)} className="space-y-3">
            <Field label="Title">
              <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Campus shuttle update" required />
            </Field>
            <Field label="Message">
              <Textarea value={body} onChange={(e) => setBody(e.target.value)} placeholder="Share an update with riders..." rows={3} required />
            </Field>
            <Field label="Pool ID" hint="Optional. Leave blank to notify all users.">
              <Input value={poolId} onChange={(e) => setPoolId(e.target.value)} placeholder="Specific pool ID (optional)" />
            </Field>
            <div className="flex flex-wrap gap-2 pt-1">
              <Pill size="sm" selected={sendPush} onClick={() => setSendPush((v) => !v)}>
                Push notification
              </Pill>
              <Pill size="sm" selected={sendEmail} onClick={() => setSendEmail((v) => !v)}>
                Email
              </Pill>
            </div>
            <Button type="submit" full size="md" loading={sending} disabled={!title.trim() || !body.trim()} icon={<Send size={16} strokeWidth={1.75} aria-hidden />}>
              Publish announcement
            </Button>
          </form>
        </Card>
      </div>
    </div>
  );
}
