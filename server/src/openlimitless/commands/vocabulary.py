"""Show or change the words the server should know, such as names."""

import argparse
import sys

from pydantic import ValidationError

from openlimitless import vocabulary
from openlimitless.commands import ready_connection
from openlimitless.pairing import server_owner


def arguments(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(required=True, metavar="action")
    listing = actions.add_parser("list", help="show the words, most important first")
    listing.set_defaults(change=lambda words, _: words, words=[])
    adding = actions.add_parser("add", help="put words at the end of the list")
    adding.set_defaults(change=lambda words, named: [*words, *named])
    removing = actions.add_parser("remove", help="take words off the list")
    removing.set_defaults(change=lambda words, named: [word for word in words if word not in named])
    for action in (adding, removing):
        action.add_argument("words", nargs="+", metavar="word", help="quote one that has spaces")


def run(args: argparse.Namespace) -> None:
    with ready_connection() as conn:
        owner_id = server_owner(conn)
        now = vocabulary.read(conn, owner_id)
        changed = args.change(now, args.words)
        if changed != now:
            try:
                changed = vocabulary.write(conn, owner_id, vocabulary.Words(words=changed))
            except ValidationError as error:
                sys.exit(f"Nothing was changed. {error.errors()[0]['msg']}.")
    print("\n".join(changed) or "The list is empty. Add to it with: openlimitless vocabulary add <word>")
