# OSPF Resilience Lab

**COIT-473 | Network Analysis and Design Simulation | Assignment 3**

A supplementary, controlled network-emulation study of OSPF route selection and resilience during an administrative link outage. It supports the literature review; it is not a substitute for published research or evidence from production networks.

## Study design

![Diamond topology](analysis/06_topology.png)

Four FRRouting routers run OSPFv2 in area 0; two Linux hosts generate and receive ICMP probes. Inter-router links are point-to-point; the host-facing router interfaces are passive. Hello/dead intervals are 10/40 s. Link costs are symmetric: R1–R2 = 10, R2–R4 = 10, R1–R3 = 30, R3–R4 = 10. The destination LAN interface has cost 10.

| Phase | H1 to H2 forwarding path | R1 OSPF metric to destination LAN |
|---|---|---:|
| Baseline | H1–R1–R2–R4–H2 | 30 |
| R2–R4 administratively disabled | H1–R1–R3–R4–H2 | 50 |
| Restoration | H1–R1–R2–R4–H2 | 30 |

H1: `192.0.2.10/24`, gateway `192.0.2.1`; H2: `198.51.100.10/24`, gateway `198.51.100.1`. The addresses are documentation prefixes used inside the isolated lab.

## Measured results

Five formal trials (T01–T05, 3 December 2026) followed a separate pilot (PILOT01, 29 November 2026). Each formal trial used a nominal 10 s baseline, 30 s outage hold, 35 s recovery window, and 20 s additional probe budget; 475 ICMP probes at a configured interval of 0.20 s. The R2 eth2 and R4 eth1 endpoints were disabled and enabled sequentially, not atomically. Each trial passed the recorded route, restoration and measurement checks. Full OSPF adjacencies were checked before and after each formal trial.

| Formal trial | Sent | Received | Loss | Mean ping RTT (ms) | Backup observation (ms) | Primary restoration observation (s) |
|---|---:|---:|---:|---:|---:|---:|
| T01 | 475 | 475 | 0% | 0.123 | 125.902 | 11.247 |
| T02 | 475 | 475 | 0% | 0.168 | 194.546 | 10.760 |
| T03 | 475 | 475 | 0% | 0.177 | 190.537 | 6.267 |
| T04 | 475 | 475 | 0% | 0.175 | 179.429 | 11.132 |
| T05 | 475 | 475 | 0% | 0.174 | 187.247 | 11.155 |
| Total / mean | 2,375 | 2,375 | 0% | 0.1634 | 175.532 | 10.112 |

The last three columns in the final row are means across trials. Sample standard deviations are 0.022832 ms for mean ping RTT, 28.294 ms for backup observation delay and 2.157 s for primary restoration observation delay. Pilot and preflight probes are excluded. All 15 formal traceroutes confirm the expected primary/alternate/primary paths. See the [analysis notes](analysis/README.md), [trial metrics](analysis/trial_metrics.csv), [descriptive statistics](analysis/formal_statistics.csv) and [individual reply records](analysis/probe_replies.csv).

![Backup-route observation delay](analysis/01_backup_observation.png)

![Primary-route restoration observation delay](analysis/02_primary_restoration.png)

Additional figures: [mean RTT](analysis/03_mean_rtt.png), [maximum consecutive reply spacing](analysis/04_reply_spacing.png), [T01 RTT timeline](analysis/05_T01_rtt_timeline.png).

## Interpretation and limitations

- Backup observation delay is measured from verification that both link ends are disabled to the first successful backup-route observation. Restoration observation delay is measured from the successful administrative restoration event to observation of the primary route. These are host-side monotonic-clock differences including command and polling delays, not direct OSPF control-plane convergence times. The first endpoint is disabled before the backup timing reference.
- Zero observed loss is not proof of uninterrupted reachability. The maximum observed consecutive reply spacing across formal trials was 1.382421 s (T04, during baseline), despite the configured 0.20 s probe interval. Sender timestamps were not captured; the cause and exact outage duration cannot be established from these logs.
- RTT is a round-trip measure covering all phases and the measurement tail. The mean of rounded per-trial ping summaries (0.1634 ms) differs from the mean of displayed raw per-reply RTT values (0.164003 ms).
- Five repetitions of one administrative link-failure scenario on a single emulated topology are descriptive; they do not establish production-network performance, silent-failure detection time, or statistical independence across network deployments.

