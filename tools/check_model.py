"""Check an installed Ollama model using synthetic exercise data."""
import argparse
import time

from coach.web.coach_analysis import DEFAULT_MODEL, MODELS, choose


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=list(MODELS), default=DEFAULT_MODEL, nargs="?")
    model = parser.parse_args().model
    tips = [
        dict(evidence="Half rep on two attempts", action="Review range of motion."),
        dict(evidence="Lost tracking on six attempts", action="Check camera position."),
    ]
    start = time.monotonic()
    try:
        i, mode = choose(["Two of ten accepted."], tips, model)
    except (OSError, ValueError, RuntimeError) as exc:
        raise SystemExit(f"Check the local Ollama installation and {model}. {exc}") from exc
    print(f"{model} responded in {time.monotonic()-start:.1f}s. {mode} / {tips[i]['action']}")


if __name__ == "__main__":
    main()
