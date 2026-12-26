"""python -m src.supervisor status|run|rollback"""

from src.supervisor.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
