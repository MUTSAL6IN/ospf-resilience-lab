# OSPF experimental evidence analysis

Source: OSPF_Experiment_Evidence_20261203_182123.zip
SHA-256: c446996d7adb56012f5861a1d12c2ff60b82d8534b4c1f325d76e7a5f40450ca

## Verification
ZIP CRC verified; the five topology/configuration hashes and runner hash match. The five formal trials and separate PILOT01 have PASS status and no recorded errors. Each contains exactly 475 timestamped reply records with sequences 1–475, and matching ping summary. Event JSONL matches summary events. In each trial five successful route observations match installed selected OSPF next hop, metric and kernel route. All three saved traceroutes per trial match the expected primary/alternate/primary path. Formal batch console log shows full neighbor checks before and after each trial. No live rerun or independent clock validation was performed.

## Results
Formal trials T01–T05 (3 Dec 2026), excluding pilot and preflight: 2,375/2,375 replies, no missing sequence numbers; 5/5 successful backup and primary restoration observations. Mean of reported per-trial RTT averages 0.1634 ms (sample SD 0.022832 ms). Mean of displayed raw per-reply RTT values 0.164003 ms; these are distinct estimators using separately rounded source fields. Backup observation delay mean 175.532 ms (SD 28.294 ms; range 125.902–194.546). Primary restoration observation delay mean 10.112257 s (SD 2.157440 s; range 6.267320–11.246958). Mean failure hold 30.000383 s.

## Definitions and limitations
- Backup observation delay = monotonic time of backup_path_observed minus both_link_ends_disabled. Primary restoration observation delay = primary_path_restored minus both_link_ends_restore_attempted. These include command/polling latency and are not direct protocol convergence measurements; the first endpoint was disabled before the reference event.
- Ping RTT is round trip and covers all phases including measurement tail. 0% observed loss does not prove uninterrupted reachability. Configured interval 200 ms; actual consecutive receive timestamp spacing ranged up to 1.382421 s (T04 baseline). Per-trial maxima are 0.955–1.382 s. Sender timestamps were not recorded; cannot establish the cause or exact downtime from these intervals.
- `missing_sequence_reply_gap_s` is the runner's gap metric conditional on missing sequence numbers; zero does not mean zero inter-reply spacing. `max_consecutive_reply_spacing_ms` independently measures maximum observed consecutive reply timestamp spacing.
- `reply_phase` uses receive timestamps, not send timestamps, and host-side event boundaries. It is illustrative, not a precise attribution of packet paths.
- Five repetitions of one administrative link outage in one emulated topology are descriptive only, not independent real network deployments. No silent failure, traffic-load or physical-hardware claim.
- CSV includes pilot labelled `pilot`, excluded from formal_statistics.csv and trial plots. RTT timeline is illustrative T01 only.
- Figure 06 uses actual topology links, router costs and LAN addressing; solid upper path and dashed lower path show intended preferred/alternate routes.
