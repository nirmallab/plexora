'use client';

import { usePathname } from 'next/navigation';
import { useEffect } from 'react';
import { arrivedFrom, count } from '@/lib/count';
import { basePath, downloads } from '@/lib/site';

let arrived = false;

/** Counts page views, how a visit began, and the links worth counting. In the
 * root layout, so every page has it once. What is sent: lib/count.ts. */
export function SiteCount() {
  const pathname = usePathname();

  useEffect(() => {
    if (!arrived) {
      arrived = true;
      const from = arrivedFrom(document.referrer, window.location.hostname);
      if (from) count('arrival', from);
    }
    // The address of a page that does not exist can hold anything: only that it happened.
    if (document.querySelector('[data-missing-page]')) count('missing', 'page');
    else count('view', pathname.slice(basePath.length).replace(/\/+$/, '') || '/');
  }, [pathname]);

  useEffect(() => {
    const clicked = (event: MouseEvent) => {
      const link = event.target instanceof Element ? event.target.closest('a[href]') : null;
      if (!(link instanceof HTMLAnchorElement)) return;
      const download = downloads.find((d) => d.url === link.href);
      if (download) count('download', download.os.toLowerCase());
      else if (link.hostname === 'viewer.plexoraapp.com') count('open', 'web-app');
      else if (link.hostname === 'account.biocognia.com') count('open', 'account');
    };
    document.addEventListener('click', clicked);
    return () => document.removeEventListener('click', clicked);
  }, []);

  return null;
}
