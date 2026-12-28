/**
 * Where a person must be asked before more than anonymous counts are sent:
 * the EU and EEA, the United Kingdom and Switzerland.
 *
 * The answer is a hint to the client (`config.consent_required`), taken from
 * Cloudflare's country for the request. An unknown country, and Tor or a VPN
 * that hides it (`XX`, `T1`), is answered as if consent were needed.
 */
const CONSENT_COUNTRIES = new Set([
  // EU
  'AT', 'BE', 'BG', 'HR', 'CY', 'CZ', 'DK', 'EE', 'FI', 'FR', 'DE', 'GR', 'HU', 'IE', 'IT', 'LV', 'LT', 'LU', 'MT',
  'NL', 'PL', 'PT', 'RO', 'SK', 'SI', 'ES', 'SE',
  // EU territory that Cloudflare reports under its own code
  'AX', 'GF', 'GP', 'MQ', 'RE', 'YT', 'MF',
  // EEA
  'IS', 'LI', 'NO',
  // United Kingdom, Switzerland
  'GB', 'CH',
]);

export function consentRequired(country: string | null | undefined): boolean {
  return !country || country === 'XX' || country === 'T1' || CONSENT_COUNTRIES.has(country);
}
