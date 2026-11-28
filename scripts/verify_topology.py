#!/usr/bin/env python3
"""Static verification of the educational OSPF diamond topology (no network run)."""
import ipaddress
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
IFACES = {
    'r1': {'eth1': '10.0.12.1/30', 'eth2': '10.0.13.1/30', 'eth3': '192.0.2.1/24'},
    'r2': {'eth1': '10.0.12.2/30', 'eth2': '10.0.24.1/30'},
    'r3': {'eth1': '10.0.13.2/30', 'eth2': '10.0.34.1/30'},
    'r4': {'eth1': '10.0.24.2/30', 'eth2': '10.0.34.2/30', 'eth3': '198.51.100.1/24'},
}
LINKS = [('r1','eth1','r2','eth1'),('r2','eth2','r4','eth1'),
         ('r1','eth2','r3','eth1'),('r3','eth2','r4','eth2')]
COSTS = {('r1','eth1'):10,('r2','eth1'):10,('r2','eth2'):10,('r4','eth1'):10,
         ('r1','eth2'):30,('r3','eth1'):30,('r3','eth2'):10,('r4','eth2'):10}


def validate():
    for node, interfaces in IFACES.items():
        cfg = (ROOT / 'configs' / f'{node}.conf').read_text()
        assert f'hostname {node}' in cfg
        assert 'router ospf' in cfg
        assert 'ospf router-id' in cfg
        for iface, ip in interfaces.items():
            assert re.search(rf'(?m)^interface {iface}\n ip address {re.escape(ip)}$', cfg), (node, iface)
            net = str(ipaddress.ip_interface(ip).network)
            assert f' network {net} area 0' in cfg
        for (n, iface), cost in COSTS.items():
            if n == node:
                block = cfg.split(f'interface {iface}\n', 1)[1].split('\n!', 1)[0]
                assert f' ip ospf cost {cost}' in block, (node, iface, cost)
                assert 'ip ospf network point-to-point' in block
    for a,ia,b,ib in LINKS:
        assert (ipaddress.ip_interface(IFACES[a][ia]).network ==
                ipaddress.ip_interface(IFACES[b][ib]).network), (a,b)
    assert COSTS['r1','eth1'] + COSTS['r2','eth2'] == 20
    assert COSTS['r1','eth2'] + COSTS['r3','eth2'] == 40
    text = (ROOT/'ospf-resilience.clab.yml').read_text()
    for a,ia,b,ib in LINKS:
        assert f'"{a}:{ia}", "{b}:{ib}"' in text
    print('STATIC CHECK PASS: configs, IP addressing, costs, and link definitions align.')
    print('Expected primary (before any failure): R1 -> R2 -> R4; relative path cost 20.')
    print('Expected backup (after R2-R4 link fails): R1 -> R3 -> R4; relative path cost 40.')
    print('NOTE: this is NOT a running FRRouting/OSPF test.')


if __name__ == '__main__':
    try:
        validate()
    except (AssertionError, ValueError) as exc:
        print(f'STATIC CHECK FAIL: {exc}', file=sys.stderr)
        sys.exit(1)
