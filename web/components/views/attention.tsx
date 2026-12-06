"use client";
/** Needs attention: the full lists behind the home page's "Needs you" and "Project health check" cards, with search
 *  and pages, so nothing is ever crammed onto the home page. */
import { useApp } from "@/lib/app";
import { usePaged } from "../table";
import { ErrorCard, Skeleton } from "../ui";
import { NoneRow, PageTitle, Section } from "../x";
import { buildChecks, buildNeeds, CheckLine, groupAlerts, NeedLine, useHomeData } from "./home";

const PAGE_ROWS = 10;

export function AttentionView() {
  const { t } = useApp();
  const [d, err, reload] = useHomeData();
  const groups = d ? groupAlerts(d.al.filter((a) => a.status === "open")) : [];
  const needs = d ? buildNeeds(d, groups, t) : [];
  const checks = d ? buildChecks(d.its, groups, t) : [];
  const needPage = usePaged(needs, PAGE_ROWS, "items");
  const checkPage = usePaged(checks, PAGE_ROWS, "checks");
  if (err) return <ErrorCard err={err} retry={reload} />;
  if (!d) return <Skeleton rows={2} height={200} />;
  return (
    <>
      <PageTitle title={t("Needs attention")} crumbs={[{ href: "/", label: t("Home") }]}
        sub={t("Every decision waiting for you, every open route disruption, and the full project health check.")} />
      <div className="x-stack">
        <Section id="needs" title={t("Needs you")} total={needs.length}>
          {needs.length ? <ul className="x-rows">{needPage.slice.map((r) => <NeedLine key={r.key} r={r} reload={reload} />)}</ul>
            : <NoneRow text={t("You're all caught up.")} />}
          {needPage.pager}
        </Section>
        <Section id="health" title={t("Project health check")} total={checks.length}>
          <ul className="x-rows">{checkPage.slice.map((c) => <CheckLine key={c.key} c={c} />)}</ul>
          {checkPage.pager}
        </Section>
      </div>
    </>);
}
