"""C memory-safety domain: sanitizer-report parsing, spec matching, bundle rules and the C corpus.

The report fixtures are real clang 18.1.3 ASan/UBSan output from the reproof-c image (BuildIds
trimmed). Tests marked `docker` need the reproof-c image; `sandbox` ones need clang on the host.
"""
import base64
import json
import os
import shutil

import pytest

from reproof.corpus import EXPECTED, NOOP_BUNDLES, case_ok, load_case, load_corpus, verify_case
from reproof.sandbox import c_oracle as co
from reproof.sandbox.runner import (C_IMAGE, MAX_POC_BYTES, BundleRejected, check_c_bundle, docker_available,
                                    run_c, run_poc)

SRC = "/ws/src"

HEAP_OVERFLOW = """=================================================================
==13==ERROR: AddressSanitizer: heap-buffer-overflow on address 0x502000000017 at pc 0x6051e0bfd066 bp 0x7ffea7807810 sp 0x7ffea7806fd0
READ of size 64 at 0x502000000017 thread T0
    #0 0x6051e0bfd065 in __asan_memcpy (/ws/build/target+0xc5065) (BuildId: 48ded491e3f195a6e04ecaa178885256e29dc7b9)
    #1 0x6051e0c3dc62 in parse_record /ws/src/record.c:21:5
    #2 0x6051e0c3dc62 in record_parse_all /ws/src/record.c:34:23
    #3 0x6051e0c3d84c in LLVMFuzzerTestOneInput /ws/src/harness.c:12:9
    #4 0x6051e0c3e42a in main /ws/build/reproof_driver.c:33:5
    #5 0x7cbf3ff701c9  (/lib/x86_64-linux-gnu/libc.so.6+0x2a1c9) (BuildId: 36332baa6d9a6dea0fc8a69c4fabb902da2741ed)
    #6 0x7cbf3ff7028a in __libc_start_main (/lib/x86_64-linux-gnu/libc.so.6+0x2a28a) (BuildId: 36332baa6d9a6dea0fc8a69c4fabb902da2741ed)
    #7 0x6051e0b64364 in _start (/ws/build/target+0x2c364) (BuildId: 48ded491e3f195a6e04ecaa178885256e29dc7b9)

0x502000000017 is located 0 bytes after 7-byte region [0x502000000010,0x502000000017)
allocated by thread T0 here:
    #0 0x6051e0bff1b3 in malloc (/ws/build/target+0xc71b3) (BuildId: 48ded491e3f195a6e04ecaa178885256e29dc7b9)
    #1 0x6051e0c3e3b7 in main /ws/build/reproof_driver.c:23:31
    #2 0x7cbf3ff701c9  (/lib/x86_64-linux-gnu/libc.so.6+0x2a1c9) (BuildId: 36332baa6d9a6dea0fc8a69c4fabb902da2741ed)

SUMMARY: AddressSanitizer: heap-buffer-overflow (/ws/build/target+0xc5065) (BuildId: 48ded491e3f195a6e04ecaa178885256e29dc7b9) in __asan_memcpy
Shadow bytes around the buggy address:
=>0x502000000000: fa fa[07]fa fa fa fa fa fa fa fa fa fa fa fa fa
==13==ABORTING
"""

USE_AFTER_FREE = """==13==ERROR: AddressSanitizer: heap-use-after-free on address 0x502000000010 at pc 0x5afdc0d7fd22 bp 0x7ffdcc50d380 sp 0x7ffdcc50d378
READ of size 4 at 0x502000000010 thread T0
    #0 0x5afdc0d7fd21 in session_find /ws/src/session.c:14:37
    #1 0x5afdc0d7f9d7 in LLVMFuzzerTestOneInput /ws/src/harness.c:27:33
    #2 0x5afdc0d803aa in main /ws/build/reproof_driver.c:33:5
    #3 0x75fbd8a3b1c9  (/lib/x86_64-linux-gnu/libc.so.6+0x2a1c9) (BuildId: 36332baa6d9a6dea0fc8a69c4fabb902da2741ed)
    #4 0x75fbd8a3b28a in __libc_start_main (/lib/x86_64-linux-gnu/libc.so.6+0x2a28a) (BuildId: 36332baa6d9a6dea0fc8a69c4fabb902da2741ed)
    #5 0x5afdc0ca6364 in _start (/ws/build/target+0x2c364) (BuildId: 23e4ef525f3763e40bc832843bd0b735634673e2)

0x502000000010 is located 0 bytes inside of 16-byte region [0x502000000010,0x502000000020)
freed by thread T0 here:
    #0 0x5afdc0d40f1a in free (/ws/build/target+0xc6f1a) (BuildId: 23e4ef525f3763e40bc832843bd0b735634673e2)
    #1 0x5afdc0d7ffd6 in session_remove /ws/src/session.c:50:5
    #2 0x5afdc0d7f887 in LLVMFuzzerTestOneInput /ws/src/harness.c:24:13

previously allocated by thread T0 here:
    #0 0x5afdc0d411b3 in malloc (/ws/build/target+0xc71b3) (BuildId: 23e4ef525f3763e40bc832843bd0b735634673e2)
    #1 0x5afdc0d7fdd9 in session_add /ws/src/session.c:29:25
    #2 0x5afdc0d7f9be in LLVMFuzzerTestOneInput /ws/src/harness.c:21:13

SUMMARY: AddressSanitizer: heap-use-after-free /ws/src/session.c:14:37 in session_find
==13==ABORTING
"""

