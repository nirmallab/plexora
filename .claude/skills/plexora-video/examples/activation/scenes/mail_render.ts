// The two seat emails, rendered by the platform's own email code (biocognia-platform
// workers/core/src/email.ts htmlOf) with the wording of credentials.ts mailKey(reason
// 'seat'), demo values. build.sh bundles this with the platform's esbuild:
//   esbuild mail_render.ts --bundle --platform=node --format=esm --outfile=<work>/mail_render.mjs
//   node <work>/mail_render.mjs <out dir>      -> mail-plexora.html, mail-scimappro.html (+ .txt),
//                                                 mail-data.js (both, for scenes/mail.html)
// The keys are demo keys (not real); the logo is pointed at a local copy.
import { htmlOf, SIGNATURE } from '../../../../../../../biocognia-platform/workers/core/src/email';
import { writeFileSync } from 'node:fs';

const out = process.argv[2];
const portal = 'https://account.biocognia.com';
const KEYS: [string, string, string][] = [
  ['Plexora', 'plexora', 'BIOC-7Q2M-K4TD-9WXP-3HNA'],
  ['SCIMAP Pro', 'scimappro', 'BIOC-R8VN-2HCF-6JTK-Q5ME'],
];
const data: Record<string, string> = {};
for (const [product, cli, key] of KEYS) {
  const until = '2027-12-23', plan = 'Pro', devices = '2 devices';
  const opener = `Your ${product} seat is ready (${plan}, until ${until}).`;
  const subject = `Your ${product} licence key`;
  const text = `${opener}\n\nYour licence key:\n\n    ${key}\n\nEnter it in ${product} where it asks for a licence, `
    + `or run:\n\n    ${cli} license activate ${key}\n\nOn an HPC cluster, run that once on a login node with `
    + '--cluster; every node and job then shares one registration.\n\n'
    + `It works on up to ${devices} at a time and keeps working when the licence renews. See it again, or replace `
    + `it, at ${portal}/portal. Keep it to yourself: anyone with it can take a place on your seat.` + SIGNATURE;
  const html = htmlOf({ to: 'alex@example.org', subject, text },
    { site: 'https://biocognia.com', portal, support: 'support@biocognia.com' })
    .replace(/https:\/\/biocognia\.com\/static\/(biocognia-email-lockup-[0-9a-f]+\.png)/g, '$1');
  writeFileSync(`${out}/mail-${cli}.html`, html);
  writeFileSync(`${out}/mail-${cli}.txt`, `Subject: ${subject}\n\n${text}\n`);
  data[cli] = html;
}
writeFileSync(`${out}/mail-data.js`, `window.MAIL = ${JSON.stringify(data)};\n`);
