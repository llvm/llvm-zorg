import ast
import os
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

TARGET_FILES = [
    "zorg/jenkins/build.py",
    "zorg/jenkins/jobs/util/submit-debuginfo-statistics-to-lnt.py",
    "zorg/jenkins/jobs/util/submit-lldb-statistics-to-lnt.py",
]

HTTP_METHODS = {"get", "post", "put", "delete", "head", "patch", "request"}


def _calls_missing_timeout(rel_path):
    full_path = os.path.join(REPO_ROOT, rel_path)
    with open(full_path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=rel_path)

    missing = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in HTTP_METHODS:
            owner = func.value
            if isinstance(owner, ast.Name) and owner.id in {"requests", "session"}:
                kw_names = {kw.arg for kw in node.keywords}
                if "timeout" not in kw_names:
                    missing.append((rel_path, node.lineno, f"{owner.id}.{func.attr}"))
    return missing


class TestHttpTimeouts(unittest.TestCase):
    def test_jenkins_build_http_calls_specify_timeout(self):
        self.assertEqual(_calls_missing_timeout("zorg/jenkins/build.py"), [])

    def test_submit_debuginfo_stats_http_calls_specify_timeout(self):
        self.assertEqual(
            _calls_missing_timeout("zorg/jenkins/jobs/util/submit-debuginfo-statistics-to-lnt.py"),
            [],
        )

    def test_submit_lldb_stats_http_calls_specify_timeout(self):
        self.assertEqual(
            _calls_missing_timeout("zorg/jenkins/jobs/util/submit-lldb-statistics-to-lnt.py"),
            [],
        )


if __name__ == "__main__":
    unittest.main()
