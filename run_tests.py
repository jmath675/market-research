"""Run every offline unit test in the repo: py run_tests.py  (or python3 run_tests.py)

Every test file runs in its own
process, several at once. Prints a summary and the full output of failing files only. Exit code 1 if anything fails.
"""
import concurrent.futures as cf, glob, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SLOW = ("test_turns257.py", "test_compare.py")   # started first, so none is left running alone at the end


def run(path):
    d, f = os.path.split(path)
    r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", d, "-p", f] + sys.argv[1:],
                       cwd=ROOT, capture_output=True, text=True)
    out = r.stdout + r.stderr
    m = re.search(r"^Ran (\d+) test", out, re.M)
    n = int(m.group(1)) if m else 0
    return path, n, r.returncode == 0 and n > 0, out      # a test file that runs nothing is a failure


def main():
    files = sorted(glob.glob(os.path.join(ROOT, "scripts", "test_*.py")))
    with cf.ThreadPoolExecutor(os.cpu_count() or 2) as ex:
        res = list(ex.map(run, sorted(files, key=lambda p: os.path.basename(p) not in SLOW)))
    for d in sorted({os.path.dirname(p) for p, *_ in res}):
        part = [x for x in res if os.path.dirname(x[0]) == d]
        print("%-36s %4d tests in %3d files" % (os.path.relpath(d, ROOT), sum(x[1] for x in part), len(part)))
    bad = sorted(x for x in res if not x[2])
    for p, n, _, out in bad:
        print("\nFAILED %s\n%s" % (os.path.relpath(p, ROOT), out[-4000:]))
    print("%d tests, %s" % (sum(x[1] for x in res), "%d FILES FAILED" % len(bad) if bad else "all suites passed"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
