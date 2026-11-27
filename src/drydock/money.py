"""Whether anybody is shown what a run cost.

On a Max subscription the dollar figure is not a bill. Claude Code
reports `total_cost_usd` as a client-side estimate of what the same
tokens would have cost through the API, and on a subscription nobody is
charged it. Printing it at the end of every job answers a question the
person did not ask and quietly suggests one they should not be asking -
a job is worth doing or it is not, and the number that decides it is
whether the change landed and the tests still pass.

So the default is time and outcome: what was done, how long it took,
what the verifier found. The money is still measured, written to the run
record, and available - it is how a benchmark is read and how a
regression in cost is noticed - it is just not in front of somebody who
is waiting for a change to land.

Nothing here touches enforcement. A budget still stops a run, and a
subscription is not an assumption this program makes: `--budget` works
whether or not anybody is shown a total.

    DRYDOCK_SHOW_COST=1    put the money back in the output
"""

import os

FLAG = "DRYDOCK_SHOW_COST"


def shown() -> bool:
    """Whether a dollar figure belongs in output a person reads."""
    return os.environ.get(FLAG, "") == "1"


def spent(dollars: float) -> str:
    """A cost, for a line that has room for one. Empty when hidden.

    Returned with its own leading separator or not at all, so a caller
    can drop it into a line without deciding what to do with the gap.
    """
    return f"  ${dollars:.2f}" if shown() else ""


def took(calls: int, seconds: float, dollars: float) -> str:
    """One station's line: how many calls, how long, and - only if
    anybody asked - what it cost."""
    return f"{calls:>2} call(s)  {seconds:>7.1f}s{spent(dollars)}"
