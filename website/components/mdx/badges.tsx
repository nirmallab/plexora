import type { ReactNode } from 'react';

export function Badge({ children, tone }: { children: ReactNode; tone?: 'primary' }) {
  return <span className={tone === 'primary' ? 'px-chip px-chip-primary' : 'px-chip'}>{children}</span>;
}

/** Marks a page or section as applying to one data modality. */
export function ModalityBadge({ modality }: { modality: string }) {
  return <span className="px-chip px-chip-primary">{modality}</span>;
}

/** Marks functionality that comes from a bundled plugin (UI name). */
export function PluginBadge({ name }: { name: string }) {
  return <span className="px-chip">Plugin: {name}</span>;
}

/** Marks an option or command that is used by Plexora itself, not by people. */
export function InternalBadge() {
  return <span className="px-chip">internal</span>;
}

/** Marks a page of the Single-cell analysis section: the notebook runs on
 *  SCIMAP Pro, a separate product, and only in the desktop app. */
export function ScimapBadge() {
  return (
    <span className="not-prose inline-flex flex-wrap gap-2">
      <span className="px-chip px-chip-primary">Runs on SCIMAP Pro</span>
      <span className="px-chip">Desktop app</span>
    </span>
  );
}
