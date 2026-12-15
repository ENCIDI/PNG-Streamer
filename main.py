import sys


if __name__ == "__main__":
    if "--plugin-host" in sys.argv:
        from app.modules.plugins import runner

        sys.exit(runner.main(sys.argv))
    from app.ui import app

    sys.exit(app.run())