## Repository guide

| Location | Purpose |
|---|---|
| [`ospf-resilience.runtime.clab.yml`](ospf-resilience.runtime.clab.yml) | Validated isolated runtime topology: network mode `none`, management bridge skipped when unused |
| [`configs/`](configs/) | Router configurations |
| [`scripts/run_trial_v2.py`](scripts/run_trial_v2.py) | Runner used for pilot and formal measurements; validates selected/installed OSPF route and kernel next hop |
| [`evidence/raw/`](evidence/raw/) | Original trial logs, pilot, CHECK03, topology, runner and batch log |
| [`evidence/archives/`](evidence/archives/) | Original exported archives and SHA-256 manifest |
| [`analysis/`](analysis/) | Derived CSV files, figures and analysis notes |
| `ospf-resilience.clab.yml`, `scripts/run_trial.py`, `scripts/aggregate.py`, `results/`, `STATIC_QA_REPORT.json` | Historical initial implementation and static QA; not the source of the reported formal measurements |

The initial runner and aggregation script are retained for development provenance. Use the v2 runner for any new measured trial; the initial `results/all_trials.csv` is not the formal dataset. Runtime source version: `a8a1070204dd393d8102c4717db14235b436fdf5`; evidence import: `a648e78`.

## Verify archived evidence (no Docker or elevated privileges needed)

From the repository root:

```bash
(cd evidence/archives && sha256sum -c SHA256SUMS)
(cd evidence/raw && sha256sum --strict -c SHA256SUMS)
cmp evidence/raw/ospf-resilience.clab.yml ospf-resilience.runtime.clab.yml
cmp evidence/raw/run_trial_v2.py scripts/run_trial_v2.py
for r in r1 r2 r3 r4; do cmp "evidence/raw/configs/$r.conf" "configs/$r.conf"; done
```

Original evidence archive SHA-256: `c446996d7adb56012f5861a1d12c2ff60b82d8534b4c1f325d76e7a5f40450ca`.

Recompute the headline statistics directly from the archived formal trial summaries and timestamped replies (Python standard library only):

```bash
python3 - <<'PY'
import json, re, statistics as st
from pathlib import Path
sent = received = 0
backup, restore, rtt, raw_rtt, spacing = [], [], [], [], []
for i in range(1, 6):
    p = Path('evidence/raw') / f'T{i:02d}'
    d = json.loads((p / 'events_and_summary.json').read_text())
    assert d['status'] == 'PASS' and not d['errors']
    assert d['fault_attempted'] and d['restoration_verified']
    e = {x['event']: x for x in d['events']}
    t = lambda k: e[k]['elapsed_monotonic_s']
    assert e['backup_path_observed']['yes'] and e['primary_path_restored']['yes']
    b = 1000 * (t('backup_path_observed') - t('both_link_ends_disabled'))
    r = t('primary_path_restored') - t('both_link_ends_restore_attempted')
    s = d['probe_summary']
    rows = re.findall(r'^\[(\d+(?:\.\d+)?)\].*bytes from .*icmp_seq=(\d+).*time=([\d.]+) ms',
                      (p / 'ping_raw.txt').read_text(), re.M)
    assert [int(x[1]) for x in rows] == list(range(1, 476))
    assert (s['packets_transmitted'], s['packets_received']) == (475, len(rows))
    sent += s['packets_transmitted']; received += s['packets_received']
    backup.append(b); restore.append(r); rtt.append(s['rtt_ms']['avg'])
    raw_rtt.extend(float(x[2]) for x in rows)
    ts = [float(x[0]) for x in rows]
    spacing.append(max(y-x for x,y in zip(ts, ts[1:])))
    print(f'{p.name}: backup={b:.3f} ms, restore={r:.3f} s, RTT={rtt[-1]:.3f} ms')
print(f'Sent={sent}; received={received}; loss={(sent-received)/sent:.2%}')
for name, values in [('Backup ms', backup), ('Restoration s', restore), ('Mean RTT ms', rtt)]:
    print(f'{name}: mean={st.mean(values):.6f}, sample SD={st.stdev(values):.6f}')
print(f'Raw displayed RTT mean={st.mean(raw_rtt):.6f} ms')
print(f'Max consecutive reply spacing={max(spacing):.6f} s')
PY
```

