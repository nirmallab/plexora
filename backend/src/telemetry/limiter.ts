/**
 * Rate limits held in this isolate's memory: GET /config, and the
 * documentation site's counts.
 *
 * Both promise to store nothing about who asked, so the counter is not a D1
 * row like the registration quota. Each isolate counts for itself, which makes
 * the limit approximate; it is there to stop one machine from spending the
 * day's request share, not to be exact. The key is a peppered hash bound to
 * the hour, so not even memory holds the address.
 */
import { type Env, type Knob, knob } from '../env';
import { hmacHex } from './tokens';

/** Addresses remembered at once; past it the window starts over. */
const MAX_KEYS = 5000;

const resets: (() => void)[] = [];

/** Test seam. */
export function resetLimits(): void {
  for (const reset of resets) reset();
}

/** A limit of its own: whether this address is still under `per` requests this hour. */
export function addressLimit(per: Knob) {
  let hour = -1;
  let pepper = '';
  const seen = new Map<string, number>();
  resets.push(() => {
    hour = -1;
    seen.clear();
  });
  return async (env: Env, address: string | undefined, now: number): Promise<boolean> => {
    const current = Math.floor(now / 3600);
    if (current !== hour || seen.size >= MAX_KEYS) {
      hour = current;
      seen.clear();
      // Random and forgotten with the window: nothing outside this isolate can recompute a key.
      pepper = crypto.randomUUID();
    }
    const key = await hmacHex(pepper, address ?? 'none');
    const n = (seen.get(key) ?? 0) + 1;
    seen.set(key, n);
    return n <= knob(env, per);
  };
}

export const configAllowed = addressLimit('CONFIG_LIMIT_PER_HOUR');
