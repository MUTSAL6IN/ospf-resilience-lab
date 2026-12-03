#!/usr/bin/env python3
"""Controlled OSPF lab pilot; ICMP observations, not control-plane convergence.
Run as the normal user after sudo -v. Only Docker commands use sudo -n.
"""
import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import time

LAB = 'clab-ospf-resilience-'
DEST = '198.51.100.10'
CIDR = '198.51.100.0/24'
NODES = ('r1', 'r2', 'r3', 'r4', 'h1', 'h2')
ENDS = (('r2', 'eth2'), ('r4', 'eth1'))
PRIMARY = ('10.0.12.2', 'eth1', 30)
BACKUP = ('10.0.13.2', 'eth2', 50)
FRR_DIGEST = 'sha256:f7d98e4faa24333c1fdb638f72678111de07a7aef90566132655dbadceca86c7'
HOST_DIGEST = 'sha256:7f08c4aff13ff61a35d30e30c5c1ea8396eac6ab4ce19fd02d5a4b3b5d0d09a2'
DOCKER = ['/usr/bin/sudo', '-n', '/usr/bin/docker', '--host', 'unix:///var/run/docker.sock']


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='microseconds')


def docker(*args, timeout=8, allow_unreachable=False):
    p = subprocess.run(DOCKER + list(args), text=True, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=timeout)
    if p.returncode and allow_unreachable and re.search(r'Network is unreachable|No route to host', p.stderr, re.I):
        return p.stdout + p.stderr
    if p.returncode:
        raise RuntimeError(f'Docker command failed ({p.returncode}): {args}\n{p.stdout}\n{p.stderr}')
    return p.stdout


def node(name, *args, timeout=8):
    return docker('exec', LAB + name, *args, timeout=timeout)


def frr(name, command):
    return node(name, 'vtysh', '-c', command)


def route_matches(data, kernel, expected):
    hop, iface, metric = expected
    selected = [r for r in data.get(CIDR, []) if r.get('protocol') == 'ospf'
                and r.get('selected') is True and r.get('installed') is True]
    if len(selected) != 1 or selected[0].get('metric') != metric:
        return False
    active = [n for n in selected[0].get('nexthops', [])
              if n.get('active') is True and n.get('fib') is True]
    return (len(active) == 1 and active[0].get('ip') == hop
            and active[0].get('interfaceName') == iface
            and re.search(r'\bvia\s+' + re.escape(hop) + r'\s+dev\s+' + re.escape(iface) + r'\b', kernel) is not None)