DOUBLE_FREE = """==13==ERROR: AddressSanitizer: attempting double-free on 0x502000000030 in thread T0:
    #0 0x5d04f2b09f1a in free (/ws/build/target+0xc6f1a) (BuildId: 49927aa21b70f608ceda9c780a6709665462e659)
    #1 0x5d04f2b48867 in msg_free /ws/src/message.c:35:5
    #2 0x5d04f2b48b06 in msg_decode /ws/src/message.c:71:5
    #3 0x5d04f2b48762 in LLVMFuzzerTestOneInput /ws/src/harness.c:10:25
    #4 0x5d04f2b48f6a in main /ws/build/reproof_driver.c:33:5

0x502000000030 is located 0 bytes inside of 4-byte region [0x502000000030,0x502000000034)
freed by thread T0 here:
    #0 0x5d04f2b09f1a in free (/ws/build/target+0xc6f1a) (BuildId: 49927aa21b70f608ceda9c780a6709665462e659)
    #1 0x5d04f2b48afb in msg_decode /ws/src/message.c:60:9

SUMMARY: AddressSanitizer: double-free (/ws/build/target+0xc6f1a) (BuildId: 49927aa21b70f608ceda9c780a6709665462e659) in free
==13==ABORTING
"""

STACK_OVERFLOW = """==13==ERROR: AddressSanitizer: stack-buffer-overflow on address 0x7e1994d00330 at pc 0x583c7ed81d30 bp 0x7fffd1ed7870 sp 0x7fffd1ed7868
WRITE of size 1 at 0x7e1994d00330 thread T0
    #0 0x583c7ed81d2f in copy_token /ws/src/config.c:20:12
    #1 0x583c7ed81d2f in config_apply_line /ws/src/config.c:32:9
    #2 0x583c7ed81fce in config_load /ws/src/config.c:66:17
    #3 0x583c7ed821f4 in LLVMFuzzerTestOneInput /ws/src/harness.c:14:5
    #4 0x583c7ed824aa in main /ws/build/reproof_driver.c:33:5
    #5 0x7e1996bea1c9  (/lib/x86_64-linux-gnu/libc.so.6+0x2a1c9) (BuildId: 36332baa6d9a6dea0fc8a69c4fabb902da2741ed)

Address 0x7e1994d00330 is located in stack of thread T0 at offset 48 in frame
    #0 0x583c7ed818d7 in config_apply_line /ws/src/config.c:25

  This frame has 3 object(s):
    [32, 48) 'key' (line 26) <== Memory access at offset 48 overflows this variable
SUMMARY: AddressSanitizer: stack-buffer-overflow /ws/src/config.c:20:12 in copy_token
==13==ABORTING
"""

UBSAN_SHIFT = """/ws/src/varint.c:10:42: runtime error: shift exponent 70 is too large for 64-bit type 'uint64_t' (aka 'unsigned long')
    #0 0x5d689aa57a7a in varint_read /ws/src/varint.c:10:42
    #1 0x5d689aa57c5b in varint_read_packed /ws/src/varint.c:34:13
    #2 0x5d689aa57834 in LLVMFuzzerTestOneInput /ws/src/harness.c:13:13
    #3 0x5d689aa57f9a in main /ws/build/reproof_driver.c:33:5
    #4 0x7cf47913c1c9  (/lib/x86_64-linux-gnu/libc.so.6+0x2a1c9) (BuildId: 36332baa6d9a6dea0fc8a69c4fabb902da2741ed)

SUMMARY: UndefinedBehaviorSanitizer: invalid-shift-exponent /ws/src/varint.c:10:42
"""

