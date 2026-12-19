// Report tab: the open incident and its event log (event names only, no coordinates). Closing is reached from here or the handover.
import { PillButton } from '../components/PillButton';
import { Shell } from '../components/Shell';
import { Chip } from '../components/Chip';
import { useT } from '../i18n';
import type { WorkflowState } from '../app/workflow';

export function ReportScreen({ wf, onStart, onResume }: { wf: WorkflowState; onStart: () => void; onResume: () => void }) {
  const t = useT();
  const open = wf.incident !== null && wf.stage !== 'closed';
  return (
    <Shell screen="REPORT" footer={open
      ? <PillButton variant="secondary" data-testid="report-resume" onClick={onResume}>{t('report.resume')}</PillButton>
      : <PillButton variant="ink" data-testid="report-start" onClick={onStart}>{t('report.start')}</PillButton>}>
      <h1 data-testid="report-title">{t('report.title')}</h1>
      {!open && wf.stage !== 'closed' && <p className="gh-muted" data-testid="report-none">{t('report.none')}</p>}
      {wf.incident && (
        <section className="gh-card" data-testid="report-card">
          <span style={{ fontWeight: 600 }}>{t('report.open')} · {wf.incident.id.slice(0, 8)}</span>
          <Chip tone={open ? 'neutral' : 'grey'}>{t('report.step', { stage: t(`stage.${wf.stage === 'way2' || wf.stage === 'nav' ? 'way2' : wf.stage === 'closing' ? 'closing' : wf.stage}`) })}</Chip>
          <span className="gh-small">{t('report.log')}</span>
          <ol className="gh-small" data-testid="report-log" style={{ margin: 0, paddingLeft: 18 }}>
            {wf.record.map((e, i) => <li key={`${i}-${e}`}>{e}</li>)}
          </ol>
        </section>
      )}
    </Shell>
  );
}
