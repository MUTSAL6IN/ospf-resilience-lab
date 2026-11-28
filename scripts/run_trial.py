#!/usr/bin/env python3
"""Run one measured educational OSPF primary-link outage and recovery trial.

Requires an already deployed containerlab diamond topology. The probe sequence
provides a reachability-based interruption estimate; it is NOT a direct timing
measurement of the OSPF control-plane convergence process.
"""
import argparse
import datetime as dt
import json
import math
import pathlib
import re
import shutil
import subprocess
import sys
import time

LAB = 'clab-ospf-resilience-'
DEST = '198.51.100.10'
CIDR = '198.51.100.0/24'
PRIMARY_HOP = '10.0.12.2'
BACKUP_HOP = '10.0.13.2'
ROOT = pathlib.Path(__file__).resolve().parents[1]


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='microseconds')


def cmd(name, *args, timeout=25, check=True):
    return subprocess.run(['docker','exec',LAB+name,*args], text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout, check=check)


def frr(name, line):
    return cmd(name, 'vtysh','-c',line, check=False).stdout


def route(next_hop=None):
    output = frr('r1',f'show ip route {CIDR}')
    if next_hop is None:
        return output
    return 'via '+next_hop in output


def wait_for_route(next_hop, maximum=90, interval=2):
    deadline = time.monotonic()+maximum
    while time.monotonic()<deadline:
        if route(next_hop):
            return True
        time.sleep(interval)
    return False


def snapshot(outdir, label):
    filename=outdir/(label+'.txt')
    with filename.open('w', encoding='utf-8') as f:
        f.write('Snapshot (UTC): '+stamp()+'\n\n')
        for name in ('r1','r2','r3','r4'):
            f.write('\n==== '+name+' ====\n')
            f.write('\n-- OSPF neighbours --\n'+frr(name,'show ip ospf neighbor'))
            f.write('\n-- FRR IP routes --\n'+frr(name,'show ip route'))
            f.write('\n-- Interfaces --\n'+cmd(name,'ip','-br','link', check=False).stdout)
        f.write('\n==== h1 ====\n')
        f.write(cmd('h1','ip','route',check=False).stdout)
        f.write('\n-- Traceroute h1->h2 --\n')
        f.write(cmd('h1','traceroute','-n','-w','1','-q','1',DEST,
                    timeout=25,check=False).stdout)
    return filename


