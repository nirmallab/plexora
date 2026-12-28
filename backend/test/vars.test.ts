/** The free plan refuses a deploy with more than 64 variables, secrets included. */
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const toml = readFileSync(new URL('../wrangler.toml', import.meta.url), 'utf8');

describe('wrangler.toml', () => {
  it('leaves room under the 64 variables of the free plan for every secret', () => {
    const [vars, rest] = toml.split('\n[vars]\n')[1]!.split('# Secrets, set with');
    const count = vars!.match(/^[A-Z][A-Z0-9_]* = /gm)!.length;
    const secrets = rest!.match(/^# {3}[A-Z][A-Z0-9_]*/gm)!.length;
    expect(secrets).toBeGreaterThanOrEqual(6);
    expect(count + secrets).toBeLessThanOrEqual(64);
  });
});
