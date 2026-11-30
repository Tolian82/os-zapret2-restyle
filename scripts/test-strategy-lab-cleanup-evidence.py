import subprocess
import struct
import unittest
from strategy_lab_cleanup_evidence import Evidence as E, ipfw_evidence, process_evidence, socket_evidence, XIG


def fixture(*responses):
    expected = iter(responses)
    def run(argv, **kw):
        response = next(expected)
        if isinstance(response, BaseException):
            raise response
        return subprocess.CompletedProcess(argv, *response)
    return run


class Tests(unittest.TestCase):
    def test_ipfw_read_error(self):
        self.assertIs(ipfw_evidence(fixture((74, '', 'read failure'))), E.UNKNOWN)
    def test_ipfw_empty(self):
        self.assertIs(ipfw_evidence(fixture((0, '', ''))), E.UNKNOWN)
    def test_ipfw_truncated(self):
        self.assertIs(ipfw_evidence(fixture((0, '19000 allow ip from any to any\n', ''))), E.UNKNOWN)
    def test_ipfw_two_native_terminal_defaults(self):
        result = '65535 allow ip from any to any\n65535 allow ip6 from any to any\n'
        self.assertIs(ipfw_evidence(fixture((0, result, ''))), E.ABSENT)

    def test_ipfw_two_native_terminals_with_lab_rule(self):
        for number in range(19100, 19132):
            result = (f'{number} divert 9989 ip from any to any\n'
                      '65535 allow ip from any to any\n'
                      '65535 allow ip6 from any to any\n')
            self.assertIs(ipfw_evidence(fixture((0, result, ''))), E.PRESENT)

    def test_ipfw_three_terminal_defaults_refused(self):
        result = '65535 allow ip from any to any\n' * 3
        self.assertIs(ipfw_evidence(fixture((0, result, ''))), E.UNKNOWN)

    def test_ipfw_interspersed_terminal_default_refused(self):
        result = ('65535 allow ip from any to any\n'
                  '19000 allow ip from any to any\n'
                  '65535 allow ip6 from any to any\n')
        self.assertIs(ipfw_evidence(fixture((0, result, ''))), E.UNKNOWN)

    def test_ipfw_foreign(self):
        self.assertIs(ipfw_evidence(fixture((0, '19000 divert 9999 ip from any to any\n19140 allow ip from any to any\n65534 allow ip from any to any\n65535 deny ip from any to any\n', ''))), E.ABSENT)
    def test_ipfw_every_lab_rule(self):
        for n in range(19100,19132):
            self.assertIs(ipfw_evidence(fixture((0, f'{n} divert 9989 ip from any to any\n65535 deny ip from any to any\n', ''))), E.PRESENT)
    def test_ipfw_malformed(self):
        self.assertIs(ipfw_evidence(fixture((0, 'invalid line\n65535 deny ip from any to any\n', ''))), E.UNKNOWN)
    def test_ipfw_diagnostic(self):
        self.assertIs(ipfw_evidence(fixture((0, '65535 deny ip from any to any\n', 'warning'))), E.UNKNOWN)
    def test_cold_kernel(self):
        self.assertIs(ipfw_evidence(fixture((71,'','ipfw: retrieving config failed: Protocol not available\n'), (1,'',''), (1,'',''))), E.ABSENT)
    def test_unloaded_with_live_divert(self):
        self.assertIs(ipfw_evidence(fixture((71,'','ipfw: retrieving config failed: Protocol not available\n'), (1,'',''), (0,'',''))), E.UNKNOWN)
    def test_cold_unknown_module(self):
        self.assertIs(ipfw_evidence(fixture((71,'','ipfw: retrieving config failed: Protocol not available\n'), (74,'',''))), E.UNKNOWN)
    def test_ipfw_timeout(self):
        self.assertIs(ipfw_evidence(fixture(subprocess.TimeoutExpired('ipfw', 5))), E.UNKNOWN)
    def test_process_read_error(self):
        self.assertIs(process_evidence(fixture((74, '', 'ps failed'))), E.UNKNOWN)
    def test_process_empty(self):
        self.assertIs(process_evidence(fixture((0, '', ''))), E.UNKNOWN)
    def test_process_malformed(self):
        self.assertIs(process_evidence(fixture((0, '1 init\ncorrupt\n', ''))), E.UNKNOWN)
    def test_process_duplicate_pid(self):
        self.assertIs(process_evidence(fixture((0, '1 init\n1 something else\n', ''))), E.UNKNOWN)
    def test_process_all_lab_ports(self):
        for port in range(9989,9993):
            self.assertIs(process_evidence(fixture((0, f'1 init\n42 /usr/local/etc/zapret2/binaries/my/dvtws2 --port={port} --user=nobody\n', ''))), E.PRESENT)
    def test_process_lab_monitor(self):
        self.assertIs(process_evidence(fixture((0, '1 init\n42 daemon -p /var/run/zapret2-restyle/strategy-lab/jobs/job.ABCD/candidate-runtime/dvtws2.pid\n', ''))), E.PRESENT)
    def test_process_ordinary_and_foreign(self):
        self.assertIs(process_evidence(fixture((0, '1 init\n42 /usr/local/etc/zapret2/binaries/my/dvtws2 --port=989\n55 unrelated --port=9989\n', ''))), E.ABSENT)
    def test_process_unavailable(self):
        self.assertIs(process_evidence(fixture(FileNotFoundError())), E.UNKNOWN)

