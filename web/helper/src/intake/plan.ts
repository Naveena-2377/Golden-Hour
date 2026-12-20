// Question plan shared with the server (config/v2/intake_plan.json). Ids, options and tiles come only from that file.
import type { Answers } from 'engine';
import plan from '../../../../config/v2/intake_plan.json';

export interface PlanQuestion { options: string[]; multi?: boolean; text: string; trigger?: string }
export interface IntakePlan {
  version: string; max_questions: number;
  engine_questions: Record<string, PlanQuestion>;
  situation_questions: Record<string, PlanQuestion>;
  logistics: Record<string, PlanQuestion>;
  tiles: Record<string, string>;
}
export const INTAKE_PLAN = plan as unknown as IntakePlan;

/** Engine question id (Q1..Q5 in triage) to the answer field it fills. */
export const ENGINE_KEY_FOR_Q: Record<'Q1' | 'Q2' | 'Q3' | 'Q4' | 'Q5', keyof Answers> = {
  Q1: 'casualties', Q2: 'awake', Q3: 'breathing', Q4: 'signs', Q5: 'canWalk',
};
export const ENGINE_FIELDS: (keyof Answers)[] = ['casualties', 'awake', 'breathing', 'canWalk'];