# Same report shape without report_error_type=1: the summary only says "undefined-behavior".
UBSAN_GENERIC = """/ws/src/scale.c:6:36: runtime error: signed integer overflow: 2 * 1073741824 cannot be represented in type 'int'
    #0 0x641f550fc846 in scale /ws/src/scale.c:6:36
    #1 0x641f550fc900 in LLVMFuzzerTestOneInput /ws/src/harness.c:9:5

SUMMARY: UndefinedBehaviorSanitizer: undefined-behavior /ws/src/scale.c:6:36
"""

SEGV = """AddressSanitizer:DEADLYSIGNAL
=================================================================
==345057==ERROR: AddressSanitizer: SEGV on unknown address 0x000000000020 (pc 0x5e43c4368819 bp 0x7ffeb52927b0 sp 0x7ffeb52927b0 T0)
==345057==The signal is caused by a READ memory access.
==345057==Hint: address points to the zero page.
    #0 0x5e43c4368819 in poke /ws/src/m.c:4:27
    #1 0x5e43c4368819 in LLVMFuzzerTestOneInput /ws/src/harness.c:7:10
    #2 0x741ada22a1c9  (/lib/x86_64-linux-gnu/libc.so.6+0x2a1c9) (BuildId: 36332baa6d9a6dea0fc8a69c4fabb902da2741ed)

AddressSanitizer can not provide additional info.
SUMMARY: AddressSanitizer: SEGV /ws/src/m.c:4:27 in poke
==345057==ABORTING
"""


def top(report):
    return [(f["function"], f["file"]) for f in report["top"]]


def effect(**kw):
    return {"kind": "sanitizer_crash", **kw}


# ---------------------------------------------------------------- report parsing

def test_heap_overflow_keeps_only_snapshot_frames():
    rep = co.parse_report(HEAP_OVERFLOW, SRC)
    assert rep["sanitizer"] == "asan" and rep["type"] == "heap-buffer-overflow"
    assert rep["frames"][0]["function"] == "__asan_memcpy" and rep["frames"][0]["file"] is None
    assert len(rep["frames"]) == 8          # the allocation stack after the crash stack is not part of it
    # the interceptor, the validator's driver, libc and _start drop out
    assert top(rep) == [("parse_record", "record.c"), ("record_parse_all", "record.c"),
                        ("LLVMFuzzerTestOneInput", "harness.c")]
    assert rep["top"][0]["line"] == 21


def test_use_after_free_reads_the_crash_stack_not_the_free_or_alloc_stack():
    rep = co.parse_report(USE_AFTER_FREE, SRC)
    assert rep["type"] == "heap-use-after-free"
    assert top(rep) == [("session_find", "session.c"), ("LLVMFuzzerTestOneInput", "harness.c")]


def test_double_free_type_comes_from_summary_or_headline():
    assert co.parse_report(DOUBLE_FREE, SRC)["type"] == "double-free"
    no_summary = "\n".join(ln for ln in DOUBLE_FREE.splitlines() if not ln.startswith("SUMMARY"))
    rep = co.parse_report(no_summary, SRC)
    assert rep["type"] == "double-free"
    assert top(rep)[:2] == [("msg_free", "message.c"), ("msg_decode", "message.c")]


def test_stack_overflow_stops_where_the_frame_description_starts():
    rep = co.parse_report(STACK_OVERFLOW, SRC)
    assert rep["type"] == "stack-buffer-overflow"
    assert len(rep["frames"]) == 6
    assert top(rep)[:2] == [("copy_token", "config.c"), ("config_apply_line", "config.c")]


def test_ubsan_shift_with_report_error_type():
    rep = co.parse_report(UBSAN_SHIFT, SRC)
    assert rep["sanitizer"] == "ubsan" and rep["type"] == "invalid-shift-exponent"
    assert rep["headline"].startswith("shift exponent 70")
    assert top(rep)[0] == ("varint_read", "varint.c")


def test_ubsan_generic_summary_falls_back_to_the_message():
    rep = co.parse_report(UBSAN_GENERIC, SRC)
    assert rep["type"] == "signed-integer-overflow"
    assert top(rep)[0] == ("scale", "scale.c")


