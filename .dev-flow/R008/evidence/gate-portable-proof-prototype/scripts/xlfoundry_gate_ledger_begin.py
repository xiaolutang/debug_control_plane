"""Experimental strict comparison of one timing begin-phase transition."""
import copy
import datetime
import hashlib
import json
import re


def _load(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result: raise ValueError('duplicate key')
            result[key] = value
        return result
    try:
        value = json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('constant')))
    except (ValueError, UnicodeError, TypeError) as exc: raise ValueError('invalid ledger') from exc
    if type(value) is not dict or type(value.get('runs')) is not list or type(value.get('operations')) is not list: raise ValueError('ledger schema')
    if type(raw) is not bytes or _canonical(value) != raw: raise ValueError('noncanonical ledger')
    return value


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode()


def verify_begin_phase(before_raw, after_raw, *, task_id, run_id, sequence, begin_id):
    """Accept only a unique, non-retry commit_gate begin appended to baseline."""
    if (type(task_id) is not str or not re.fullmatch(r'R[0-9]+(?:-PATCH[0-9]{2})?-(?:BF|BB|FF|FB)[0-9]{3}', task_id) or
        type(run_id) is not str or not run_id or type(sequence) is not int or sequence < 1 or
        type(begin_id) is not str or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{7,127}', begin_id)): raise ValueError('identity')
    before, after = _load(before_raw), _load(after_raw)
    runs = [r for r in after['runs'] if type(r) is dict and r.get('run_id') == run_id]
    if len(runs) != 1: raise ValueError('run cardinality')
    run = runs[0]
    if run.get('task_id') != task_id or run.get('run_status') != 'in_progress' or type(run.get('records')) is not list: raise ValueError('run state')
    records = [r for r in run['records'] if type(r) is dict and r.get('sequence') == sequence]
    if len(records) != 1 or not run['records'] or run['records'][-1] is not records[0]: raise ValueError('record cardinality')
    record = records[0]
    start = record.get('start_ts')
    expected_record = {'sequence':sequence, 'phase':'commit_gate', 'start_ts':start, 'end_ts':None, 'duration_ms':None,
                       'status':'incomplete', 'quality_outcome':None, 'subagent_execution_id':None,
                       'retry_of_sequence':None, 'superseded_by_sequence':None}
    if record != expected_record or type(record['sequence']) is not int or type(start) is not str or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z', start): raise ValueError('record')
    try:
        datetime.datetime.strptime(start, '%Y-%m-%dT%H:%M:%S.%fZ')
    except ValueError as exc: raise ValueError('timestamp') from exc
    operations = [o for o in after['operations'] if type(o) is dict and o.get('operation_id') == begin_id]
    if len(operations) != 1 or after['operations'][-1] is not operations[0]: raise ValueError('operation cardinality')
    operation = operations[0]
    if set(operation) != {'operation_id','task_id','action','payload_sha256','caller_semantic_sha256','result'}: raise ValueError('operation schema')
    if (operation.get('task_id') != task_id or operation.get('action') != 'begin_phase' or
        type(operation.get('payload_sha256')) is not str or not re.fullmatch('[0-9a-f]{64}', operation['payload_sha256']) or
        ('caller_semantic_sha256' in operation and (type(operation['caller_semantic_sha256']) is not str or not re.fullmatch('[0-9a-f]{64}', operation['caller_semantic_sha256'])))):
        raise ValueError('operation identity')
    result = operation['result']
    if (type(result) is not dict or set(result) != {'result_code','data','warnings'} or result['result_code'] != 'phase_started' or
        result['warnings'] != [] or type(result['data']) is not dict or type(result['data'].get('sequence')) is not int or result['data'] != {'run_id':run_id, 'sequence':sequence, 'phase':'commit_gate', 'start_ts':start}): raise ValueError('operation result')
    version = before.get('xlfoundry_version')
    if type(version) is not str or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version) or after.get('xlfoundry_version') != version: raise ValueError('version')
    semantic = {'task_id':task_id, 'system_version':version, 'run_id':run_id, 'phase':'commit_gate', 'retry_of_sequence':None}
    payload = dict(semantic, start_ts=start)
    digest = lambda value: hashlib.sha256(_canonical(value)).hexdigest()
    if operation['payload_sha256'] != digest({'action':'begin_phase', 'payload':payload}): raise ValueError('payload digest')
    if operation['caller_semantic_sha256'] != digest({'action':'begin-phase', 'payload':semantic}): raise ValueError('semantic digest')
    normalized = copy.deepcopy(after)
    target = next(r for r in normalized['runs'] if r['run_id'] == run_id)
    target['records'].pop(); normalized['operations'].pop()
    if normalized != before: raise ValueError('unrelated ledger change')
    if _canonical(normalized) != before_raw: raise ValueError('baseline bytes changed')
    if any(type(o) is dict and o.get('operation_id') == begin_id for o in before['operations']): raise ValueError('reused operation')
    previous = target['records']
    if any(type(r) is not dict or type(r.get('sequence')) is not int or r.get('status') == 'incomplete' for r in previous): raise ValueError('prior records')
    if sequence != max((r['sequence'] for r in previous), default=0) + 1: raise ValueError('sequence')
    return True
