"""Report all pip-audit findings, including the currently unreachable Pillow advisory."""
import json
from pathlib import Path
import subprocess
import sys


def audit_status(report, status):
    findings = []
    for dep in report['dependencies']:
        if 'skip_reason' in dep:
            print(f"Skipped {dep['name']}: {dep['skip_reason']}")
            return 1
        for issue in dep['vulns']:
            print(dep['name'], dep['version'], issue['id'], 'fixes:', issue['fix_versions'])
            findings.append((dep, issue))

    # https://github.com/advisories/GHSA-rr9w-vmjp-9cg9
    # Only integer divide/modulo in ImageMath is affected. Never waive a released
    # fix, a new Pillow version, another finding, or a scanner failure.
    if status == 1 and len(findings) == 1:
        dep, issue = findings[0]
        if (dep['name'] == 'pillow' and dep['version'] == '13.0.0'
                and issue['id'] == 'CVE-2026-137940' and issue['fix_versions'] == []
                and Path('backend/wiki_images.py').is_file()
                and not any('ImageMath' in path.read_text() for path in Path('backend').rglob('*.py'))):
            print('::warning::CVE-2026-137940 remains unpatched. Taskline does not use Pillow ImageMath.')
            return 0
    return status or int(bool(findings))


if __name__ == '__main__':
    scan = subprocess.run([sys.executable, '-m', 'pip_audit', '--strict', '-r',
                           'backend/requirements.txt', '--format=json'], stdout=subprocess.PIPE)
    if not scan.stdout:
        sys.exit(scan.returncode or 1)
    sys.exit(audit_status(json.loads(scan.stdout), scan.returncode))
