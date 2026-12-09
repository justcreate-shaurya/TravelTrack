"use client";

import { Check, Flag, MessageCircle } from "lucide-react";
import { useState } from "react";

import {
  Avatar,
  Badge,
  Button,
  Card,
  Field,
  IconButton,
  Pill,
  Sheet,
  Stagger,
  StaggerItem,
  Textarea,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useStore } from "@/lib/store";
import type { PoolDetail, PublicUser } from "@/lib/types";

import { firstName, seatWord } from "./util";

const REPORT_CATEGORIES = ["No-show", "Unpaid fare", "Unsafe behavior", "Harassment", "Other"] as const;

export function RidersList({ pool, meId }: { pool: PoolDetail; meId: string }) {
  const showToast = useStore((s) => s.showToast);
  const [target, setTarget] = useState<PublicUser | null>(null);
  const [category, setCategory] = useState<string>(REPORT_CATEGORIES[0]);
  const [details, setDetails] = useState("");
  const [busy, setBusy] = useState(false);

  const contactFor = (uid: string) => pool.member_contacts?.find((c) => c.user_id === uid)?.wa_link ?? null;
  const booked = pool.status === "booked";

  const openReport = (user: PublicUser) => {
    setTarget(user);
    setCategory(REPORT_CATEGORIES[0]);
    setDetails("");
  };

  const submitReport = async () => {
    if (!target || !details.trim()) return;
    setBusy(true);
    try {
      await api.createReport({
        reported_user_id: target.id,
        pool_id: pool.id,
        category,
        details: details.trim(),
      });
      setTarget(null);
      showToast("Report submitted", "success");
    } catch (err) {
      showToast(errorMessage(err, "Couldn't submit report"), "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="riders-heading">
      <div className="mb-3 flex items-baseline justify-between px-1">
        <h2 id="riders-heading" className="text-lg font-semibold">
          Riders
        </h2>
        <p className="tnum text-label text-ondark2">
          {pool.members.length} {pool.members.length === 1 ? "person" : "people"} · {seatWord(pool.seats_taken)}
        </p>
      </div>
      <Card tone="surface" pad="none" className="p-2">
        <Stagger as="ul" className="space-y-1">
          {pool.members.map((m) => {
            const wa = m.user.id === meId ? null : contactFor(m.user.id);
            const isMe = m.user.id === meId;
            const facts = [seatWord(m.seats), m.user.batch && `Batch ${m.user.batch}`, m.user.id === pool.creator.id && "Posted this ride"]
              .filter(Boolean)
              .join(" · ");
            return (
              <StaggerItem as="li" key={m.user.id} className="flex min-h-[64px] items-center gap-3 rounded-inner px-3 py-2">
                <Avatar name={m.user.name} seed={m.user.id} size="md" />
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium">
                    {m.user.name}
                    {isMe && <span className="font-normal text-ink3"> (you)</span>}
                  </p>
                  <p className="tnum truncate text-label text-ink3">{facts}</p>
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  {m.is_booker ? (
                    <Badge tone="dark" size="sm">
                      Booker
                    </Badge>
                  ) : (
                    booked &&
                    m.has_paid && (
                      <Badge tone="accent" size="sm" icon={<Check size={12} strokeWidth={2.25} aria-hidden />}>
                        Paid
                      </Badge>
                    )
                  )}
                  {wa && (
                    <a
                      href={wa}
                      target="_blank"
                      rel="noopener noreferrer"
                      aria-label={`Message ${firstName(m.user.name)} on WhatsApp`}
                      className="press inline-flex h-11 w-11 items-center justify-center rounded-full bg-accent/25 text-accentDeep"
                    >
                      <MessageCircle size={20} strokeWidth={1.75} aria-hidden />
                    </a>
                  )}
                  {!isMe && (
                    <IconButton
                      label={`Report ${firstName(m.user.name)}`}
                      variant="ghost"
                      size="sm"
                      onClick={() => openReport(m.user)}
                    >
                      <Flag size={18} strokeWidth={1.75} className="text-ink3" aria-hidden />
                    </IconButton>
                  )}
                </div>
              </StaggerItem>
            );
          })}
        </Stagger>
      </Card>

      <Sheet
        open={target !== null}
        onClose={() => !busy && setTarget(null)}
        dismissible={!busy}
        title={target ? `Report ${firstName(target.name)}` : "Report rider"}
        description="Your report goes to the campus admin team."
        footer={
          <Button full size="lg" variant="danger" loading={busy} disabled={!details.trim()} onClick={submitReport}>
            Submit report
          </Button>
        }
      >
        <div className="space-y-4 text-ink">
          <div>
            <p className="label mb-2">Reason</p>
            <div className="flex flex-wrap gap-2">
              {REPORT_CATEGORIES.map((cat) => (
                <Pill key={cat} size="sm" selected={category === cat} onClick={() => setCategory(cat)}>
                  {cat}
                </Pill>
              ))}
            </div>
          </div>
          <Field label="Details" hint="Share what happened so admins can review it.">
            <Textarea
              value={details}
              onChange={(e) => setDetails(e.target.value)}
              placeholder="Describe the issue..."
              rows={3}
            />
          </Field>
        </div>
      </Sheet>
    </section>
  );
}