def pcb(count=0, gen=5, tail_gen=None, actual=None):
    header = XIG.pack(64, count, 0, gen, 10, 0, 0, 0, 0)
    tail = XIG.pack(64, count, 0, gen if tail_gen is None else tail_gen, 11, 0, 0, 0, 0)
    row = struct.pack('<Q', 128) + bytes(120)
    return header + row * (count if actual is None else actual) + tail


def listing(*ports):
    return ('Active Internet connections (including servers)\n'
            'Proto Recv-Q Send-Q Local Address Foreign Address (state)\n' +
            ''.join(f'divert4 0 0 *.{p} *.*\n' for p in ports))


class SocketTests(unittest.TestCase):
    def test_empty_kernel_list(self):
        self.assertIs(socket_evidence(fixture((0,pcb(),b''))), E.ABSENT)
    def test_unknown_oid_with_absent_module(self):
        self.assertIs(socket_evidence(fixture((1,b'',b"sysctl: unknown oid 'net.inet.divert.pcblist'\n"),(1,'',''))), E.ABSENT)
    def test_unknown_oid_with_loaded_module(self):
        self.assertIs(socket_evidence(fixture((1,b'',b"sysctl: unknown oid 'net.inet.divert.pcblist'\n"),(0,'',''))), E.UNKNOWN)
    def test_error_or_empty_not_absence(self):
        for result in ((74,b'',b'error'),(0,b'',b''),(0,pcb(),b'warning')):
            self.assertIs(socket_evidence(fixture(result)), E.UNKNOWN)
    def test_malformed_and_racing_envelopes(self):
        for data in (pcb()[:-1],pcb(count=1,actual=0),pcb(tail_gen=6),pcb()+b'x'):
            self.assertIs(socket_evidence(fixture((0,data,b''))), E.UNKNOWN)
    def test_foreign_socket(self):
        self.assertIs(socket_evidence(fixture((0,pcb(1),b''),(0,listing(989),' '),(0,pcb(1),b''))), E.UNKNOWN)
        self.assertIs(socket_evidence(fixture((0,pcb(1),b''),(0,listing(989),''),(0,pcb(1),b''))), E.ABSENT)
    def test_every_lab_socket(self):
        for port in range(9989,9993):
            self.assertIs(socket_evidence(fixture((0,pcb(2),b''),(0,listing(989,port),''),(0,pcb(2),b''))), E.PRESENT)
    def test_netstat_silent_failure(self):
        self.assertIs(socket_evidence(fixture((0,pcb(1),b''),(0,'',''))), E.UNKNOWN)
    def test_netstat_incomplete_count(self):
        self.assertIs(socket_evidence(fixture((0,pcb(2),b''),(0,listing(989),''))), E.UNKNOWN)
    def test_changed_generation_after_text(self):
        self.assertIs(socket_evidence(fixture((0,pcb(1),b''),(0,listing(989),''),(0,pcb(1,gen=6),b''))), E.UNKNOWN)
    def test_unknown_diagnostic_preserves_strict_classification(self):
        cases = (
            ((74,b'',b'error'), ('first-rc',74)),
            ((0,pcb(1,actual=2),b''), ('first-pcb-count-mismatch',1,2)),
            ((0,pcb(tail_gen=6),b''), ('first-pcb-header-tail',0,0)),
            ((0,b'',b''), ('first-pcb-size',)),
        )
        for response, expected in cases:
            with self.subTest(expected=expected):
                seen=[]
                self.assertIs(socket_evidence(fixture(response),
                    diagnostic=lambda *args: seen.append(args)), E.UNKNOWN)
                self.assertEqual(seen,[expected])
        for responses, expected in (
            (((0,pcb(1),b''),(0,'','')), ('netstat-format',0,0)),
            (((0,pcb(2),b''),(0,listing(989),'')), ('netstat-count',2,1)),
            (((0,pcb(1),b''),(0,listing(989),''),(0,pcb(1,gen=6),b'')),
                ('pcb-changed',1,1)),
            (((0,pcb(1),b''),(0,listing(989),''),(0,pcb(1,actual=2),b'')),
                ('last-pcb-count-mismatch',1,2)),
        ):
            with self.subTest(expected=expected):
                seen=[]
                self.assertIs(socket_evidence(fixture(*responses),
                    diagnostic=lambda *args: seen.append(args)), E.UNKNOWN)
                self.assertEqual(seen,[expected])
        for port, expected in ((989,E.ABSENT),(9989,E.PRESENT)):
            seen=[]
            self.assertIs(socket_evidence(fixture((0,pcb(1),b''),(0,listing(port),''),
                (0,pcb(1),b'')), diagnostic=lambda *args: seen.append(args)), expected)
            self.assertEqual(seen,[])

    def test_allocated_three_bound_one(self):
        data = pcb(3,actual=1)
        self.assertIs(socket_evidence(fixture((0,data,b''),(0,listing(989),''),(0,data,b''))), E.ABSENT)

    def test_unbound_does_not_mask_any_lab_port(self):
        data = pcb(4,actual=2)
        for port in range(9989,9993):
            with self.subTest(port=port):
                self.assertIs(socket_evidence(fixture((0,data,b''),(0,listing(989,port),''),(0,data,b''))), E.PRESENT)

    def test_allocation_and_bound_counts_must_both_be_stable(self):
        first = pcb(3,actual=1)
        for after in (pcb(4,actual=1),pcb(3,actual=2),pcb(3,gen=6,actual=1)):
            self.assertIs(socket_evidence(fixture((0,first,b''),(0,listing(989),''),(0,after,b''))), E.UNKNOWN)

    def test_unbound_only_and_overcount_remain_unknown(self):
        for data in (pcb(3,actual=0),pcb(1,actual=2)):
            self.assertIs(socket_evidence(fixture((0,data,b''))), E.UNKNOWN)

    def test_incomplete_listing_with_unbound_sockets(self):
        self.assertIs(socket_evidence(fixture((0,pcb(4,actual=2),b''),(0,listing(989),''))), E.UNKNOWN)

    def test_pristine_scope_includes_normal_and_lab_ports(self):
        owned = frozenset(range(9989, 9993)) | {989, 7777}
        for port, expected in ((989, E.PRESENT), (7777, E.PRESENT), (9989, E.PRESENT), (12345, E.ABSENT)):
            with self.subTest(port=port):
                self.assertIs(socket_evidence(fixture((0,pcb(1),b''),(0,listing(port),''),(0,pcb(1),b'')),
                    owned_ports=owned), expected)
        self.assertIs(socket_evidence(fixture((0,pcb(1),b''),(0,listing(989),''),(0,pcb(1),b''))), E.ABSENT)

    def test_pristine_scope_cannot_drop_lab_ports_or_accept_invalid_ports(self):
        owned = frozenset(range(9989, 9993))
        for bad in (set(owned), frozenset({989}), owned | {0}, owned | {65536},
                    owned | {'989'}, owned | set(range(1, 25))):
            with self.subTest(bad=bad):
                self.assertIs(socket_evidence(fixture(), owned_ports=bad), E.UNKNOWN)

    def test_sysctl_timeout(self):
        self.assertIs(socket_evidence(fixture(subprocess.TimeoutExpired('sysctl',5))), E.UNKNOWN)


if __name__ == '__main__':
    unittest.main()
