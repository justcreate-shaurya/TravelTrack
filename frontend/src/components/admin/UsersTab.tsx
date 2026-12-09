"use client";

import { AlertTriangle, Ban, LogOut, Mail, Phone, Search, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import {
  Badge,
  Button,
  Card,
  EmptyState,
  Field,
  Input,
  Pill,
  Sheet,
  Skeleton,
  Textarea,
  inputClass,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useStore } from "@/lib/store";
import { dayLabel, hhmm } from "@/lib/time";
import type { AdminUserDetail } from "@/lib/types";

type BanDuration = "24h" | "7d" | "custom" | "permanent";

type UserModal =
  | { kind: "ban"; user: AdminUserDetail }
  | { kind: "unban"; user: AdminUserDetail }
  | { kind: "warn"; user: AdminUserDetail }
  | { kind: "logout"; user: AdminUserDetail }
  | null;

export function UsersTab({ myId }: { myId: string }) {
  const showToast = useStore((s) => s.showToast);
  const [users, setUsers] = useState<AdminUserDetail[]>([]);
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState("");

  const [modal, setModal] = useState<UserModal>(null);
  const [busy, setBusy] = useState(false);

  const [duration, setDuration] = useState<BanDuration>("24h");
  const [customUntil, setCustomUntil] = useState("");
  const [reason, setReason] = useState("");
  const [sendEmail, setSendEmail] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setUsers(await api.adminUsers(q.trim()));
    } catch (err) {
      showToast(errorMessage(err, "Couldn't load users"), "error");
    } finally {
      setLoading(false);
    }
  }, [q, showToast]);

  useEffect(() => {
    const t = setTimeout(() => void load(), 200);
    return () => clearTimeout(t);
  }, [load]);

  const openModal = (kind: NonNullable<UserModal>["kind"], user: AdminUserDetail) => {
    setReason("");
    setDuration("24h");
    setCustomUntil("");
    setSendEmail(true);
    setModal({ kind, user });
  };

  const submitBan = async () => {
    if (modal?.kind !== "ban" || !reason.trim()) return;
    let bannedUntil: string | null = null;
    if (duration === "24h") {
      bannedUntil = new Date(Date.now() + 24 * 3600_000).toISOString();
    } else if (duration === "7d") {
      bannedUntil = new Date(Date.now() + 7 * 24 * 3600_000).toISOString();
    } else if (duration === "custom") {
      if (!customUntil) return;
      bannedUntil = new Date(`${customUntil}:00+05:30`).toISOString();
    }

    setBusy(true);
    try {
      const updated = await api.banUser(modal.user.id, {
        permanent: duration === "permanent",
        banned_until: bannedUntil,
        reason: reason.trim(),
      });
      setUsers((prev) => prev.map((u) => (u.id === updated.id ? updated : u)));
      setModal(null);
      showToast(duration === "permanent" ? `Banned ${updated.name}` : `Suspended ${updated.name}`, "success");
    } catch (err) {
      showToast(errorMessage(err, "Couldn't update ban status"), "error");
    } finally {
      setBusy(false);
    }
  };

  const submitUnban = async () => {
    if (modal?.kind !== "unban") return;
    setBusy(true);
    try {
      const updated = await api.unbanUser(modal.user.id, { reason: reason.trim() || null });
      setUsers((prev) => prev.map((u) => (u.id === updated.id ? updated : u)));
      setModal(null);
      showToast(`Unbanned ${updated.name}`, "success");
    } catch (err) {
      showToast(errorMessage(err, "Couldn't unban user"), "error");
    } finally {
      setBusy(false);
    }
  };

  const submitWarn = async () => {
    if (modal?.kind !== "warn" || !reason.trim()) return;
    setBusy(true);
    try {
      const updated = await api.warnUser(modal.user.id, { reason: reason.trim(), send_email: sendEmail });
      setUsers((prev) => prev.map((u) => (u.id === updated.id ? updated : u)));
      setModal(null);
      showToast(`Warning sent to ${modal.user.name}`, "success");
    } catch (err) {
      showToast(errorMessage(err, "Couldn't warn user"), "error");
    } finally {
      setBusy(false);
    }
  };

  const submitForceLogout = async () => {
    if (modal?.kind !== "logout" || !reason.trim()) return;
    setBusy(true);
    try {
      await api.forceLogoutUser(modal.user.id, { reason: reason.trim() });
      setModal(null);
      showToast(`Signed out ${modal.user.name}`, "success");
    } catch (err) {
      showToast(errorMessage(err, "Couldn't force sign-out"), "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <Card tone="surface" pad="sm">
        <Input
          type="search"
          leading={<Search size={18} strokeWidth={1.75} aria-hidden />}
          placeholder="Search by name, email, or phone..."
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      </Card>

      {loading ? (
        <div className="space-y-3">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-36 rounded-card" />
          ))}
        </div>
      ) : users.length === 0 ? (
        <EmptyState title="No matching users" body="Try a different name, email, or phone number." />
      ) : (
        <div className="space-y-3">
          {users.map((u) => (
            <Card key={u.id} tone="surface" className="space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-base font-semibold">{u.name}</h3>
                    {u.is_banned ? (
                      <Badge tone="danger" size="sm">
                        {u.banned_until ? `Suspended until ${dayLabel(u.banned_until)} ${hhmm(u.banned_until)}` : "Permanent ban"}
                      </Badge>
                    ) : (
                      <Badge tone="accent" size="sm">
                        Active
                      </Badge>
                    )}
                    {u.warnings_count > 0 && (
                      <Badge tone="warn" size="sm" className="tnum">
                        {u.warnings_count} {u.warnings_count === 1 ? "warning" : "warnings"}
                      </Badge>
                    )}
                  </div>

                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-label text-ink2">
                    <span className="flex items-center gap-1">
                      <Mail size={13} strokeWidth={1.75} aria-hidden />
                      {u.email}
                    </span>
                    {u.phone && (
                      <span className="tnum flex items-center gap-1">
                        <Phone size={13} strokeWidth={1.75} aria-hidden />
                        {u.phone}
                      </span>
                    )}
                    {u.batch && <span>Batch {u.batch}</span>}
                  </div>
                </div>

                <div className="tnum flex gap-2 text-label text-ink2">
                  <span className="rounded-full bg-soft px-3 py-1">{u.active_pools_count} active</span>
                  <span className="rounded-full bg-soft px-3 py-1">{u.past_rides_count} past</span>
                </div>
              </div>

              {u.is_banned && u.ban_reason && (
                <p className="rounded-inner bg-soft px-3 py-2 text-label text-danger">Ban reason: {u.ban_reason}</p>
              )}

              {u.id !== myId && (
                <div className="flex flex-wrap gap-2 pt-1">
                  {u.is_banned ? (
                    <Button size="sm" variant="soft" icon={<ShieldCheck size={15} strokeWidth={1.75} aria-hidden />} onClick={() => openModal("unban", u)}>
                      Unban
                    </Button>
                  ) : (
                    <Button size="sm" variant="danger" icon={<Ban size={15} strokeWidth={1.75} aria-hidden />} onClick={() => openModal("ban", u)}>
                      Suspend / Ban
                    </Button>
                  )}
                  <Button size="sm" variant="soft" icon={<AlertTriangle size={15} strokeWidth={1.75} aria-hidden />} onClick={() => openModal("warn", u)}>
                    Warn
                  </Button>
                  <Button size="sm" variant="ghost" icon={<LogOut size={15} strokeWidth={1.75} aria-hidden />} onClick={() => openModal("logout", u)}>
                    Force sign-out
                  </Button>
                </div>
              )}
            </Card>
          ))}
        </div>
      )}

      <Sheet
        open={modal?.kind === "ban"}
        onClose={() => !busy && setModal(null)}
        dismissible={!busy}
        title={modal?.kind === "ban" ? `Suspend or ban ${modal.user.name}` : "Suspend / Ban"}
        footer={
          <Button
            full
            size="lg"
            variant="danger"
            loading={busy}
            disabled={!reason.trim() || (duration === "custom" && !customUntil)}
            onClick={() => void submitBan()}
          >
            {duration === "permanent" ? "Permanently ban" : "Suspend user"}
          </Button>
        }
      >
        <div className="space-y-4">
          <div>
            <p className="label mb-2">Duration</p>
            <div className="flex flex-wrap gap-2">
              {(
                [
                  { value: "24h", label: "24 hours" },
                  { value: "7d", label: "7 days" },
                  { value: "custom", label: "Custom" },
                  { value: "permanent", label: "Permanent" },
                ] as const
              ).map((opt) => (
                <Pill key={opt.value} size="sm" selected={duration === opt.value} onClick={() => setDuration(opt.value)}>
                  {opt.label}
                </Pill>
              ))}
            </div>
          </div>
          {duration === "custom" && (
            <Field label="Until (IST)">
              <input type="datetime-local" className={inputClass} value={customUntil} onChange={(e) => setCustomUntil(e.target.value)} />
            </Field>
          )}
          <Field label="Reason">
            <Textarea value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why is this account being restricted?" rows={3} />
          </Field>
        </div>
      </Sheet>

      <Sheet
        open={modal?.kind === "unban"}
        onClose={() => !busy && setModal(null)}
        dismissible={!busy}
        title={modal?.kind === "unban" ? `Unban ${modal.user.name}` : "Unban user"}
        footer={
          <Button full size="lg" loading={busy} onClick={() => void submitUnban()}>
            Restore access
          </Button>
        }
      >
        <Field label="Reason" hint="Optional note for the audit log">
          <Textarea value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason for unbanning..." rows={3} />
        </Field>
      </Sheet>

      <Sheet
        open={modal?.kind === "warn"}
        onClose={() => !busy && setModal(null)}
        dismissible={!busy}
        title={modal?.kind === "warn" ? `Warn ${modal.user.name}` : "Warn user"}
        footer={
          <Button full size="lg" variant="dark" loading={busy} disabled={!reason.trim()} onClick={() => void submitWarn()}>
            Send warning
          </Button>
        }
      >
        <div className="space-y-4">
          <Field label="Warning reason">
            <Textarea value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Describe the policy violation..." rows={3} />
          </Field>
          <Pill size="sm" selected={sendEmail} onClick={() => setSendEmail((v) => !v)}>
            Also notify via email
          </Pill>
        </div>
      </Sheet>

      <Sheet
        open={modal?.kind === "logout"}
        onClose={() => !busy && setModal(null)}
        dismissible={!busy}
        title={modal?.kind === "logout" ? `Force sign-out ${modal.user.name}` : "Force sign-out"}
        description="Invalidates active sessions for this user. A short reason is required."
        footer={
          <Button full size="lg" variant="danger" loading={busy} disabled={!reason.trim()} onClick={() => void submitForceLogout()}>
            Force sign-out
          </Button>
        }
      >
        <Field label="Reason">
          <Textarea value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason for forcing sign-out..." rows={3} />
        </Field>
      </Sheet>
    </div>
  );
}