def parse_ping(text, interval):
    """Conservative probe summary; no inferred OSPF control-plane convergence."""
    replies={}
    for line in text.splitlines():
        m=re.search(r'^\[(\d+(?:\.\d+)?)\].*icmp_seq=(\d+)\b',line)
        if m and ('bytes from' in line):
            t=float(m.group(1)); sequence=int(m.group(2))
            replies[sequence]=t
    summary=re.search(r'(\d+) packets transmitted, (\d+) (?:packets )?received',text)
    sent,received=(int(summary.group(1)),int(summary.group(2))) if summary else (None,None)
    gaps=[]
    ordered=sorted(replies.items())
    for (a,ta),(b,tb) in zip(ordered,ordered[1:]):
        if b-a>1:
            gaps.append({'missing_sequences':b-a-1,
                         'last_reply_seq':a, 'first_reply_after_gap_seq':b,
                         'reply_to_reply_gap_s':round(tb-ta,3)})
    return {
        'packets_transmitted':sent, 'packets_received':received,
        'packets_lost':(sent-received if sent is not None else None),
        'packet_loss_percent':(round(100*(sent-received)/sent,2) if sent else None),
        'reply_count_with_timestamp':len(replies),
        'longest_interior_missing_sequence_run': max((g['missing_sequences'] for g in gaps), default=0),
        'largest_reply_to_reply_gap_seconds': round(max((g['reply_to_reply_gap_s'] for g in gaps),default=0),3),
        'largest_interior_gap':max(gaps,key=lambda g:g['missing_sequences']) if gaps else None,
        'probe_interval_seconds':interval,
        'interpretation':'Reachability-based probe statistics; not exact OSPF convergence timing.'
    }


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--trial',required=True,help='Trial label, e.g. T01')
    ap.add_argument('--baseline-seconds',type=int,default=10)
    ap.add_argument('--failure-seconds',type=int,default=30)
    ap.add_argument('--recovery-seconds',type=int,default=35)
    ap.add_argument('--interval',type=float,default=0.20)
    args=ap.parse_args()
    if not re.fullmatch('[A-Za-z0-9_-]{1,30}',args.trial):
        ap.error('Trial label may contain only letters, digits, underscores, and hyphens.')
    if args.interval<0.2 or args.interval>2:
        ap.error('--interval must be between 0.2 and 2 seconds.')
    if min(args.baseline_seconds,args.failure_seconds,args.recovery_seconds)<5:
        ap.error('All three stage durations must be at least 5 seconds.')
    if not shutil.which('docker'):
        sys.exit('Docker executable not found. Use Linux/WSL with Docker + containerlab.')
    out=ROOT/'results'/args.trial
    if out.exists():
        sys.exit(f'Refusing to overwrite existing trial directory: {out}')
    for name in ('r1','r2','r3','r4','h1','h2'):
        state=subprocess.run(['docker','inspect','-f','{{.State.Running}}',LAB+name],
                             capture_output=True,text=True)
        if state.returncode!=0 or state.stdout.strip()!='true':
            sys.exit(f'Missing or stopped lab container: {LAB+name}')
    print('Waiting for verified primary route via '+PRIMARY_HOP+' ...',flush=True)
    if not wait_for_route(PRIMARY_HOP,maximum=90):
        sys.exit('OSPF primary route not present at R1; aborting without generating trial data.\n'+route())
    # Verify baseline works and that remote destination uses the intended interface.
    probe=cmd('h1','ping','-n','-D','-O','-i',str(args.interval),
              '-c','2','-W','2',DEST,timeout=12,check=False)
    if probe.returncode!=0 or 'icmp_seq=' not in probe.stdout or '64 bytes from' not in probe.stdout:
        sys.exit('Timestamped H1->H2 ping preflight failed; aborting without trial data.\n'+probe.stdout)
    out.mkdir(parents=True)
    events={'trial':args.trial,'started_utc':stamp(),
            'lab_name':'ospf-resilience','destination':DEST,
            'durations_s':{'baseline':args.baseline_seconds,'failure':args.failure_seconds,'recovery':args.recovery_seconds},
            'probe_interval_s':args.interval,'events':[],
            'failure_scope':'hard shutdown of R2 eth2 and R4 eth1 (not atomic)',
            'measurement_caution':'Measured reachability interruption, NOT exact OSPF convergence time.'}
    restored=True
    ping_process=None
    try:
        snapshot(out,'00_baseline')
        total=args.baseline_seconds+args.failure_seconds+args.recovery_seconds+5
        count=math.ceil(total/args.interval)
        ping_file=out/'ping_raw.txt'
        ping_handle=ping_file.open('w',encoding='utf-8')
        # Timestamped iputils ping; -O reports unacknowledged replies, if supported.
        ping_process=subprocess.Popen(['docker','exec','-i',LAB+'h1','ping','-n','-D','-O',
                                       '-i',str(args.interval),'-c',str(count),DEST],
                                      stdout=ping_handle,stderr=subprocess.STDOUT,text=True)
        events['events'].append({'event':'ping_started','utc':stamp()})
        time.sleep(1)
        if ping_process.poll() is not None:
            raise RuntimeError('Probe stream stopped unexpectedly; refusing to disable link.')
        time.sleep(args.baseline_seconds-1)
        events['events'].append({'event':'first_link_end_disabled','utc':stamp()})
        cmd('r2','ip','link','set','dev','eth2','down')
        cmd('r4','ip','link','set','dev','eth1','down')
        events['events'].append({'event':'both_link_ends_disabled','utc':stamp()})
        print('Both ends of primary R2-R4 link are down.',flush=True)
        down_start=time.monotonic()
        backup_seen=wait_for_route(BACKUP_HOP,maximum=min(20,max(5,args.failure_seconds-3)),interval=1)
        events['events'].append({'event':'backup_path_observed','utc':stamp(),
                                  'yes':backup_seen})
        snapshot(out,'01_during_failure')
        time.sleep(max(0,args.failure_seconds-(time.monotonic()-down_start)))
    finally:
        # Always attempt to restore the two lab interfaces, even after an error.
        for node,iface in (('r2','eth2'),('r4','eth1')):
            try: cmd(node,'ip','link','set','dev',iface,'up',timeout=10)
            except Exception as e:
                restored=False
                print('WARNING: could not restore',node,iface,e,file=sys.stderr)
        events['events'].append({'event':'both_link_ends_restore_attempted','utc':stamp(),
                                  'success':restored})
    if restored:
        time.sleep(args.recovery_seconds)
        events['events'].append({'event':'primary_path_restored','utc':stamp(),
                                  'yes':route(PRIMARY_HOP)})
        snapshot(out,'02_after_recovery')
    if ping_process is not None:
        try: ping_process.wait(timeout=25)
        except subprocess.TimeoutExpired:
            ping_process.terminate()
            try: ping_process.wait(timeout=5)
            except subprocess.TimeoutExpired: ping_process.kill()
        ping_handle.close()
        events['ping_process_return_code']=ping_process.returncode
        events['probe_summary']=parse_ping((out/'ping_raw.txt').read_text(errors='replace'),args.interval)
    events['ended_utc']=stamp()
    (out/'events_and_summary.json').write_text(json.dumps(events,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print('Saved: ',out,flush=True)
    print('Routes observed / log status: ',events['events'],flush=True)
    if not restored or not route(PRIMARY_HOP):
        sys.exit('WARNING: preferred route did not return; do not include this trial as successful.')
    observations = {e['event']:e for e in events['events']}
    if not observations.get('backup_path_observed',{}).get('yes'):
        sys.exit('WARNING: backup path was not observed; review the logs before accepting this trial.')
    if not observations.get('primary_path_restored',{}).get('yes'):
        sys.exit('WARNING: preferred path was not observed restored; review the logs.')

if __name__=='__main__':
    main()
