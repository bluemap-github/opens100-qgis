"""The bridge beside an old C++ runtime, as in QGIS 3, with no QGIS.

    python tests/old_runtime_test.py <an old msvcp140.dll> [<test> <its arguments>...]

    python tests/old_runtime_test.py "C:\\Program Files\\QGIS 3.30.3\\bin\\msvcp140.dll" ^
        tests/pick_test.py - <OpenS100>\\SampleData\\101KR005X01NE.000

QGIS has its own msvcp140.dll in the process, and Windows loads one DLL of a name: the bridge
would get that one. The one of QGIS 3 is older than the compiler allows (before 14.40 the first
lock of a std::mutex reads address 0), so the bridge has the runtime linked in (/MT, build.ps1).

This loads the old msvcp140.dll first, as QGIS does, then
  * checks that the bridge names no runtime DLL,
  * calls the bridge (the call that failed in QGIS 3),
  * runs the test given, when there is one, in this process.
Any 64-bit msvcp140.dll older than 14.40 will do; many programs have one in their directory.
Use a python that has no msvcp140.dll loaded already (the one of QGIS: apps\\Python3xx\\python.exe).
"""
import ctypes
import os
import re
import runpy
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BRIDGE = os.path.join(HERE, "..", "plugin", "opens100_qgis", "bin", "s100bridge.dll")
RUNTIME = re.compile(rb"(?:msvcp|vcruntime|concrt)\d+[a-z0-9_]*\.dll|ucrtbase\.dll", re.IGNORECASE)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    old = os.path.abspath(sys.argv[1])
    bridge = os.path.abspath(BRIDGE)

    with open(bridge, "rb") as file:
        named = sorted({name.decode().lower() for name in RUNTIME.findall(file.read())})
    if named:
        sys.exit("FAILED: the bridge names the runtime DLLs %s: it was not built with /MT" % ", ".join(named))
    print("ok    the bridge names no runtime DLL")

    ctypes.WinDLL(old)
    print("ok    loaded first: %s" % old)

    # An access violation here is the failure of QGIS 3: ctypes raises OSError.
    lib = ctypes.CDLL(bridge)
    lib.s100q_api_version.restype = ctypes.c_int
    lib.s100q_set_work_directory.argtypes = [ctypes.c_char_p]
    lib.s100q_set_work_directory.restype = ctypes.c_int
    version = lib.s100q_api_version()
    with tempfile.TemporaryDirectory() as work:
        if not lib.s100q_set_work_directory(os.path.join(work, "s100").encode("utf-8")):
            sys.exit("FAILED: the bridge did not take the work directory")
    print("ok    the bridge (version %d) took a work directory" % version)

    if len(sys.argv) > 2:
        sys.argv = sys.argv[2:]
        print("ok    running %s" % sys.argv[0])
        runpy.run_path(sys.argv[0], run_name="__main__")
    print("PASSED")


if __name__ == "__main__":
    main()
