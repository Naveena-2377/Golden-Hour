import { SelectionInputError } from './errors';

export type JsonObject = Record<string, unknown>;

/** Return true for JSON objects, excluding arrays and null. */
export function isObject(value: unknown): value is JsonObject {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/** Validate a finite, non-negative numeric value. */
export function requireFiniteNonNegative(value: unknown, name: string): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) {
    throw new SelectionInputError(`${name} must be a finite non-negative number`);
  }
  return value;
}