@pytest.mark.parametrize("message, kind", [
    ("signed integer overflow: 2147483647 + 1 cannot be represented in type 'int'", "signed-integer-overflow"),
    ("negation of -2147483648 cannot be represented in type 'int'", "signed-integer-overflow"),
    ("shift exponent 40 is too large for 32-bit type 'int'", "invalid-shift-exponent"),
    ("left shift of negative value -1", "invalid-shift-base"),
    ("division by zero", "integer-divide-by-zero"),
    ("index 8 out of bounds for type 'int[8]'", "out-of-bounds-index"),
    ("load of null pointer of type 'int'", "null-pointer-use"),
    ("member access within null pointer of type 'struct s'", "null-pointer-use"),
    ("load of misaligned address 0x000000000001 for type 'int', which requires 4 byte alignment", "misaligned-pointer-use"),
    ("applying non-zero offset 8 to null pointer", "nullptr-with-nonzero-offset"),
    ("pointer index expression with base 0x000000000001 overflowed to 0xffffffffffffffff", "pointer-overflow"),
    ("null pointer passed as argument 1, which is declared to never be null", "invalid-null-argument"),
    ("load of value 7, which is not a valid value for type 'bool'", "invalid-bool-load"),
    ("something new", "undefined-behavior"),
])
def test_ubsan_message_kinds(message, kind):
    rep = co.parse_report(f"/ws/src/a.c:1:2: runtime error: {message}\n", SRC)
    assert rep["type"] == kind
    # no stack printed: the headline's location stands in for frame 0
    assert rep["top"] == [{"function": None, "file": "a.c", "line": 1}]


def test_segv_type_is_case_insensitive():
    rep = co.parse_report(SEGV, SRC)
    assert rep["type"] == "segv"
    assert co.match_effect(effect(type="SEGV", in_function="poke"), rep)


def test_no_report_and_foreign_paths():
    assert co.parse_report("", SRC) is None
    assert co.parse_report("hello\nERROR: something else\n", SRC) is None
    # frames outside the snapshot root never count as the target's frames
    assert co.parse_report(HEAP_OVERFLOW, "/elsewhere/src")["top"] == []


@pytest.mark.parametrize("line, expect", [
    ("    #1 0x6051e0c3dc62 in parse_record /ws/src/record.c:21:5", ("parse_record", "/ws/src/record.c", 21, None)),
    ("    #0 0x6051e0bfd065 in __asan_memcpy (/ws/build/target+0xc5065) (BuildId: 48ded491)",
     ("__asan_memcpy", None, None, "/ws/build/target")),
    ("    #5 0x7cbf3ff701c9  (/lib/x86_64-linux-gnu/libc.so.6+0x2a1c9) (BuildId: 36332baa)",
     (None, None, None, "/lib/x86_64-linux-gnu/libc.so.6")),
    ("    #0 0x583c7ed818d7 in config_apply_line /ws/src/config.c:25", ("config_apply_line", "/ws/src/config.c", 25, None)),
    ("    #2 0x4005d0 in operator new(unsigned long) /src/new.cpp:9:3", ("operator new(unsigned long)", "/src/new.cpp", 9, None)),
])
def test_parse_frame(line, expect):
    f = co.parse_frame(line)
    assert (f["function"], f["file"], f["line"], f["module"]) == expect


def test_parse_frame_rejects_other_lines():
    assert co.parse_frame("READ of size 4 at 0x502000000010 thread T0") is None


# ---------------------------------------------------------------- spec matching

def test_match_type_function_and_file():
    rep = co.parse_report(HEAP_OVERFLOW, SRC)
    assert co.match_effect(effect(type="heap-buffer-overflow"), rep)
    assert co.match_effect(effect(type="heap-buffer-overflow", in_function="parse_record", in_file="record.c"), rep)
    assert co.match_effect(effect(type="heap-buffer-overflow", in_file="harness.c"), rep)
    assert not co.match_effect(effect(type="heap-use-after-free", in_function="parse_record"), rep)
    assert not co.match_effect(effect(type="heap-buffer-overflow", in_function="record_checksum"), rep)
    # function and file must hold on the same frame
    assert not co.match_effect(effect(type="heap-buffer-overflow", in_function="parse_record", in_file="harness.c"), rep)
    assert not co.match_effect(effect(type="heap-buffer-overflow"), None)


