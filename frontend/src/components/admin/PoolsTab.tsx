"use client";

import { ArrowRightLeft, Ban, Edit3, Mail, MapPin, Phone, Search, UserMinus } from "lucide-react";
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
  VehicleIcon,
  inputClass,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useStore } from "@/lib/store";
import { dayLabel, hhmm } from "@/lib/time";
import type { AdminContactUser, AdminPool, Vehicle } from "@/lib/types";

const STATUS_OPTIONS = [
  { value: "", label: "All" },
  { value: "open", label: "Open" },
  { value: "full", label: "Full" },
  { value: "booked", label: "Booked" },
  { value: "departed", label: "Departed" },
  { value: "cancelled", label: "Cancelled" },
] as const;

const VEHICLES: Vehicle[] = ["auto", "sedan", "suv", "muv"];

function statusTone(status: AdminPool["status"]) {
  if (status === "open") return "accent" as const;
  if (status === "full") return "warn" as const;
  if (status === "booked") return "dark" as const;
  if (status === "cancelled") return "danger" as const;
  return "neutral" as const;
}

function toIstInput(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(d);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}T${get("hour")}:${get("minute")}`;
}

function fromIstInput(val: string): string | undefined {
  if (!val) return undefined;
  return new Date(`${val}:00+05:30`).toISOString();
}

type PoolModal =
  | { kind: "edit"; pool: AdminPool }
  | { kind: "transfer"; pool: AdminPool }
  | { kind: "kick"; pool: AdminPool; user: AdminContactUser }
  | { kind: "cancel"; pool: AdminPool }
  | null;

export function PoolsTab() {
  const showToast = useStore((s) => s.showToast);
  const [pools, setPools] = useState<AdminPool[]>([]);
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [date, setDate] = useState("");

  const [modal, setModal] = useState<PoolModal>(null);
  const [busy, setBusy] = useState(false);

  const [originName, setOriginName] = useState("");
  const [destName, setDestName] = useState("");
  const [meetingPoint, setMeetingPoint] = useState("");
  const [windowStart, setWindowStart] = useState("");
  const [windowEnd, setWindowEnd] = useState("");
  const [vehicle, setVehicle] = useState<Vehicle>("sedan");
  const [maxSeats, setMaxSeats] = useState("4");
  const [newCreatorId, setNewCreatorId] = useState("");
  const [reason, setReason] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const list = await api.adminPools({ q: q.trim() || undefined, status: status || undefined, date: date || undefined });
      setPools(list);
    } catch (err) {
      showToast(errorMessage(err, "Couldn't load pools"), "error");
    } finally {
      setLoading(false);
    }
  }, [q, status, date, showToast]);

  useEffect(() => {
    const t = setTimeout(() => void load(), 200);
    return () => clearTimeout(t);
  }, [load]);

  const openEdit = (pool: AdminPool) => {
    setOriginName(pool.origin.name);
    setDestName(pool.destination.name);
    setMeetingPoint(pool.meeting_point);
    setWindowStart(toIstInput(pool.window_start));
    setWindowEnd(toIstInput(pool.window_end));
    setVehicle(pool.vehicle);
    setMaxSeats(String(pool.max_seats));
    setReason("");
    setModal({ kind: "edit", pool });
  };

  const openTransfer = (pool: AdminPool) => {
    const candidate = pool.members.find((m) => m.user.id !== pool.creator.id)?.user.id ?? "";
    setNewCreatorId(candidate);
    setReason("");
    setModal({ kind: "transfer", pool });
  };

  const openKick = (pool: AdminPool, user: AdminContactUser) => {
    setReason("");
    setModal({ kind: "kick", pool, user });
  };

  const openCancel = (pool: AdminPool) => {
    setReason("");
    setModal({ kind: "cancel", pool });
  };

  const submitEdit = async () => {
    if (modal?.kind !== "edit") return;
    setBusy(true);
    try {
      await api.adminUpdatePool(modal.pool.id, {
        origin_name: originName.trim() || undefined,
        dest_name: destName.trim() || undefined,
        meeting_point: meetingPoint.trim() || undefined,
        window_start: fromIstInput(windowStart),
        window_end: fromIstInput(windowEnd),
        vehicle,
        max_seats: Number(maxSeats) || undefined,
        reason: reason.trim() || undefined,
      });
      setModal(null);
      showToast("Pool updated", "success");
      await load();
    } catch (err) {
      showToast(errorMessage(err, "Couldn't update pool"), "error");
    } finally {
      setBusy(false);
    }
  };

  const submitTransfer = async () => {
    if (modal?.kind !== "transfer" || !newCreatorId.trim()) return;
    setBusy(true);
    try {
      await api.adminTransferPool(modal.pool.id, newCreatorId.trim(), reason.trim() || undefined);
      setModal(null);
      showToast("Creator transferred", "success");
      await load();
    } catch (err) {
      showToast(errorMessage(err, "Couldn't transfer creator"), "error");
    } finally {
      setBusy(false);
    }
  };

  const submitKick = async () => {
    if (modal?.kind !== "kick" || !reason.trim()) return;
    setBusy(true);
    try {
      await api.adminKickMember(modal.pool.id, modal.user.id, reason.trim());
      setModal(null);
      showToast(`Removed ${modal.user.name}`, "success");
      await load();
    } catch (err) {
      showToast(errorMessage(err, "Couldn't remove rider"), "error");
    } finally {
      setBusy(false);
    }
  };

  const submitCancel = async () => {
    if (modal?.kind !== "cancel" || !reason.trim()) return;
    setBusy(true);
    try {
      await api.adminCancelPool(modal.pool.id, reason.trim());
      setModal(null);
      showToast("Pool cancelled", "success");
      await load();
    } catch (err) {
      showToast(errorMessage(err, "Couldn't cancel pool"), "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <Card tone="surface" pad="sm" className="space-y-3">
        <div className="flex flex-col gap-3 sm:flex-row">
          <div className="flex-1">
            <Input
              type="search"
              leading={<Search size={18} strokeWidth={1.75} aria-hidden />}
              placeholder="Search route, creator, or pool ID..."
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
          <input
            type="date"
            aria-label="Filter by date"
            className={`${inputClass} sm:w-44`}
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
        </div>
        <div className="flex flex-wrap gap-2">
          {STATUS_OPTIONS.map((opt) => (
            <Pill key={opt.value || "all"} size="sm" selected={status === opt.value} onClick={() => setStatus(opt.value)}>
              {opt.label}
            </Pill>
          ))}
        </div>
      </Card>

      {loading ? (
        <div className="space-y-3">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-44 rounded-card" />
          ))}
        </div>
      ) : pools.length === 0 ? (
        <EmptyState title="No matching pools" body="Try adjusting your search or status filter." />
      ) : (
        <div className="space-y-3">
          {pools.map((p) => (
            <Card key={p.id} tone="surface" className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-lg font-semibold">
                      {p.origin.name} → {p.destination.name}
                    </h3>
                    <Badge tone={statusTone(p.status)} size="sm">
                      {p.status}
                    </Badge>
                  </div>
                  <p className="tnum text-label text-ink2">
                    {dayLabel(p.window_start)} · {hhmm(p.window_start)} – {hhmm(p.window_end)} IST
                  </p>
                  <p className="flex items-center gap-1.5 text-label text-ink3">
                    <MapPin size={14} strokeWidth={1.75} aria-hidden />
                    <span>{p.meeting_point}</span>
                    <span>·</span>
                    <VehicleIcon vehicle={p.vehicle} size={14} />
                    <span className="tnum">
                      {p.seats_taken}/{p.max_seats} seats
                    </span>
                  </p>
                </div>

                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="soft" icon={<Edit3 size={15} strokeWidth={1.75} aria-hidden />} onClick={() => openEdit(p)}>
                    Edit
                  </Button>
                  <Button size="sm" variant="soft" icon={<ArrowRightLeft size={15} strokeWidth={1.75} aria-hidden />} onClick={() => openTransfer(p)}>
                    Transfer
                  </Button>
                  {p.status !== "cancelled" && (
                    <Button size="sm" variant="danger" icon={<Ban size={15} strokeWidth={1.75} aria-hidden />} onClick={() => openCancel(p)}>
                      Cancel
                    </Button>
                  )}
                </div>
              </div>

              <div className="rounded-inner bg-soft p-3 text-label">
                <p className="font-medium text-ink">Creator: {p.creator.name}</p>
                <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-ink2">
                  <span className="flex items-center gap-1">
                    <Mail size={13} strokeWidth={1.75} aria-hidden />
                    {p.creator.email}
                  </span>
                  {p.creator.phone && (
                    <span className="tnum flex items-center gap-1">
                      <Phone size={13} strokeWidth={1.75} aria-hidden />
                      {p.creator.phone}
                    </span>
                  )}
                </div>
              </div>

              <div className="space-y-2">
                <p className="label">Riders ({p.members.length})</p>
                <ul className="space-y-1.5">
                  {p.members.map((m) => (
                    <li key={m.user.id} className="flex flex-wrap items-center justify-between gap-2 rounded-inner bg-soft px-3 py-2">
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium">
                          {m.user.name}{" "}
                          <span className="tnum font-normal text-ink3">
                            · {m.seats} {m.seats === 1 ? "seat" : "seats"}
                          </span>
                        </p>
                        <p className="tnum truncate text-label text-ink3">
                          {m.user.email}
                          {m.user.phone ? ` · ${m.user.phone}` : ""}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        {m.is_booker && (
                          <Badge tone="dark" size="sm">
                            Booker
                          </Badge>
                        )}
                        {m.has_paid && (
                          <Badge tone="accent" size="sm">
                            Paid
                          </Badge>
                        )}
                        {m.user.id !== p.creator.id && (
                          <Button
                            size="sm"
                            variant="ghost"
                            icon={<UserMinus size={14} strokeWidth={1.75} aria-hidden />}
                            onClick={() => openKick(p, m.user)}
                          >
                            Kick
                          </Button>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>

              {(p.settlement || p.total_fare != null) && (
                <div className="rounded-inner border border-line p-3 text-label">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium text-ink">Settlement audit</span>
                    <span className="tnum text-ink2">
                      Total ₹{p.settlement?.total_fare ?? p.total_fare}
                      {p.booked_via ? ` · ${p.booked_via}` : ""}
                      {p.settlement ? ` · ₹${p.settlement.per_seat}/seat` : ""}
                    </span>
                  </div>
                  {p.settlement?.lines && p.settlement.lines.length > 0 && (
                    <ul className="mt-2 space-y-1">
                      {p.settlement.lines.map((line) => (
                        <li key={line.user.id} className="flex items-center justify-between text-ink2">
                          <span className="truncate">
                            {line.user.name} ({line.seats})
                          </span>
                          <span className="tnum flex items-center gap-2">
                            ₹{line.amount}
                            <Badge tone={line.has_paid ? "accent" : "warn"} size="sm">
                              {line.has_paid ? "Paid" : "Unpaid"}
                            </Badge>
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </Card>
          ))}
        </div>
      )}

      <Sheet
        open={modal?.kind === "edit"}
        onClose={() => !busy && setModal(null)}
        dismissible={!busy}
        title="Edit pool"
        footer={
          <Button full size="lg" loading={busy} onClick={() => void submitEdit()}>
            Save changes
          </Button>
        }
      >
        <div className="space-y-3">
          <Field label="Origin">
            <Input value={originName} onChange={(e) => setOriginName(e.target.value)} />
          </Field>
          <Field label="Destination">
            <Input value={destName} onChange={(e) => setDestName(e.target.value)} />
          </Field>
          <Field label="Meeting point">
            <Input value={meetingPoint} onChange={(e) => setMeetingPoint(e.target.value)} />
          </Field>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Window start (IST)">
              <input type="datetime-local" className={inputClass} value={windowStart} onChange={(e) => setWindowStart(e.target.value)} />
            </Field>
            <Field label="Window end (IST)">
              <input type="datetime-local" className={inputClass} value={windowEnd} onChange={(e) => setWindowEnd(e.target.value)} />
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Vehicle">
              <select className={inputClass} value={vehicle} onChange={(e) => setVehicle(e.target.value as Vehicle)}>
                {VEHICLES.map((v) => (
                  <option key={v} value={v}>
                    {v.toUpperCase()}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Max seats">
              <Input type="number" min={1} max={12} value={maxSeats} onChange={(e) => setMaxSeats(e.target.value)} />
            </Field>
          </div>
          <Field label="Reason" hint="Recorded in audit log">
            <Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Optional reason..." />
          </Field>
        </div>
      </Sheet>

      <Sheet
        open={modal?.kind === "transfer"}
        onClose={() => !busy && setModal(null)}
        dismissible={!busy}
        title="Transfer creator"
        footer={
          <Button full size="lg" loading={busy} disabled={!newCreatorId.trim()} onClick={() => void submitTransfer()}>
            Transfer ownership
          </Button>
        }
      >
        <div className="space-y-3">
          {modal?.kind === "transfer" && modal.pool.members.length > 1 && (
            <div>
              <p className="label mb-2">Pick a rider</p>
              <div className="flex flex-wrap gap-2">
                {modal.pool.members
                  .filter((m) => m.user.id !== modal.pool.creator.id)
                  .map((m) => (
                    <Pill key={m.user.id} size="sm" selected={newCreatorId === m.user.id} onClick={() => setNewCreatorId(m.user.id)}>
                      {m.user.name}
                    </Pill>
                  ))}
              </div>
            </div>
          )}
          <Field label="New creator ID">
            <Input value={newCreatorId} onChange={(e) => setNewCreatorId(e.target.value)} placeholder="User ID" />
          </Field>
          <Field label="Reason">
            <Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Optional reason..." />
          </Field>
        </div>
      </Sheet>

      <Sheet
        open={modal?.kind === "kick"}
        onClose={() => !busy && setModal(null)}
        dismissible={!busy}
        title={modal?.kind === "kick" ? `Kick ${modal.user.name}` : "Kick rider"}
        description="A short reason is required for the audit log."
        footer={
          <Button full size="lg" variant="danger" loading={busy} disabled={!reason.trim()} onClick={() => void submitKick()}>
            Remove rider
          </Button>
        }
      >
        <Field label="Reason">
          <Textarea value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why is this rider being removed?" rows={3} />
        </Field>
      </Sheet>

      <Sheet
        open={modal?.kind === "cancel"}
        onClose={() => !busy && setModal(null)}
        dismissible={!busy}
        title="Force cancel pool"
        description="This cancels the ride for all riders. A short reason is required."
        footer={
          <Button full size="lg" variant="danger" loading={busy} disabled={!reason.trim()} onClick={() => void submitCancel()}>
            Force cancel pool
          </Button>
        }
      >
        <Field label="Reason">
          <Textarea value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason for cancelling this pool..." rows={3} />
        </Field>
      </Sheet>
    </div>
  );
}