def parse_ping(text, interval):
    replies = {}
    for line in text.splitlines():
        m = re.search(r'^\[(\d+(?:\.\d+)?)\]\s+.*bytes from\s+.*icmp_seq=(\d+)\b', line)
        if m:
            replies.setdefault(int(m[2]), float(m[1]))
    m = re.search(r'(\d+) packets transmitted, (\d+) (?:packets )?received', text)
    sent, received = (int(m[1]), int(m[2])) if m else (None, None)
    ordered = sorted(replies.items())
    gaps = [{'missing_sequences': b-a-1, 'last_reply_seq': a, 'first_reply_after_gap_seq': b,
             'last_reply_epoch_s': ta, 'first_reply_after_gap_epoch_s': tb,
             'reply_to_reply_gap_s': round(tb-ta, 6)}
            for (a, ta), (b, tb) in zip(ordered, ordered[1:]) if b-a > 1]
    rtt = re.search(r'(?:rtt|round-trip) min/avg/max/(?:mdev|stddev)\s*=\s*([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)\s*ms', text)
    return {'packets_transmitted': sent, 'packets_received': received,
            'packets_lost': sent-received if sent is not None else None,
            'packet_loss_percent': round(100*(sent-received)/sent, 4) if sent else None,
            'reply_count_with_timestamp': len(replies),
            'first_reply_seq': ordered[0][0] if ordered else None,
            'last_reply_seq': ordered[-1][0] if ordered else None,
            'first_reply_epoch_s': ordered[0][1] if ordered else None,
            'last_reply_epoch_s': ordered[-1][1] if ordered else None,
            'longest_interior_missing_sequence_run': max((g['missing_sequences'] for g in gaps), default=0),
            'largest_reply_to_reply_gap_seconds': max((g['reply_to_reply_gap_s'] for g in gaps), default=0),
            'largest_interior_gap': max(gaps, key=lambda g: g['missing_sequences']) if gaps else None,
            'interior_gaps': gaps, 'probe_interval_seconds': interval,
            'rtt_ms': dict(zip(('min', 'avg', 'max', 'mdev'), map(float, rtt.groups()))) if rtt else None,
            'interpretation': 'Missing ICMP sequences and reply gaps; zero missing probes is not proof of zero interruption. RTT covers all received probes.'}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--trial', required=True)
    ap.add_argument('--output-dir', type=Path, required=True)
    ap.add_argument('--check-only', action='store_true')
    ap.add_argument('--baseline-seconds', type=int, default=10)
    ap.add_argument('--failure-seconds', type=int, default=30)
    ap.add_argument('--recovery-seconds', type=int, default=35)
    ap.add_argument('--interval', type=float, default=.20)
    a = ap.parse_args()
    if os.geteuid() == 0:
        ap.error('Run Python as the normal user, not with sudo.')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,30}', a.trial):
        ap.error('Invalid trial label.')
    if not math.isfinite(a.interval) or not .2 <= a.interval <= 2:
        ap.error('Invalid probe interval.')
    if not (5 <= a.baseline_seconds <= 60 and 25 <= a.failure_seconds <= 60 and 30 <= a.recovery_seconds <= 60):
        ap.error('Durations must be baseline 5–60, failure 25–60, recovery 30–60 seconds.')
    os.umask(0o077)
    out = a.output_dir.resolve() / a.trial
    out.mkdir(parents=True, exist_ok=False)
    print('EVIDENCE=' + str(out), flush=True)
    start = time.monotonic()
    report = {'trial': a.trial, 'mode': 'check-only' if a.check_only else 'measured',
              'started_utc': stamp(), 'events': [], 'errors': [], 'destination': DEST,
              'lab_name': 'ospf-resilience', 'probe_interval_s': a.interval,
              'durations_s': {'baseline': a.baseline_seconds, 'failure': a.failure_seconds, 'recovery': a.recovery_seconds},
              'measurement_caution': 'Observed ICMP reachability; not exact OSPF convergence.',
              'failure_scope': 'R2 eth2 and R4 eth1 administratively disabled sequentially; not atomic.'}
    process = handle = None
    attempted = False
    restored = None
    count = None
    coverage_end = None
    result = False

    def event(name, **fields):
        e = {'event': name, 'utc': stamp(), 'epoch_s': time.time(),
             'elapsed_monotonic_s': time.monotonic()-start, **fields}
        report['events'].append(e)
        with (out/'events.jsonl').open('a') as f:
            f.write(json.dumps(e)+'\n')
        print(name, fields, flush=True)
        return e

    def observe(expected):
        t = stamp()
        raw = frr('r1', 'show ip route '+CIDR+' json')
        kernel = docker('exec', LAB+'r1', 'ip', '-4', 'route', 'get', DEST, allow_unreachable=True)
        data = json.loads(raw)
        ok = route_matches(data, kernel, expected)
        with (out/'route_observations.jsonl').open('a') as f:
            f.write(json.dumps({'start_utc': t, 'end_utc': stamp(), 'expected': expected,
                                'matched': ok, 'frr': data, 'kernel': kernel})+'\n')
        return ok

    def live():
        if process is not None and process.poll() is not None:
            raise RuntimeError('Ping ended before the planned measurement window finished.')

    def wait_route(expected, deadline):
        while time.monotonic() < deadline:
            live()
            if observe(expected):
                return True
            time.sleep(min(1, max(0, deadline-time.monotonic())))
        return False

    def hold_until(deadline):
        while time.monotonic() < deadline:
            live()
            time.sleep(min(.5, max(0, deadline-time.monotonic())))
        live()

    def snapshot(label):
        with (out/(label+'.txt')).open('w') as f:
            f.write('UTC: '+stamp()+'\n')
            for name in NODES[:4]:
                for command in ('show ip ospf neighbor', 'show ip route ospf'):
                    f.write(f'\n{name} {command}\n'); f.flush()
                    f.write(frr(name, command)); f.flush()
            for name in ('h1', 'h2'):
                f.write('\n'+name+' kernel routes\n'+node(name, 'ip', '-4', 'route', 'show')); f.flush()
            f.write('\nH1 traceroute\n'+node('h1', 'traceroute', '-n', '-I', '-q', '1', '-w', '1', '-m', '8', DEST, timeout=12)); f.flush()

    def verify_link(name, iface, up):
        text = node(name, 'ip', '-o', 'link', 'show', 'dev', iface)
        flags = re.search(r'<([^>]+)>', text)
        if not flags or ('UP' in flags[1].split(',')) != up:
            raise RuntimeError(f'Unexpected administrative state: {name} {iface}: {text}')
        return text.strip()

    def change_link(name, iface, up):
        state = 'up' if up else 'down'
        event('link_command_start', node=name, interface=iface, state=state)
        node(name, 'ip', 'link', 'set', 'dev', iface, state)
        event('link_command_completed', node=name, interface=iface, state=state)
        event('link_state_verified', node=name, interface=iface, state=state, output=verify_link(name, iface, up))

    def interrupt(signum, frame):
        raise KeyboardInterrupt(f'Signal {signum}')
    signal.signal(signal.SIGTERM, interrupt)

    try:
        with (out/'container_identity.txt').open('w') as f:
            for name in NODES:
                raw = docker('inspect', '--type', 'container', LAB+name)
                c = json.loads(raw)[0]
                digest = FRR_DIGEST if name.startswith('r') else HOST_DIGEST
                state = c['State']['Status']; mode = c['HostConfig']['NetworkMode']
                image = c['Image']; tag = c['Config']['Image']
                f.write(f'{name} {state} {mode} {tag} {image}\n'); f.flush()
                if state != 'running' or mode != 'none' or image != digest:
                    raise RuntimeError('Unexpected container identity: '+name)
        for name, iface in ENDS:
            verify_link(name, iface, True)
        if not observe(PRIMARY):
            raise RuntimeError('Baseline selected/installed OSPF route or kernel route does not match.')
        pre = node('h1', 'ping', '-n', '-D', '-O', '-i', str(a.interval), '-c', '5', '-W', '2', DEST, timeout=20)
        (out/'preflight_ping.txt').write_text(pre)
        pre_summary = parse_ping(pre, a.interval)
        report['preflight_probe_summary'] = pre_summary
        if (pre_summary['packets_transmitted'], pre_summary['packets_received'], pre_summary['reply_count_with_timestamp']) != (5,5,5):
            raise RuntimeError('Timestamped baseline ping was not 5/5.')
        snapshot('00_baseline')
        event('preflight_passed')
        if a.check_only:
            result = True
        else:
            # Bounded ping continues through the recovery observation, including a logged tail.
            count = math.ceil((a.baseline_seconds+a.failure_seconds+a.recovery_seconds+20)/a.interval)
            deadline_s = math.ceil(count*a.interval+5)
            report['planned_probe_count'] = count
            report['ping_deadline_seconds'] = deadline_s
            rawfile = out/'ping_raw.txt'
            handle = rawfile.open('w')
            event('ping_launch_requested', count=count)
            process = subprocess.Popen(DOCKER+['exec', LAB+'h1', 'ping', '-n', '-D', '-O', '-i', str(a.interval), '-c', str(count), '-w', str(deadline_s), DEST], stdout=handle, stderr=subprocess.STDOUT)
            event('ping_started')
            wait_first = time.monotonic()+5
            while time.monotonic() < wait_first:
                live()
                if parse_ping(rawfile.read_text(errors='replace'), a.interval)['first_reply_seq'] == 1:
                    break
                time.sleep(.1)
            else:
                raise RuntimeError('First timestamped probe response was not observed.')
            hold_until(time.monotonic()+a.baseline_seconds)
            if not observe(PRIMARY):
                raise RuntimeError('Primary route changed before fault injection.')
            live()
            attempted = True
            try:
                for name, iface in ENDS:
                    change_link(name, iface, False)
                down = time.monotonic()
                event('both_link_ends_disabled')
                ok = wait_route(BACKUP, down+min(20,a.failure_seconds-5))
                event('backup_path_observed', yes=ok)
                if not ok:
                    raise RuntimeError('Backup route not verified before deadline.')
                snapshot('01_during_failure')
                hold_until(down+a.failure_seconds)
                report['failure_hold_actual_s'] = time.monotonic()-down
                if report['failure_hold_actual_s'] > a.failure_seconds+3:
                    raise RuntimeError('Failure hold exceeded planned duration tolerance.')
            finally:
                restored = True
                for name, iface in ENDS:
                    try:
                        change_link(name, iface, True)
                    except BaseException as exc:
                        restored = False
                        report['errors'].append(f'Restore {name} {iface}: {exc!r}')
                event('both_link_ends_restore_attempted', success=restored)
            if not restored:
                raise RuntimeError('Restoration not verified; manual recovery required.')
            recovery = time.monotonic()
            ok = wait_route(PRIMARY, recovery+a.recovery_seconds-5)
            event('primary_path_restored', yes=ok)
            if not ok:
                raise RuntimeError('Primary route not verified before recovery deadline.')
            hold_until(recovery+a.recovery_seconds)
            if not observe(PRIMARY):
                raise RuntimeError('Primary route not present at end of recovery.')
            live()
            coverage_end = time.time()
            event('recovery_window_completed')
            process.wait(timeout=deadline_s+10)
            snapshot('02_after_recovery')
            result = True
    except BaseException as exc:
        report['errors'].append(repr(exc))
        print('ERROR:', repr(exc), flush=True)
    finally:
        if process is not None:
            try:
                # On error allow the bounded in-container ping to finish; do not leave an unbounded probe stream.
                process.wait(timeout=110 if count is None else math.ceil(count*a.interval)+15)
            except BaseException as exc:
                report['errors'].append('Ping wait: '+repr(exc)); result = False
                process.terminate()
                try: process.wait(timeout=5)
                except subprocess.TimeoutExpired: process.kill(); process.wait()
            if handle is not None: handle.close()
            report['ping_process_return_code'] = process.returncode
            s = parse_ping((out/'ping_raw.txt').read_text(errors='replace'), a.interval)
            report['probe_summary'] = s
            if (process.returncode != 0 or s['packets_transmitted'] != count
                or s['reply_count_with_timestamp'] != s['packets_received']
                or s['first_reply_seq'] != 1 or s['last_reply_seq'] != count
                or coverage_end is None or s['last_reply_epoch_s'] is None
                or s['last_reply_epoch_s'] < coverage_end or s['rtt_ms'] is None):
                report['errors'].append('Incomplete or inconsistent ping measurement/coverage.'); result = False
        elif handle is not None:
            handle.close()
        report['restoration_verified'] = restored
        report['fault_attempted'] = attempted
        report['ended_utc'] = stamp()
        report['status'] = 'PASS' if result and not report['errors'] else 'FAIL'
        (out/'events_and_summary.json').write_text(json.dumps(report, indent=2)+'\n')
        print(('CHECK_ONLY' if a.check_only else 'TRIAL')+'='+report['status'], flush=True)
        print('EVIDENCE='+str(out), flush=True)
        if attempted and not restored:
            print('WARNING: verify and restore R2 eth2 and R4 eth1 manually.', flush=True)
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
