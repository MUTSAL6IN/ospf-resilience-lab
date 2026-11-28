# COIT-473 Assignment 3 — OSPF Link-Failure Lab (Supplementary Experiment)

**Status: Designed and statically checked. NOT EXECUTED on a real container runtime in the creation environment.**

## Scientific objective

Study route selection and reachability interruption when a **single primary physical link** fails within a four-router **OSPF area 0** testbed. A separately documented literature review remains the primary academic deliverable. This lab is only supplementary evidence and must not be presented as a replication of a published testbed.

## Prerequisites

- Ubuntu Linux machine/VM, or WSL2 Linux on Windows, with hardware virtualization enabled.
- Docker daemon and Containerlab **0.80 or newer**, as required for native `frr` kind.
- Online access to pull images `quay.io/frrouting/frr:containerlab-10.7.1` and `nicolaka/netshoot:v0.14`.
- Root or equivalent privileges to deploy network links. Work only in an isolated lab environment.
- Practical suggestion: at least 4 GB free RAM and enough disk space for containers.

Official docs:
- https://containerlab.dev/install/
- https://containerlab.dev/windows/
- https://containerlab.dev/manual/kinds/frr/
- https://containerlab.dev/lab-examples/frr01/
- https://docs.frrouting.org/en/latest/ospfd.html

The official installation guide gives a quick setup command for a test VM:

```sh
curl -sL https://containerlab.dev/setup | sudo -E bash -s "all"
```

Review the script and origin before running privileged downloaded installer code. Alternatively use the official package-manager instructions. If Windows, prepare Linux under WSL2 first; **do not run these Linux commands directly in PowerShell**.

## Topology and routing policy

```text
  H1 192.0.2.10/24                        H2 198.51.100.10/24
        |                                           |
       R1 ---- cost 10 ---- R2 ---- cost 10 ---- R4
        \                                           /
         \---- cost 30 --- R3 ---- cost 10 --------/
```

Every router participates in OSPF area 0. Host access ports are passive; only the four router-to-router point-to-point connections form adjacencies.

- Preferred path from H1 to H2 under steady state: **R1 -> R2 -> R4**, transit link cost sum **20**.
- Backup path after disabling R2-R4: **R1 -> R3 -> R4**, transit link cost sum **40**.
- Source and destination host-subnet interface costs are NOT included in the illustrative 20/40 comparisons. FRR routing table metrics for H2's prefix may therefore differ by the cost of R4's host-facing interface.
- These are configured **OSPF costs**, not measured milliseconds, throughput or monetary charges.
- Host routes exist on the endpoint containers; data-plane connectivity is tested separately.
- Reserved IPv4 documentation ranges `192.0.2.0/24` and `198.51.100.0/24` are deliberately used for private lab examples.

### Address assignments

| Link | Address 1 | Address 2 |
|---|---|---|
| R1-eth1 ↔ R2-eth1 | 10.0.12.1/30 | 10.0.12.2/30 |
| R2-eth2 ↔ R4-eth1 | 10.0.24.1/30 | 10.0.24.2/30 |
| R1-eth2 ↔ R3-eth1 | 10.0.13.1/30 | 10.0.13.2/30 |
| R3-eth2 ↔ R4-eth2 | 10.0.34.1/30 | 10.0.34.2/30 |
| H1-eth1 ↔ R1-eth3 | 192.0.2.10/24 | 192.0.2.1/24 |
| H2-eth1 ↔ R4-eth3 | 198.51.100.10/24 | 198.51.100.1/24 |

## Step 1 — Static check

Run from inside this directory:

```sh
python3 scripts/verify_topology.py
```

A successful result checks syntax fragments, costs, subnets and linkage data. **This does not prove the actual routing daemons start or converge.**

## Step 2 — Deploy the lab

```sh
sudo containerlab deploy -t ospf-resilience.clab.yml
```

If Containerlab's `frr` kind is rejected, verify that the version is 0.80+ instead of converting syntax on the fly. Confirm the two host containers remain running.

For clean redeploy after saving needed logs:

```sh
sudo containerlab destroy -t ospf-resilience.clab.yml --cleanup
sudo containerlab deploy -t ospf-resilience.clab.yml
```

