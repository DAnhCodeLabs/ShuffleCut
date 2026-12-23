import type { RationalFrameRate } from "./models";

const KNOWN_RATES: readonly [number, RationalFrameRate][] = [
  [23.976, { numerator: 24_000, denominator: 1_001 }],
  [29.97, { numerator: 30_000, denominator: 1_001 }],
  [47.952, { numerator: 48_000, denominator: 1_001 }],
  [59.94, { numerator: 60_000, denominator: 1_001 }],
  [119.88, { numerator: 120_000, denominator: 1_001 }]
];

function gcd(a: number, b: number): number {
  let left = Math.abs(a);
  let right = Math.abs(b);
  while (right !== 0) {
    const next = left % right;
    left = right;
    right = next;
  }
  return left || 1;
}

export function rationalizeFrameRate(value: number): RationalFrameRate {
  if (!Number.isFinite(value) || value <= 0) {
    throw new Error(`FPS không hợp lệ: ${String(value)}`);
  }
  for (const [nominal, rate] of KNOWN_RATES) {
    if (Math.abs(value - nominal) < 0.002) return rate;
  }
  const scaled = Math.round(value * 1_000_000);
  const divisor = gcd(scaled, 1_000_000);
  return { numerator: scaled / divisor, denominator: 1_000_000 / divisor };
}

export function frameRateValue(rate: RationalFrameRate): number {
  return rate.numerator / rate.denominator;
}

export function framesForSeconds(seconds: number, rate: RationalFrameRate): number {
  if (!Number.isFinite(seconds) || seconds < 0) throw new Error("Số giây không hợp lệ.");
  return Math.floor((seconds * rate.numerator) / rate.denominator + 0.5);
}

export function secondsForFrames(frames: number, rate: RationalFrameRate): number {
  return (frames * rate.denominator) / rate.numerator;
}

export function roundTicksToFrames(ticks: string, ticksPerFrame: number): number {
  if (!/^\d+$/.test(ticks) || !Number.isSafeInteger(ticksPerFrame) || ticksPerFrame <= 0) {
    throw new Error("Metadata tick/frame không hợp lệ.");
  }
  const total = BigInt(ticks);
  const divisor = BigInt(ticksPerFrame);
  const frames = (total + divisor / 2n) / divisor;
  const result = Number(frames);
  if (!Number.isSafeInteger(result)) throw new Error("Thời lượng clip vượt giới hạn hỗ trợ.");
  return result;
}
