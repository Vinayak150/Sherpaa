"""Call chain for trace-style queries (A -> B -> C)."""


def entrypoint(x: int) -> int:
    return step_b(x)


def step_b(x: int) -> int:
    return step_c(x * 2)


def step_c(x: int) -> int:
    return x + 1
