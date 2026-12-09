"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Badge, Button, Card, EmptyState, Skeleton } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useStore } from "@/lib/store";
import { dayLabel, hhmm } from "@/lib/time";
import type { AuditLog } from "@/lib/types";

const PAGE_LIMIT = 25;

export function AuditLogTab() {
  const showToast = useStore((s) => s.showToast);
  const [items, setItems] = useState<AuditLog[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.adminAuditLogs((page - 1) * PAGE_LIMIT, PAGE_LIMIT);
      setItems(res.items);
      setTotal(res.total);
    } catch (err) {
      showToast(errorMessage(err, "Couldn't load audit logs"), "error");
    } finally {
      setLoading(false);
    }
  }, [page, showToast]);

  useEffect(() => {
    void load();
  }, [load]);

  const totalPages = Math.max(1, Math.ceil(total / PAGE_LIMIT));

  if (loading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 5 }, (_, i) => (
          <Skeleton key={i} className="h-24 rounded-card" />
        ))}
      </div>
    );
  }

  if (items.length === 0) {
    return <EmptyState title="No audit logs yet" body="Admin actions will be recorded here." />;
  }

  return (
    <div className="space-y-4">
      <div className="space-y-2.5">
        {items.map((log) => (
          <Card key={log.id} tone="surface" pad="sm" className="space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="dark" size="sm">
                  {log.action}
                </Badge>
                {(log.target_type || log.target_id) && (
                  <span className="tnum text-label text-ink2">
                    {[log.target_type, log.target_id].filter(Boolean).join(" · ")}
                  </span>
                )}
              </div>
              <span className="tnum text-label text-ink3">
                {dayLabel(log.created_at)} {hhmm(log.created_at)}
              </span>
            </div>

            <p className="text-label text-ink2">
              By {log.admin?.name || log.admin?.email || log.admin_id || "System"}
            </p>

            {log.reason && <p className="rounded-inner bg-soft px-3 py-2 text-sm text-ink">{log.reason}</p>}
          </Card>
        ))}
      </div>

      <div className="flex items-center justify-between gap-3 pt-1">
        <Button
          size="sm"
          variant="soft"
          disabled={page <= 1}
          icon={<ChevronLeft size={16} strokeWidth={1.75} aria-hidden />}
          onClick={() => setPage((p) => Math.max(1, p - 1))}
        >
          Previous
        </Button>
        <span className="tnum text-label text-ink2">
          Page {page} of {totalPages} · {total} entries
        </span>
        <Button
          size="sm"
          variant="soft"
          disabled={page >= totalPages}
          iconRight={<ChevronRight size={16} strokeWidth={1.75} aria-hidden />}
          onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
        >
          Next
        </Button>
      </div>
    </div>
  );
}
