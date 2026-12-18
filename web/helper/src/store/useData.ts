// OWNER: M4. Temporary: bundled pack + exceptions. M4-07 (pack-store PR) replaces the body with the verified, cached loader.
import type { ExceptionsFile, Pack, ApiException } from 'engine';
import pack from '../../public/packs/corridor-x.json';
import exceptionsFile from '../../public/exceptions.json';

export interface Data { pack: Pack; exceptions: ApiException[] }
export function useData(): Data {
  return { pack: pack as unknown as Pack, exceptions: (exceptionsFile as ExceptionsFile).exceptions };
}
