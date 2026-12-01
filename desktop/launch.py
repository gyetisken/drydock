"""The entry point inside the bundle.

A console script would carry a shebang with an absolute path in it,
which is the thing that broke every other way of doing this: a bundle
that works where it was built and nowhere else. This is started as a
plain file by the interpreter next to it, so there is no path in it at
all and `Drydock.app` can be dragged anywhere.
"""

import sys

from drydock.cli import main

if __name__ == "__main__":
    sys.exit(main())