**Warning:** `--cleanup` removes the lab directory; do not keep unique evidence there. `results/` in this package is separate.

## Step 3 — Prove a healthy baseline manually

```sh
docker exec clab-ospf-resilience-r1 vtysh -c 'show ip ospf neighbor'
docker exec clab-ospf-resilience-r1 vtysh -c 'show ip route 198.51.100.0/24'
docker exec clab-ospf-resilience-h1 ping -n -c 5 198.51.100.10
docker exec clab-ospf-resilience-h1 traceroute -n -w 1 -q 1 198.51.100.10
```

The preferred R1 route should show next hop **10.0.12.2**. If not, stop and diagnose before trials. Check route preference, OSPF neighbors and interface addresses first. The management interface `eth0` must NOT be confused with lab data ports.

If the OS requires root for Docker, run trial commands from a terminal configured for Docker access; do not run the experiment against production routers.

## Step 4 — One controlled failure and recovery trial

```sh
python3 scripts/run_trial.py --trial T01
```

The script:
1. refuses to start unless R1's route to H2's prefix uses R2 and H1 can ping H2;
2. records baseline FRR neighbors, forwarding routes, interface states and traceroute;
3. runs timestamped ICMP probes;
4. **sequentially** shuts R2 `eth2` and R4 `eth1`, which are the two endpoints of the same test link;
5. records whether the backup next hop via R3 is observed;
6. restores both ports in a `finally` block even if an error happens;
7. captures the post-recovery route and raw logs, then creates a conservative JSON summary.

Default planned observation periods: baseline 10 s, failure 30 s, restoration 35 s; probe interval 0.20 s. These values define our procedure, **not a predicted recovery duration**.

Repeat at least five times, with distinct labels:

```sh
python3 scripts/run_trial.py --trial T02
python3 scripts/run_trial.py --trial T03
python3 scripts/run_trial.py --trial T04
python3 scripts/run_trial.py --trial T05
python3 scripts/aggregate.py
```

Do not run trials concurrently. Wait until the preferred route has restored before the next run. The trial script checks for route restoration and will flag failures rather than silently accepting them.

### Manual recovery if the tool exits unexpectedly

```sh
docker exec clab-ospf-resilience-r2 ip link set dev eth2 up
docker exec clab-ospf-resilience-r4 ip link set dev eth1 up
```

### What counts as a result?

- `events_and_summary.json`: timestamps, route changes observed and conservative ping statistics.
- `ping_raw.txt`: raw timestamped ping output; retained even if all pings succeed.
- `00_baseline.txt`, `01_during_failure.txt`, `02_after_recovery.txt`: routing and interface evidence.
- `results/all_trials.csv`: actual measured trials only. Do not populate missing rows with guessed data.

The ICMP reply gaps and packet loss estimate **end-to-end reachability interruption**, not direct FRR control-plane convergence timing. Packet cadence, host scheduling, and Docker overhead constrain time resolution. Also, a controlled administrative shutdown is not a silent failure or physical cable impairment. Every claim in the eventual paper must acknowledge those constraints.

## Step 5 — Document reproducibility

Record and archive:

```sh
uname -a
sudo containerlab version
docker version
docker image inspect quay.io/frrouting/frr:containerlab-10.7.1 --format '{{.Id}}'
docker image inspect nicolaka/netshoot:v0.14 --format '{{.Id}}'
```

Store the exact lab YAML, the four `configs/*.conf`, `results/*`, and any corrections together. Do not change OSPF metrics or probe parameters mid-series without recording a new experiment variant.

## Report integration (after actual execution)

- Keep the six+ reviewed scholarly papers as the primary evidence base.
- Present this as a **supplementary emulation** and describe tool versions, topology, route costs, failure injection, probe interval, and repetitions.
- A small measured table may list route before/during/after, dropped probes, and observations; use only real logs.
- Do not equate a routing-table change with complete network convergence, and do not statistically pool incompatible papers' time measurements.
- If the lab cannot run reliably, omit the empirical result rather than inventing data; a robust review paper remains valid.
