import argparse
import logging
import os
import sys

import wordfob.commands
from wordfob import old_names
from wordfob.discovery import modules
from wordfob.migrate import NewerDatabase


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    old_names.take_over(os.environ)
    parser = argparse.ArgumentParser(prog="wordfob")
    commands = parser.add_subparsers(required=True, metavar="command")
    for name, module in modules(wordfob.commands).items():
        command = commands.add_parser(name.replace("_", "-"), help=module.__doc__, description=module.__doc__)
        if arguments := getattr(module, "arguments", None):
            arguments(command)
        command.set_defaults(run=module.run)
    args = parser.parse_args()
    try:
        args.run(args)
    except NewerDatabase as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
