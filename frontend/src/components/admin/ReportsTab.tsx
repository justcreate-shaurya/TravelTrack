"use client";

import { Check, ExternalLink, X } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import {
  Badge,
  Button,
  Card,
  EmptyState,
  Field,
  SegmentedTabs,
  Skeleton,
  Textarea,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { ROUTES } from "@/lib/routes";
import { useStore } from "@/lib/store";
import { dayLabel, hhmm } from "@/lib/time";
import type { ReportStatus, UserReport } from "@/lib/types";

function reportTone(status: ReportStatus) {
  if (status === "open") return "warn" as const;
  if (status === "resolved") return "accent" as const;
  return "neutral" as const;
}

export function ReportsTab() {
  const showToast = useStore((s) => s.showToast);
  const [status, setStatus] = useState<ReportStatus>("open");
  const [reports, setReports] = useState<UserReport[]>([]);
  const [loading, setLoading] = useState(true);
  const [notesById, setNotesById] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setReports(await api.adminReports(status));
    } catch (err) {
      showToast(errorMessage(err, "Couldn't load reports"), "error");
    } finally {
      setLoading(false);
    }
  }, [status, showToast]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleResolve = async (id: string, nextStatus: "resolved" | "dismissed") => {
    setBusyId(id);
    try {
      const notes = notesById[id]?.trim() || null;
      await api.resolveReport(id, { status: nextStatus, admin_notes: notes });
      setReports((prev) => prev.filter((r) => r.id !== id));
      showToast(nextStatus === "resolved" ? "Report resolved" : "Report dismissed", "success");
    } catch (err) {
      showToast(errorMessage(err, "Couldn't update report"), "error");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-4">
      <SegmentedTabs<ReportStatus>
        label="Report status"
        value={status}
        onChange={setStatus}
        options={[
          { value: "open", label: "Open" },
          { value: "resolved", label: "Resolved" },
          { value: "dismissed", label: "Dismissed" },
        ]}
      />

      {loading ? (
        <div className="space-y-3">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-40 rounded-card" />
          ))}
        </div>
      ) : reports.length === 0 ? (
        <EmptyState title={`No ${status} reports`} body="Reports submitted by riders will appear here." />
      ) : (
        <div className="space-y-3">
          {reports.map((r) => (
            <Card key={r.id} tone="surface" className="space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="dark" size="sm">
                      {r.category}
                    </Badge>
                    <Badge tone={reportTone(r.status)} size="sm">
                      {r.status}
                    </Badge>
                  </div>
                  <p className="text-base font-semibold">
                    {r.reported_user?.name ?? r.reported_user_id}{" "}
                    {r.reported_user?.email && (
                      <span className="text-label font-normal text-ink3">({r.reported_user.email})</span>
                    )}
                  </p>
                  <p className="tnum text-label text-ink3">
                    Reported by {r.reporter?.name ?? r.reporter_id} · {dayLabel(r.created_at)} {hhmm(r.created_at)}
                  </p>
                </div>

                {r.pool_id && (
                  <Link
                    href={ROUTES.pool(r.pool_id)}
                    className="inline-flex h-9 items-center gap-1.5 rounded-full bg-soft px-3 text-label font-medium text-ink transition-colors hover:bg-soft/70"
                  >
                    <span>View ride</span>
                    <ExternalLink size={14} strokeWidth={1.75} aria-hidden />
                  </Link>
                )}
              </div>

              <p className="rounded-inner bg-soft p-3 text-sm text-ink">{r.details}</p>

              {r.status === "open" ? (
                <div className="space-y-3 pt-1">
                  <Field label="Admin notes">
                    <Textarea
                      value={notesById[r.id] ?? ""}
                      onChange={(e) => setNotesById((prev) => ({ ...prev, [r.id]: e.target.value }))}
                      placeholder="Optional resolution notes..."
                      rows={2}
                    />
                  </Field>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      variant="primary"
                      loading={busyId === r.id}
                      disabled={busyId !== null}
                      icon={<Check size={15} strokeWidth={1.75} aria-hidden />}
                      onClick={() => void handleResolve(r.id, "resolved")}
                    >
                      Resolve
                    </Button>
                    <Button
                      size="sm"
                      variant="soft"
                      loading={busyId === r.id}
                      disabled={busyId !== null}
                      icon={<X size={15} strokeWidth={1.75} aria-hidden />}
                      onClick={() => void handleResolve(r.id, "dismissed")}
                    >
                      Dismiss
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="space-y-1 text-label text-ink2">
                  {r.admin_notes && <p>Notes: {r.admin_notes}</p>}
                  {r.resolved_at && (
                    <p className="tnum text-ink3">
                      Updated {dayLabel(r.resolved_at)} {hhmm(r.resolved_at)}
                    </p>
                  )}
                </div>
              )}
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
