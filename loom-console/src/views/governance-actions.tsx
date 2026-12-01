import { useState } from "react";
import { Download, KeyRound } from "lucide-react";
import { api } from "../core/api-client.ts";
import { pushToast } from "../core/store.ts";
import { Modal } from "../ui/shared.tsx";

interface EvidenceBundle {
  format: string;
  sha256: string;
  record_count: number;
  hmac_sha256: string | null;
  content: string;
}

function download(name: string, text: string, type: string): void {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

export function ExportEvidenceButton() {
  const [busy, setBusy] = useState(false);

  const run = async () => {
    setBusy(true);
    try {
      const bundle = await api.get<EvidenceBundle>("/api/audit/export?format=jsonl");
      download(`audit-evidence.${bundle.format}`, bundle.content, "application/x-ndjson");
      const manifest = { sha256: bundle.sha256, record_count: bundle.record_count, format: bundle.format, hmac_sha256: bundle.hmac_sha256 };
      download("audit-evidence.manifest.json", JSON.stringify(manifest, null, 2), "application/json");
      pushToast(`Exported ${bundle.record_count} audit records`, "good");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Export failed", "bad");
    } finally {
      setBusy(false);
    }
  };

  return (
    <button className="btn" type="button" disabled={busy} onClick={run}>
      <Download size={14} /> Export Evidence Bundle
    </button>
  );
}

export function RotateSecretButton({ credentialId, label, onRotated }: { credentialId: string; label: string; onRotated: () => void }) {
  const [open, setOpen] = useState(false);
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.post(`/api/credentials/${credentialId}/rotate`, { secret });
      pushToast("Secret rotated; running agents keep working", "good");
      setSecret("");
      setOpen(false);
      onRotated();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Rotation failed", "bad");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <button className="btn small" type="button" onClick={() => setOpen(true)}>
        <KeyRound size={14} /> Rotate
      </button>
      {open ? (
        <Modal title={`Rotate secret for ${label}`} onClose={() => setOpen(false)}>
          <form className="form" onSubmit={submit}>
            <label className="field">
              <span>New secret</span>
              <input type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} aria-label="New secret" />
              <small>The credential id and pool bindings stay the same. The old secret is discarded.</small>
            </label>
            <div className="row end">
              <button className="btn ghost" type="button" onClick={() => setOpen(false)}>Cancel</button>
              <button className="btn primary" type="submit" disabled={busy || secret.length < 8}>Rotate secret</button>
            </div>
          </form>
        </Modal>
      ) : null}
    </>
  );
}
