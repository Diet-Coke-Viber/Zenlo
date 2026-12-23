import pytest

from zenlo.app.services import _looks_like_test


@pytest.mark.parametrize(
    "path",
    [
        "tests/x.py",
        "test_a.py",
        "a_test.py",
        "src/a.test.ts",
        "src/a.spec.js",
        "src/__tests__/a.tsx",
        "pkg/a_test.go",
        "src/FooTest.java",
        "tests/it.rs",
    ],
)
def test_detected(path):
    assert _looks_like_test(path)


@pytest.mark.parametrize(
    "path", ["src/latest.py", "src/contest.ts", "Testing.md", "src/Latest.java", None]
)
def test_not_detected(path):
    assert not _looks_like_test(path)
