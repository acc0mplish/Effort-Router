'use strict';

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) { node.className = className; }
  if (text !== undefined) { node.textContent = String(text); }
  return node;
}

function summary(label, value) {
  const item = el('div', 'harness-stat');
  item.appendChild(el('span', 'harness-stat-label', label));
  item.appendChild(el('strong', 'harness-stat-value', value));
  return item;
}

const time = new Intl.DateTimeFormat('ko-KR', {month:'short', day:'numeric',
  hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23'});
const clock = value => value && Number.isFinite(Date.parse(value)) ? time.format(new Date(value)) : '미확인';
const money = value => Number.isFinite(value) ? '$' + value.toFixed(4) : '미집계';
const labels = {
  worktree_stalled: '변경 없음', repeated_test_failure: '테스트 반복 실패',
  scope_violation: '범위 이탈', missed_or_stale_worker_report: '보고 지연',
  missing_registrations: '등록 누락', heartbeat_overdue: '보고 지연',
  wrapper_lost: '감독 연결 끊김', missing_reports: '보고 누락',
  reviewed: '검토', resolved: '해결', continue: '계속', hold: '보류', stop: '중지',
  active: '실행 중', completed: '실행 종료', timed_out: '시간 초과', failed: '실패',
};
const label = code => labels[code] || code;

function workerRow(w) {
  const row = el('details', 'worker-run');
  row.dataset.run = w.task + '/' + w.id;
  const head = el('summary', 'worker-grid');
  const attention = w.alerts.length || w.issues.length;
  const name = el('span', 'worker-name');
  name.append(el('strong', null, w.role), el('small', 'muted', w.task));
  const status = el('span', 'worker-status');
  status.appendChild(el('span', 'badge ' + (attention ? 'badge-cream' :
    w.status === 'active' ? 'badge-blue' : 'badge-green'),
    attention ? '확인 필요' : label(w.status)));
  if (attention) {
    status.appendChild(el('small', 'worker-warning', w.alerts.length ?
      label(w.alerts[0].flags[0]) + ' · ' + w.alerts.length : label(w.issues[0])));
  }
  const report = el('span', 'tnum');
  report.append(el('span', null, clock(w.last_report)),
    el('small', 'muted', Math.floor(w.duration_s / 60) + '분 ' + w.duration_s % 60 + '초 · 보고 ' + w.reports + '회'));
  const tests = el('span', 'tnum');
  tests.append(el('span', w.failed ? 'worker-warning' : null,
    w.passed || w.failed ? '통과 ' + w.passed + ' · 실패 ' + w.failed : '기록 없음'),
    el('small', 'muted', '연속 실패 ' + (w.repeated ?? 0) + '회'));
  const use = el('span','tnum');
  use.append(el('span',null, w.tokens == null ? '미집계' : w.tokens.toLocaleString('ko-KR')),
    el('small','muted',money(w.cost_usd)));
  const files = el('span','tnum');
  files.append(el('span',null, w.paths.length + '개 파일'),
    el('small','muted', w.progress ? '변경 감지' : '변경 미감지'));
  head.append(name, status, report, files, tests, use);
  const body = el('div','worker-details');
  body.append(el('code', null, w.id), el('p', null, '변경 파일 · ' + (w.paths.join(', ') || '없음')));
  for (const a of w.alerts) {
    body.appendChild(el('p','worker-warning', '미확인 · ' + a.flags.map(label).join(', ') + ' · ' + a.id));
  }
  body.appendChild(el('strong', null, '지휘 판단 이력'));
  if (!w.decisions.length) { body.appendChild(el('span','muted',' · 기록 없음')); }
  for (const a of w.decisions) {
    body.appendChild(el('p', null, [clock(a.timestamp_utc), label(a.decision), a.reason, a.event_id].join(' · ')));
  }
  row.append(head, body);
  return row;
}

export function renderHarnessStats(data) {
  const section = el('section', 'harness-stats');
  section.setAttribute('aria-label', '로컬 하네스 통계');
  const header = el('div', 'harness-stats-head');
  header.append(el('strong', null, '작업자 감독'), el('span', 'muted',
    data && data.generated_at ? clock(data.generated_at) + ' 기준' : '읽기 전용'));
  section.appendChild(header);
  if (!data || data.unavailable) {
    section.appendChild(el('p', 'muted', data ? '감독 기록을 불러오지 못했습니다.' : '감독 기록을 불러오는 중…'));
    return section;
  }
  const workers = data.workers || [];
  const totals = el('div', 'harness-stats-row');
  totals.append(summary('과업', data.tasks), summary('작업자 실행', workers.length),
    summary('실행 중', workers.filter(w => w.status === 'active').length),
    summary('미확인 경고', workers.reduce((n,w) => n + w.alerts.length, 0)),
    summary('실패 이벤트', Object.values(data.failures || {}).reduce((n,v) => n + v, 0)),
    summary('비용', money(data.cost_usd)));
  totals.title = data.cost_status || 'unknown';
  section.appendChild(totals);
  for (const issue of data.worker_issues || []) {
    section.appendChild(el('p','worker-warning',issue.task + ' · ' + label(issue.issue)));
  }
  if (workers.length) {
    const grid = el('div','worker-list');
    const columns = el('div','worker-grid worker-columns');
    for (const title of ['역할 / 과업', '상태', '마지막 보고 / 경과', '변경', '테스트', '토큰 / 비용']) {
      columns.appendChild(el('span',null,title));
    }
    grid.appendChild(columns);
    for (const w of workers) { grid.appendChild(workerRow(w)); }
    section.appendChild(grid);
  } else {
    section.appendChild(el('p', 'muted', '등록된 작업자가 없습니다.'));
  }
  const tiers = Object.entries(data.tiers || {}).map(([k,v]) => k + ' ' + v).join(' · ');
  const statuses = Object.entries(data.statuses || {}).map(([k,v]) => k + ' ' + v).join(' · ');
  section.appendChild(el('p', 'harness-stats-detail', [tiers, statuses].filter(Boolean).join('  /  ')));
  return section;
}
