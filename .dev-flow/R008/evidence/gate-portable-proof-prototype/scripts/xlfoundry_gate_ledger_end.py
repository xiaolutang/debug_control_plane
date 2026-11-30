"""Experimental strict timing commit_gate successful end transition checker."""
import copy
import datetime
import hashlib
import re

from xlfoundry_gate_ledger_begin import _canonical, _load


def _timestamp(value):
    if type(value) is not str or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z', value): raise ValueError('timestamp')
    try: return datetime.datetime.strptime(value, '%Y-%m-%dT%H:%M:%S.%fZ')
    except ValueError as exc: raise ValueError('timestamp') from exc


def verify_end_phase(before_raw, after_raw, *, task_id, run_id, sequence, end_id):
    if (type(task_id) is not str or not re.fullmatch(r'R[0-9]+(?:-PATCH[0-9]{2})?-(?:BF|BB|FF|FB)[0-9]{3}', task_id) or
        type(run_id) is not str or not run_id or type(sequence) is not int or sequence < 1 or type(end_id) is not str or
        not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{7,127}', end_id)): raise ValueError('identity')
    before, after = _load(before_raw), _load(after_raw)
    def select(ledger):
        matches = [r for r in ledger['runs'] if type(r) is dict and r.get('run_id') == run_id]
        if len(matches) != 1: raise ValueError('run cardinality')
        run = matches[0]
        if run.get('task_id') != task_id or run.get('run_status') != 'in_progress' or type(run.get('records')) is not list: raise ValueError('run state')
        records = [r for r in run['records'] if type(r) is dict and type(r.get('sequence')) is int and r['sequence'] == sequence]
        if len(records) != 1: raise ValueError('record cardinality')
        return run, records[0]
    old_run, old = select(before); new_run, new = select(after)
    start = old.get('start_ts'); start_time = _timestamp(start)
    if old != {'sequence':sequence, 'phase':'commit_gate', 'start_ts':start, 'end_ts':None, 'duration_ms':None,
               'status':'incomplete', 'quality_outcome':None, 'subagent_execution_id':None,
               'retry_of_sequence':None, 'superseded_by_sequence':None}: raise ValueError('prior record')
    end = new.get('end_ts'); end_time = _timestamp(end)
    duration = int((end_time - start_time).total_seconds() * 1000)
    if duration < 0: raise ValueError('duration')
    expected_record = dict(old, end_ts=end, duration_ms=duration, status='succeeded')
    if new != expected_record or type(new.get('sequence')) is not int or type(new.get('duration_ms')) is not int: raise ValueError('end record')
    operations = [o for o in after['operations'] if type(o) is dict and o.get('operation_id') == end_id]
    if len(operations) != 1 or not after['operations'] or after['operations'][-1] is not operations[0]: raise ValueError('operation cardinality')
    if any(type(o) is dict and o.get('operation_id') == end_id for o in before['operations']): raise ValueError('reused operation')
    op = operations[0]
    if set(op) != {'operation_id','task_id','action','payload_sha256','caller_semantic_sha256','result'} or op['task_id'] != task_id or op['action'] != 'end_phase': raise ValueError('operation')
    result = op['result']; expected_data = {'run_id':run_id,'sequence':sequence,'phase':'commit_gate','status':'succeeded','duration_ms':duration}
    if (type(result) is not dict or set(result) != {'result_code','data','warnings'} or result['result_code'] != 'phase_succeeded' or
        result['warnings'] != [] or type(result['data']) is not dict or type(result['data'].get('sequence')) is not int or
        type(result['data'].get('duration_ms')) is not int or result['data'] != expected_data): raise ValueError('result')
    version = before.get('xlfoundry_version')
    if type(version) is not str or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version) or after.get('xlfoundry_version') != version: raise ValueError('version')
    semantic = {'task_id':task_id,'system_version':version,'run_id':run_id,'sequence':sequence,'status':'succeeded','quality_outcome':None,'subagent_execution_id':None}
    digest = lambda value: hashlib.sha256(_canonical(value)).hexdigest()
    if op['payload_sha256'] != digest({'action':'end_phase', 'payload':dict(semantic, end_ts=end)}) or op['caller_semantic_sha256'] != digest({'action':'end-phase', 'payload':semantic}): raise ValueError('operation digest')
    normalized = copy.deepcopy(after); normalized['operations'].pop()
    target, record = select(normalized)
    target['records'][target['records'].index(record)] = copy.deepcopy(old)
    if normalized != before or _canonical(normalized) != before_raw: raise ValueError('other ledger change')
    return True
