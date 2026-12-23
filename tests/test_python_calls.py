from zenlo.core.indexing.python_parser import PythonExtractor


def calls(source):
    parsed = PythonExtractor().extract("m.py", source.encode())
    return {
        (
            parsed.entities[r.source_index].qualified_name,
            parsed.entities[r.resolved_index].qualified_name,
        )
        for r in parsed.relations
        if r.kind == "calls" and r.resolved_index is not None
    }


CLASS = "class A:\n    def run(self):\n        pass\n    def go(self):\n        self.run()\n"


def test_self_call_links():
    assert ("A.go", "A.run") in calls(CLASS)


def test_unknown_receiver_does_not_link():
    assert ("other", "A.run") not in calls(CLASS + "def other(x):\n    x.run()\n")


def test_typed_receiver_links():
    assert ("other", "A.run") in calls(CLASS + "def other(x: A):\n    x.run()\n")
