"""Shared fixtures for the test suite."""

# A minimal class-based (design) problem: running counter.
CLASS_PROBLEM = {
    "id": "counter-design",
    "title": "Running Counter",
    "kind": "class",
    "difficulty": "medium",
    "tags": ["design"],
    "statement": "Design a counter supporting add(k) and get().",
    "constraints": "-10^9 <= k <= 10^9",
    "entry_point": "Counter",
    "template": (
        "class Counter:\n"
        "    def __init__(self):\n"
        "        self.n = 0\n"
        "\n"
        "    def add(self, k: int) -> None:\n"
        "        pass\n"
        "\n"
        "    def get(self) -> int:\n"
        "        pass\n"
    ),
    "methods": [
        {"name": "Counter", "signature": "Counter()", "description": "Initialize to 0."},
        {"name": "add", "signature": "add(k: int) -> None", "description": "Add k."},
        {"name": "get", "signature": "get() -> int", "description": "Return the current value."},
    ],
    "examples": [
        {
            "input": {
                "operations": ["Counter", "add", "add", "get"],
                "arguments": [[], [5], [3], []],
            },
            "output": [None, None, None, 8],
        }
    ],
    "hidden_tests": [
        {
            "input": {"operations": ["Counter", "add", "get"], "arguments": [[], [-2], []]},
            "output": [None, None, -2],
        }
    ],
    "hints": ["It's a counter."],
    "editorial": "One field.",
    "reference_solution": (
        "class Counter:\n"
        "    def __init__(self):\n"
        "        self.n = 0\n"
        "\n"
        "    def add(self, k):\n"
        "        self.n += k\n"
        "\n"
        "    def get(self):\n"
        "        return self.n\n"
    ),
    "limits": {"time_seconds": 5, "memory_mb": None},
}

COUNTER_SOLVED = (
    "class Counter:\n"
    "    def __init__(self):\n"
    "        self.n = 0\n"
    "\n"
    "    def add(self, k):\n"
    "        self.n += k\n"
    "\n"
    "    def get(self):\n"
    "        return self.n\n"
)