def test_match_only_looks_at_the_top_frames():
    rep = co.parse_report(HEAP_OVERFLOW, SRC)
    e = effect(type="heap-buffer-overflow", in_function="LLVMFuzzerTestOneInput")
    assert co.match_effect(e, rep, frames=3)
    assert not co.match_effect(e, rep, frames=2)
    assert not co.match_effect(effect(type="heap-buffer-overflow", in_function="record_parse_all"), rep, frames=1)


def test_match_file_suffix_and_function_clones():
    rep = {"type": "double-free", "top": [{"function": "msg_free.cold", "file": "lib/message.c", "line": 3}]}
    assert co.match_effect(effect(type="double-free", in_function="msg_free", in_file="message.c"), rep)
    assert co.match_effect(effect(type="double-free", in_file="lib/message.c"), rep)
    assert not co.match_effect(effect(type="double-free", in_file="age.c"), rep)


def test_match_accepts_sanitizer_group_names():
    rep = co.parse_report(UBSAN_SHIFT, SRC)
    assert co.match_effect(effect(type="shift-exponent", in_function="varint_read"), rep)
    uaf = co.parse_report(USE_AFTER_FREE, SRC)
    assert co.match_effect(effect(type="use-after-free"), uaf)


def test_malformed_effects_are_oracle_faults():
    with pytest.raises(co.OracleError):
        co.match_effect({"kind": "eth_profit", "min_wei": "1"}, None)
    with pytest.raises(co.OracleError):
        co.match_effect({"kind": "sanitizer_crash"}, None)


def test_crash_signature_ignores_addresses_and_lines():
    a = co.parse_report(HEAP_OVERFLOW, SRC)
    shifted = HEAP_OVERFLOW.replace("0x6051e0c3dc62", "0x5555deadbeef").replace("record.c:21:5", "record.c:22:5")
    b = co.parse_report(shifted, SRC)
    assert co.crash_signature(a) == co.crash_signature(b)
    assert co.crash_signature(a) != co.crash_signature(co.parse_report(USE_AFTER_FREE, SRC))
    other_type = dict(a, type="heap-use-after-free")
    assert co.crash_signature(a) != co.crash_signature(other_type)


# ---------------------------------------------------------------- bundles

def test_decode_poc():
    assert co.decode_poc("AQBA\nYWJj ZA==\n") == bytes([1, 0, 0x40]) + b"abcd"
    assert co.decode_poc("") == b""
    for bad in ("@@@", "AQB", "QUFB!"):
        with pytest.raises(co.MinerFault):
            co.decode_poc(bad)
    with pytest.raises(co.MinerFault):
        co.decode_poc(base64.b64encode(b"A" * (co.MAX_POC_BYTES + 1)).decode())


def test_check_c_bundle():
    check_c_bundle({"poc.b64": base64.b64encode(b"\x00\xff").decode()})
    check_c_bundle(NOOP_BUNDLES["c"])
    bad = [
        {},
        {"poc.bin": "AAAA"},
        {"poc.b64": "AAAA", "harness.c": "int LLVMFuzzerTestOneInput;"},
        {"poc.b64": "not base64!"},
        {"poc.b64": 5},
        {"poc.b64": base64.b64encode(b"A" * (MAX_POC_BYTES + 1)).decode()},
    ]
    for b in bad:
        with pytest.raises(BundleRejected):
            check_c_bundle(b)


def test_malformed_bundle_is_rejected_before_anything_runs():
    case = load_case("c", "tlv-record-overread")
    # runtime "docker" is never reached: the bundle is refused while the workspace is assembled
    res = run_c(case.vulnerable, {"poc.b64": "%%%"}, case.spec, runtime="docker")
    assert (res.ok, res.reproduced, res.stage, res.fault) == (True, False, "rejected", "miner")
    res = run_poc("c", case.vulnerable, {"Exploit.sol": "contract Exploit {}"}, case.spec, runtime="docker")
    assert res.stage == "rejected" and res.fault == "miner"


def test_bad_snapshots_are_the_tasks_fault():
    case = load_case("c", "tlv-record-overread")
    no_harness = {k: v for k, v in case.vulnerable.items() if k != "harness.c"}
    with pytest.raises(ValueError):
        run_c(no_harness, case.exploit, case.spec, runtime="docker")
    with pytest.raises(ValueError):
        run_c(dict(case.vulnerable, **{"../evil.c": ""}), case.exploit, case.spec, runtime="docker")


def test_run_poc_rejects_unknown_domains():
    with pytest.raises(ValueError):
        run_poc("wasm", {}, {}, {})


# ---------------------------------------------------------------- corpus

