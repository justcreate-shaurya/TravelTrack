"use client";

import { ChevronLeft } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { AuthGate } from "@/components/AuthGate";
import { AuditLogTab } from "@/components/admin/AuditLogTab";
import { OverviewTab } from "@/components/admin/OverviewTab";
import { PoolsTab } from "@/components/admin/PoolsTab";
import { ReportsTab } from "@/components/admin/ReportsTab";
import { UsersTab } from "@/components/admin/UsersTab";
import { IconButton, SegmentedTabs } from "@/components/ui";
import { AppShell, PageHeader, ROUTES } from "@/components/ui/AppShell";
import { useStore } from "@/lib/store";

type AdminTab = "overview" | "pools" | "users" | "reports" | "audit";

export default function AdminPage() {
  return (
    <AuthGate>
      <AdminContent />
    </AuthGate>
  );
}

function AdminContent() {
  const router = useRouter();
  const me = useStore((s) => s.me);
  const [tab, setTab] = useState<AdminTab>("overview");

  useEffect(() => {
    if (me && !me.is_admin) {
      router.replace(ROUTES.home);
    }
  }, [me, router]);

  if (!me || !me.is_admin) return null;

  return (
    <AppShell
      nav={false}
      header={
        <PageHeader
          compact
          title="Admin"
          leading={
            <IconButton label="Back to home" variant="surface" href={ROUTES.home}>
              <ChevronLeft size={20} strokeWidth={1.75} aria-hidden />
            </IconButton>
          }
        />
      }
    >
      <div className="space-y-4 pb-8 pt-2">
        <div className="no-scrollbar overflow-x-auto">
          <SegmentedTabs<AdminTab>
            label="Admin sections"
            value={tab}
            onChange={setTab}
            size="sm"
            full={false}
            className="min-w-full"
            options={[
              { value: "overview", label: "Overview" },
              { value: "pools", label: "Pools" },
              { value: "users", label: "Users" },
              { value: "reports", label: "Reports" },
              { value: "audit", label: "Audit Log" },
            ]}
          />
        </div>

        {tab === "overview" && <OverviewTab />}
        {tab === "pools" && <PoolsTab />}
        {tab === "users" && <UsersTab myId={me.id} />}
        {tab === "reports" && <ReportsTab />}
        {tab === "audit" && <AuditLogTab />}
      </div>
    </AppShell>
  );
}
