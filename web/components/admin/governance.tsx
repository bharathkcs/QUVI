"use client";
/** Console page "Governance": the AI governance views (overview, decisions and approvals, activity log, controls) for
 *  any project, kept here for administrators only so ordinary users are not shown it. */
import { useApp } from "@/lib/app";
import { GovernanceView } from "../views/governance";
import { Card, PageHead } from "./common";

export function GovernanceAdmin() {
  const { projects, project, selectProject } = useApp();
  return (<><PageHead title="Governance" sub="What the AI did, what waits for a person, and every AI result — per project. Only administrators see this.">
      {projects.length > 0 && <label className="admin-pick"><span>Project</span>
        <select value={project?.id ?? ""} onChange={(e) => selectProject(e.target.value)} aria-label="Project">
          {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>}</PageHead>
    {project ? <div className="gov-admin"><GovernanceView key={project.id} admin /></div>
      : <Card><p className="muted">No projects yet. Sign in to the app with this administrator email and create or open a project; it then appears here.</p></Card>}</>);
}
