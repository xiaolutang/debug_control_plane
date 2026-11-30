"""Experimental static gate source capture, not a complete gate snapshot."""
import hashlib
import json
from pathlib import Path
import re

from xlfoundry_gate_git_provider import _read_stable
from xlfoundry_task_source_resolver import parse_task, resolve_sources


def normalize_evidence(evidence):
    begin = '<!-- XLF_RECOVERY_MANIFEST_V2_BEGIN -->'
    end = '<!-- XLF_RECOVERY_MANIFEST_V2_END -->'
    if 'XLF_RECOVERY_MANIFEST_V1_' in evidence: raise ValueError('legacy manifest')
    if evidence.count(begin) != evidence.count(end) or evidence.count(begin) > 1:
        raise ValueError('manifest markers')
    if evidence.count('XLF_RECOVERY_MANIFEST_') != 2 * evidence.count(begin):
        raise ValueError('malformed manifest marker')
    if evidence.count(begin):
        start, stop = evidence.index(begin), evidence.index(end)
        if stop < start: raise ValueError('manifest marker order')
        if ((start and evidence[start - 1] != '\n') or
                evidence[start + len(begin):start + len(begin) + 1] not in ('\n', '') or
                (stop and evidence[stop - 1] != '\n') or
                evidence[stop + len(end):stop + len(end) + 1] not in ('\n', '')):
            raise ValueError('manifest markers must occupy lines')
        stop += len(end)
        if evidence[stop:stop+1] == '\n': stop += 1
        evidence = evidence[:start] + evidence[stop:]
    evidence = re.sub(r'(?m)^- sha: .+$', '- sha: <COMMIT_SHA>', evidence)
    return re.sub(r'("normalized_sha256"\s*:\s*")[0-9a-f]*(")', r'\1<SELF_HASH>\2', evidence)


def capture_sources(root, rc, task):
    root = Path(root)
    if not root.is_absolute(): raise ValueError('root must be absolute')
    sources = resolve_sources(root, rc, task)

    def read(path):
        absolute = root / path
        data, mode = _read_stable(root, absolute, absolute.lstat())
        if mode not in ('100644', '100755'): raise ValueError('source must be regular')
        return data

    def entry(path, kind, data):
        return {'path': path, 'type': kind, 'state': 'present', 'git_mode': 'none',
                'sha256': hashlib.sha256(data).hexdigest()}

    task_bytes = read(sources['tasks_document'])
    task_data = parse_task(task_bytes.decode('utf-8'), rc, task)
    if task_data['section'] != sources['section']: raise ValueError('task source changed')
    evidence = read(sources['evidence']).decode('utf-8')
    evidence = normalize_evidence(evidence)
    allowlist = json.dumps(sources['allowlist'], ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    entries = [entry(sources['tasks_document'], 'task_block', task_data['section'].encode()),
               entry('.xlfoundry-virtual/' + task + '/implementation-allowlist.json', 'implementation_allowlist', allowlist),
               entry(sources['evidence'], 'normalized_evidence', evidence.encode()),
               entry(sources['ledger'], 'ledger_pre_gate', read(sources['ledger'])),
               entry(sources['gate_script'], 'gate_script', read(sources['gate_script'])),
               entry(sources['system_rule'], 'system_version_rule', read(sources['system_rule']))]
    for path in sources['logs']: entries.append(entry(path, 'formal_test_log', read(path)))
    if sources['contract']: entries.append(entry(sources['contract'], 'contract', read(sources['contract'])))
    if sources['visual']: entries.append(entry(sources['visual'], 'visual_report', read(sources['visual'])))
    return {'sources': sources, 'entries': sorted(entries, key=lambda e: (e['path'].encode(), e['type'].encode()))}
