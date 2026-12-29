/**
 * Canonical workspace-relative POSIX path layer (Gemini Neon Phase 1).
 * Ensures Desktop (Windows host), Docker (/projects/<id>), and Monaco share one unambiguous path format.
 */

export function normalizeRelPath(raw: string, projectId?: string): string {
  let clean = (raw || "").trim().replace(/\\/g, "/");
  clean = clean.replace(/^\.\//, "");
  if (projectId) {
    const dockerPrefix = `/projects/${projectId}/`;
    if (clean.startsWith(dockerPrefix)) {
      clean = clean.slice(dockerPrefix.length);
    } else if (clean === `/projects/${projectId}`) {
      return "";
    }
  }
  const genericProjects = clean.match(/^\/projects\/[^/]+\/(.*)$/);
  if (genericProjects) {
    clean = genericProjects[1];
  }
  clean = clean.replace(/^\/+/, "");
  const parts = clean.split("/").filter((seg) => seg.length > 0 && seg !== ".");
  if (parts.some((seg) => seg === "..")) {
    return "";
  }
  return parts.join("/");
}

export function toMonacoLoomUri(workspaceId: string, relPath: string): string {
  const safeWs = (workspaceId || "local").replace(/[^a-zA-Z0-9._-]/g, "_");
  const safeRel = normalizeRelPath(relPath, workspaceId);
  return `loom://${safeWs}/${safeRel}`;
}

export function resolveHostOrContainerPath(
  relPath: string,
  hostRootPath?: string | null,
  containerMountPath?: string | null,
  preferHost = false,
): string {
  const rel = normalizeRelPath(relPath);
  const root = (preferHost ? hostRootPath : containerMountPath) || hostRootPath || containerMountPath || "";
  if (!root) return rel;
  const trimmedRoot = root.replace(/[\\/]+$/, "");
  if (!rel) return trimmedRoot;
  const sep = trimmedRoot.includes("\\") ? "\\" : "/";
  const joinedRel = sep === "\\" ? rel.replace(/\//g, "\\") : rel;
  return `${trimmedRoot}${sep}${joinedRel}`;
}