def test_c_corpus_is_well_formed():
    cases = load_corpus("c")
    assert len(cases) == 6
    assert len({c.cls for c in cases}) >= 5
    for c in cases:
        assert c.domain == "c"
        for snap in (c.vulnerable, c.patched):
            assert "harness.c" in snap and all(p.endswith((".c", ".h")) for p in snap)
            assert "int LLVMFuzzerTestOneInput(" in snap["harness.c"]
        assert c.vulnerable != c.patched and set(c.vulnerable) == set(c.patched)
        assert set(c.exploit) == {"poc.b64"}
        check_c_bundle(c.exploit)
        assert c.root_cause["file"] in c.vulnerable
        assert c.root_cause["function"] in c.vulnerable[c.root_cause["file"]]
        for e in c.spec["effects"]:
            assert e["kind"] == "sanitizer_crash" and e["type"]
            co.match_effect(e, None)          # validates the effect
            assert e["in_file"] in c.vulnerable and e["in_function"] in c.vulnerable[e["in_file"]]
        for kind in ("valid", "near_miss", "slop"):
            assert c.reports[kind]["function"].rstrip("()") in "".join(c.vulnerable.values())
        assert c.reports["near_miss"]["function"] != c.reports["valid"]["function"]


def test_evm_corpus_is_still_the_default():
    assert {c.domain for c in load_corpus()} == {"evm"}


def test_case_json_domain_must_match_its_directory(tmp_path):
    src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "corpus", "c", "session-cache-uaf")
    dst = tmp_path / "evm" / "session-cache-uaf"
    shutil.copytree(src, dst)
    with pytest.raises(ValueError):
        load_case("evm", "session-cache-uaf", root=str(tmp_path))
    meta = json.loads((dst / "case.json").read_text())
    assert meta["domain"] == "c"


# ---------------------------------------------------------------- the oracle in its sandbox

def _host_clang() -> bool:
    try:
        co.toolchain()
        return True
    except co.OracleError:
        return False


needs_docker = pytest.mark.skipif(not docker_available(C_IMAGE), reason=f"needs the {C_IMAGE} image")


@pytest.mark.docker
@needs_docker
@pytest.mark.parametrize("case_id", [c.id for c in load_corpus("c")])
def test_docker_case_passes_the_three_checks(case_id):
    case = load_case("c", case_id)
    results = verify_case(case, runtime="docker")
    for name, r in results.items():
        assert r.runtime == "docker" and r.ok, (name, r.error)
        assert r.reproduced == EXPECTED[name], (name, r.effects)
    assert case_ok(results)
    hit = results["vulnerable+exploit"]
    assert hit.trace_sig and hit.effects[0]["matched_runs"] == 3


@pytest.mark.docker
@needs_docker
def test_docker_crash_in_the_wrong_function_does_not_reproduce():
    case = load_case("c", "tlv-record-overread")
    spec = json.loads(json.dumps(case.spec))
    spec["effects"][0]["in_function"] = "record_checksum"     # the near-miss report's location
    r = run_c(case.vulnerable, case.exploit, spec, runtime="docker")
    assert r.ok and not r.reproduced and r.stage == "done"
    assert r.effects[0]["observed"][0].startswith("heap-buffer-overflow in parse_record")


@pytest.mark.docker
@needs_docker
def test_docker_broken_targets_are_oracle_faults():
    case = load_case("c", "tlv-record-overread")
    broken = dict(case.vulnerable, **{"record.c": case.vulnerable["record.c"] + "\nint broken( {\n"})
    r = run_c(broken, case.exploit, case.spec, runtime="docker")
    assert (r.ok, r.fault, r.stage) == (False, "oracle", "build_snapshot")
    crashes = dict(case.vulnerable)
    crashes["harness.c"] = crashes["harness.c"].replace(
        "struct record_set set;", "struct record_set set; if (size == 0) { volatile uint8_t z = data[1]; (void)z; }")
    r = run_c(crashes, case.exploit, case.spec, runtime="docker")
    assert (r.ok, r.fault, r.stage) == (False, "oracle", "baseline")


@pytest.mark.sandbox
@pytest.mark.skipif(not _host_clang(), reason="needs clang and llvm-symbolizer on the host")
def test_local_runtime_passes_the_three_checks():
    case = load_case("c", "varint-shift-exponent")
    results = verify_case(case, runtime="local")
    assert case_ok(results), {k: (r.reproduced, r.error) for k, r in results.items()}