This recomputes the key numerical results. The archived CSVs and figures are supplied for inspection; a separate full figure-generation program is not included.

## Reproduce the experiment (dedicated Linux/WSL lab)

Recorded environment: Ubuntu 24.04 under WSL2, Linux kernel `6.18.58.1-microsoft-standard-WSL2`, Docker Engine 29.10.1, Containerlab 0.83.0, Python 3.12.3, FRRouting 10.7.1_git. Image platform: linux/amd64. The runner expects `/usr/bin/docker`, `/usr/bin/sudo` and the local Docker socket. Run Python as the ordinary user, not root; it invokes Docker through `sudo -n` after `sudo -v`. No permanent privilege changes are required.

The deployed container image identifiers recorded in `container_identity.txt` and enforced by the runner are:

- `quay.io/frrouting/frr:containerlab-10.7.1`: `sha256:f7d98e4faa24333c1fdb638f72678111de07a7aef90566132655dbadceca86c7`
- `nicolaka/netshoot:v0.14`: `sha256:7f08c4aff13ff61a35d30e30c5c1ea8396eac6ab4ce19fd02d5a4b3b5d0d09a2`

Release tags alone are not immutable. Verify these identifiers; a different Docker image store may expose different identifiers for the platform image versus its index. Do not bypass the check without documenting the difference.

Use a dedicated environment with Docker running, the required kernel support available, and no existing lab named `ospf-resilience`. Containerlab creates network namespaces, veth links and local lab artifacts and may add SSH configuration. Do not run against production routers. On the recorded WSL environment `ip6_tables` had to be loaded with `sudo modprobe ip6_tables` before deployment. If this is not supported on another host, resolve the prerequisite before continuing.

```bash
sudo -v
sudo containerlab deploy --runtime docker --topo ospf-resilience.runtime.clab.yml --skip-labdir-acl
```

Allow OSPF adjacencies to form. Inspect all routers with the following command; require exactly the two expected Full neighbors per router (R1/R4: 2.2.2.2 and 3.3.3.3; R2/R3: 1.1.1.1 and 4.4.4.4). Inspect H1 traceroute and verify the primary path before running any fault.

```bash
for r in r1 r2 r3 r4; do
    sudo docker exec "clab-ospf-resilience-$r" vtysh -c 'show ip ospf neighbor'
done
sudo docker exec clab-ospf-resilience-h1 traceroute -n -I -q 1 -w 2 -m 8 198.51.100.10
OUT=$(mktemp -d "$HOME/ospf-reproduction.XXXXXXXX")
sudo -v && python3 scripts/run_trial_v2.py --trial CHECK --output-dir "$OUT" --check-only
```

Require `CHECK_ONLY=PASS`. To run one fresh trial, use the same terminal and output directory:

```bash
sudo -v && python3 scripts/run_trial_v2.py \
  --trial T01 --output-dir "$OUT" \
  --baseline-seconds 10 --failure-seconds 30 --recovery-seconds 35 --interval 0.20
```

Require `TRIAL=PASS` and recheck all Full adjacencies and the primary path before each subsequent trial (T02–T05). Keep new outputs outside the repository and never overwrite archived evidence. The runner attempts to restore both interfaces on errors; if restoration fails or execution is forcibly interrupted, verify both interfaces and the routing state before proceeding. It cannot guarantee restoration after power loss or an uncatchable process termination. A fresh run is expected to reproduce the scenario, not identical timings.

When finished, to remove only the dedicated lab, use `sudo containerlab destroy --runtime docker --topo ospf-resilience.runtime.clab.yml --keep-mgmt-net --cleanup`. This removes lab runtime containers and temporary artifacts, not the separate result directory. Do not use this command if other work relies on this named lab.

## Technical references

- J. Moy, [RFC 2328: OSPF Version 2](https://www.rfc-editor.org/rfc/rfc2328).
- [FRRouting documentation](https://docs.frrouting.org/).
- [Containerlab documentation](https://containerlab.dev/).

These are technical references for the lab; the accompanying assignment literature review provides its own scholarly references.
