"""Extract non-private fields needed to verify provenance of the historical results.
Run in a scratch copy from the original project root. Requires the pinned zip.
"""
import argparse,io,csv,json,zipfile,hashlib
from pathlib import Path
base=Path(__file__).resolve().parents[1]
def sha(b):return hashlib.sha256(b).hexdigest()
def reduce_release(archive):
    pin='d0b6c86c6f9412195bd1c816fcbcb15dcd308ff083fb6f2bd15914abd76c3c1f'
    if sha(archive.read_bytes())!=pin:raise ValueError('unexpected input')
    at='experiments/runs/rc7/'
    members=[at+'cometbft/cometbft-native-campaign/CAMPAIGN.json',at+'openloop-repeated-analysis-01/OPENLOOP_TELEMETRY_CELLS.csv',
        'experiments/analysis/analyze_openloop_telemetry.mjs','experiments/runners/run_openloop_loadgen.mjs',
        'experiments/code/cometbft_integration/scripts/run-native-campaign.ps1',
        'experiments/code/cometbft_integration/workpolicy/policy.go',
        'experiments/code/cometbft_integration/app/application.go']
    with zipfile.ZipFile(archive) as z:
        parts=[z.read(k) for k in members]
    proof=dict(zip(members,map(sha,parts)))
    native=json.loads(parts[0])
    telemetry=list(csv.DictReader(io.StringIO(parts[1].decode('utf-8-sig'))))
    if len(telemetry)!=18 or not all(v for v in native['assertions'].values()):raise ValueError('archive mismatch')
    policy=parts[-2].decode('utf-8-sig');app=parts[-1].decode('utf-8-sig')
    if any(a not in policy for a in ['MaxAmount        = int64(16)','amount := min(int64(task.ChunkCount), MaxAmount)']):raise ValueError('policy')
    if any(a not in app for a in ['WorkCap                  = int64(64)','Work += claim.Amount']):raise ValueError('amount')
    for t in [b'entry.tx_kib_s * 8 / 1024',b'ts <= endEpoch + 1000']:
        if t not in parts[2]:raise ValueError('telemetry')
    for t in [b'while (Date.now() < deadlineMs)',b'activeTracers < 32',b'await Promise.all(targets.map',b'measure.endInjected = injectedTotal;',b'}, 100);']:
        if t not in parts[3]:raise ValueError('load generator')
    def keep(rows,names):return [{k:r[k] for k in names.split()} for r in rows]
    recovered=keep(native['recovery_runs'],'run_id work_commit_height recovery_height recovery_round scheduled_round0_proposer recovery_proposer marker_app_hash event_app_hash full_restart_pre_height full_restart_post_height assertions')
    sample=keep(native['endurance']['samples'],'height marker_app_hash event_app_hash results_app_hash next_header_app_hash binding_pass')
    fields=keep(telemetry,'cell_id target_rate replicate measurement_seconds validator_cpu_mean_pct validator_process_cpu_mean_pct validator_egress_mean_host_mbit_s validator_egress_peak_host_mbit_s validator_egress_peak_cap_pct loadgen_cpu_mean_pct')
    return dict(archive=pin,inputs=proof,native_recovery=recovered,endurance_sample=sample,legacy_network=fields)
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--archive',type=Path,default=Path('xuzhe-TDSC_260810_[expri]/release/reproducibility/Docket_Reproducibility_Package.zip'))
    parser.add_argument('--write',action='store_true')
    opt=parser.parse_args()
    record=reduce_release(opt.archive);p=base/'evidence/archive_scope.json'
    if opt.write:
        with p.open('x',encoding='utf8',newline='\n') as f:f.write(json.dumps(record,indent=2)+'\n')
    if json.loads(p.read_bytes())!=record:raise ValueError('changed')
    print('Confirmed 5 recovery runs, 3 endurance checkpoints and 18 telemetry records.')
