#!/usr/bin/env python3
# Prints the surefire/failsafe results of the build as the last output of the job:
# per-module totals, an overall total, and every skipped test grouped by its reason.
import glob
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import OrderedDict, defaultdict

LINE_LIMIT = 700
MAX_REASON_LINES = 40

# Assumptions whose JUnit message names no cause: the source condition that failed.
GENERIC = re.compile(r"assumption is not true|assumption was not met|Expecting value to be|Expecting:")
EXPLAINED = [
    (r"(Composite|Sliced|WrappedUnpooledUnsafe)ByteBufTest#test(Capacity|MaxFastWritableBytes|NioBuffer1|ToByteBuffer)",
     "newBuffer() assumes maxCapacity == Integer.MAX_VALUE and the NIO-view cases assume "
     "buffer.nioBufferCount() == 1; composite/sliced/wrapped buffers cannot take a bounded max capacity "
     "and a composite spans several NIO buffers (AbstractByteBufTest and its subclasses)"),
    (r"ByteBufUtilTest#test(GetBytesHeapWith|IsTextMultiThreaded)",
     "parameterized over BufferType; the case assumes bufferType == HEAP_UNPOOLED, so the other "
     "buffer-type parameters skip (ByteBufUtilTest)"),
    (r"DnsNameResolverTest#testResolve(All)?(Localhost|HostName)Ipv[46]",
     "Windows-only hosts-file test: assumes PlatformDependent.isWindows(), no hosts-file entry for the "
     "name and the matching IPv4/IPv6 resolve preference (DnsNameResolverTest)"),
    (r"Http2FrameCodecTest#upgrade(EventNoRefCntError|WithoutFlowControlling)|Log4J2LoggerTest#",
     "assumes ReflectionUtil.trySetAccessible(...) succeeds; JDK 9+ module encapsulation denies the "
     "reflective access on this leg"),
    (r"Http2MultiplexTransportTest#.*(OPENSSL|OpenSsl)",
     "assumes OpenSsl.isAvailable() / OpenSSL ALPN support; only the -Pboringssl legs load netty-tcnative"),
    (r"PlatformDependent0?Test#",
     "assumes sun.misc.Unsafe and the DirectByteBuffer(long, int) no-cleaner constructor are "
     "accessible, which this JDK does not allow without --add-opens (PlatformDependent0)"),
]
EXPLAINED = [(re.compile(n), w) for n, w in EXPLAINED]

root = sys.argv[1] if len(sys.argv) > 1 else "."
reports = sorted(
    glob.glob(os.path.join(root, "**", "target", "surefire-reports", "TEST-*.xml"), recursive=True)
    + glob.glob(os.path.join(root, "**", "target", "failsafe-reports", "TEST-*.xml"), recursive=True)
)

modules = OrderedDict()
skipped = defaultdict(list)
for path in reports:
    module = os.path.relpath(path, root).split(os.sep + "target" + os.sep)[0]
    totals = modules.setdefault(module, [0, 0, 0, 0])
    try:
        tree = ET.parse(path)
    except ET.ParseError:
        continue
    for case in tree.iter("testcase"):
        totals[0] += 1
        name = "%s#%s" % (case.get("classname", "").rsplit(".", 1)[-1], case.get("name", ""))
        if case.find("failure") is not None:
            totals[1] += 1
        elif case.find("error") is not None:
            totals[2] += 1
        else:
            skip = case.find("skipped")
            if skip is not None:
                totals[3] += 1
                reason = (skip.get("message") or (skip.text or "").strip() or "no reason recorded by the runner")
                reason = " ".join(reason.split())[:200]
                for name_re, why in EXPLAINED:
                    if GENERIC.search(reason) and name_re.search(name):
                        reason = "%s [%s]" % (reason.split(":")[0], why)
                        break
                skipped[reason].append(name)

print("=" * 78)
print("SEAL TEST REPORT (%d report files)" % len(reports))
print("%-45s %8s %8s %8s %8s" % ("module", "run", "failed", "errors", "skipped"))
grand = [0, 0, 0, 0]
for module, t in modules.items():
    print("%-45s %8d %8d %8d %8d" % (module, t[0], t[1], t[2], t[3]))
    grand = [a + b for a, b in zip(grand, t)]
print("TOTAL: tests run: %d, passed: %d, failures: %d, errors: %d, skipped: %d"
      % (grand[0], grand[0] - grand[1] - grand[2] - grand[3], grand[1], grand[2], grand[3]))
if skipped:
    print("SKIPPED TESTS BY REASON (one line per reason):")
    ordered = sorted(skipped.items(), key=lambda kv: -len(kv[1]))
    for reason, names in ordered[:MAX_REASON_LINES]:
        uniq = sorted(set(names))
        line = "  [%d] %s :: " % (len(names), reason)
        shown = 0
        for n in uniq:
            if len(line) + len(n) + 2 > LINE_LIMIT:
                break
            line += (", " if shown else "") + n
            shown += 1
        if shown < len(uniq):
            line += " (+%d more)" % (len(uniq) - shown)
        print(line)
    rest = ordered[MAX_REASON_LINES:]
    if rest:
        print("  [%d] %d further reasons, e.g.: %s" % (
            sum(len(v) for _, v in rest), len(rest), "; ".join(r for r, _ in rest[:10])))
print("=" * 78)
