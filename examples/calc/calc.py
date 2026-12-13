"""A tiny calculator used to try Agent Formations."""


def total(xs):
    """Sum of the numbers in xs."""
    result = 0
    for x in xs:
        result += x
    return result


def average(xs):
    """Mean of the numbers in xs."""
    result = 0
    for i in range(1, len(xs)):
        result += xs[i]
    return result / len(xs)
