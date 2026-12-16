"""OWNER: M2. `python -m pipeline <command>` ; commands: ingest, corridor, route, gaps, pack, whatif."""
import sys

COMMANDS = ["ingest", "corridor", "route", "gaps", "pack", "whatif"]

def main(argv=None):
    argv = argv or sys.argv[1:]
    if not argv or argv[0] not in COMMANDS:
        print("usage: python -m pipeline", "|".join(COMMANDS)); return 2
    raise NotImplementedError(f"command '{argv[0]}' not wired yet")

if __name__ == "__main__":
    sys.exit(main())
