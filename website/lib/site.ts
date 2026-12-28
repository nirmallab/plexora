// The one place that knows where the site lives and where it links out to.
// Components and the search client read from here; it links to no code host. The
// site is GitHub Pages with the custom domain plexoraapp.com, so it is served
// from the root; nirmallab.github.io/plexora/ redirects there.
import releaseInfo from '@/generated/release.json';
import versionInfo from '@/generated/version.json';

export const siteName = 'Plexora';
export const tagline = 'A free viewer for multiplexed tissue images: open an image, adjust channels, gate markers, draw regions and make figures, on your laptop, in a notebook or on a cluster.';

/** Next.js basePath: "" on the custom domain, "/plexora" only if the site is
 * ever served as a plain project site again (docs.yml passes it). */
export const basePath = process.env.NEXT_PUBLIC_BASE_PATH ?? '';

export const siteUrl = process.env.NEXT_PUBLIC_SITE_URL ?? 'https://plexoraapp.com';

export const pypiUrl = 'https://pypi.org/project/plexora/';

/** Where the exported search index is fetched from. Must carry basePath:
 * Fumadocs' default reads import.meta.env.BASE_URL, which only Vite sets. */
export const searchApiPath = `${basePath}/api/search`;

/** Version of the Python package these pages were generated from. */
export const version: string = versionInfo.version;
/** Prefix a public/ asset path with basePath (next/image and <img> do not). */
export function asset(path: string): string {
  return `${basePath}${path.startsWith('/') ? path : `/${path}`}`;
}

/** The latest desktop release (scripts/resolve_release.mjs). The home page
 * shows this version, not version.json's: main runs ahead of releases. */
export const release = releaseInfo;

export type Download = {
  key: keyof typeof releaseInfo.assets;
  os: 'macOS' | 'Windows' | 'Linux';
  label: string;
  requirement: string;
  name: string;
  url: string;
  size: number;
  /** The release this installer comes from: the newest one that has it. */
  version: string;
  /** A step-by-step install page. When set, a download button opens it and
   * the page starts the download, so the steps are on screen as it lands. */
  guide?: string;
};

/** Where downloads are counted before the browser goes on to the file (the
 * BioCognia platform's `/download`), e.g. https://account.biocognia.com. Unset,
 * the buttons link to the file itself: set it only once that address answers. */
const countedDownloads = process.env.NEXT_PUBLIC_DOWNLOADS_URL ?? '';

function countedUrl(os: string, file: string): string {
  return countedDownloads ? `${countedDownloads}/download/plexora/${os.toLowerCase()}?channel=website` : file;
}

export const downloads: Download[] = [
  {
    key: 'macos_arm64',
    os: 'macOS',
    label: 'Download .dmg',
    requirement: 'macOS 12 or later, Apple silicon',
    guide: '/docs/getting-started/install-mac',
  },
  {
    key: 'windows_x64',
    os: 'Windows',
    label: 'Download .exe',
    requirement: 'Windows 10 or 11, 64-bit; installs for you only',
    guide: '/docs/getting-started/install-windows',
  },
  { key: 'linux_x64_deb', os: 'Linux', label: 'Download .deb', requirement: 'Ubuntu 22.04, Debian 12 or later, 64-bit' },
].map((d) => {
  const file = releaseInfo.assets[d.key as Download['key']];
  return { ...d, ...file, url: countedUrl(d.os, file.url) } as Download;
});

/** The query that tells an install page to start its download on arrival. */
export const startDownloadParam = 'download';

/** Where a download button goes: its install page (which starts the download)
 * when it has one, otherwise the installer itself. */
export function downloadHref(d: Download): string {
  return d.guide ? `${d.guide}/?${startDownloadParam}=1` : d.url;
}

/** 487551834 -> "488 MB". */
export function formatBytes(bytes: number): string {
  return `${Math.round(bytes / 1e6)} MB`;
}

/** Plexora's demo clip, hosted with BioCognia's site (content-hashed names;
 * the docs workflow checks both still answer). */
export const demoVideo = {
  src: 'https://biocognia.com/static/plexora-3d-8c88a6219f.mp4',
  poster: 'https://biocognia.com/static/plexora-3d-6ba4177447.webp',
  width: 1120,
  height: 700,
};
