"""Compatibility entry point for the modular study player."""

from runpy import run_module

if __name__ == "__main__":
    run_module("server.app", run_name="__main__")
